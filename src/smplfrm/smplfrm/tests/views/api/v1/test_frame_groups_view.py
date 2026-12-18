"""Frame groups, frame edits, and the config a frame resolves to.

A frame in a group shows its group's config; a frame with no group shows
the active config. Groups are hard-deleted and leave their frames
ungrouped. Editing a read-only preset makes a copy that every group on the
preset moves to.
"""

from unittest import mock

from django.core.cache import cache
from django.db import IntegrityError, connection
from django.test import Client, TestCase
from django.test.utils import CaptureQueriesContext

from smplfrm.models import (
    Config,
    Frame,
    FrameGroup,
    FrameState,
    LibraryFilter,
    LibraryFilterRule,
)
from smplfrm.services.config_service import CONFIG_LIMIT, ConfigService
from smplfrm.services.frame_group_service import FrameGroupService
from smplfrm.services.frame_service import COOKIE_NAME, FrameService
from smplfrm.services.frame_settings_resolver import FrameSettingsResolver
from smplfrm.tests.library_filter_fixtures import get_tag, make_image

JSONAPI = "application/vnd.api+json"
UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) Safari/605.1.15"
GROUPS = "/api/v1/frame_groups"
FRAMES = "/api/v1/frames"
CONFIGS = "/api/v1/configs"


class GroupTestBase(TestCase):
    def setUp(self):
        Config.objects.all().delete()
        self.active = Config.objects.create(name="smplFrm Default", is_active=True)
        self.other = Config.objects.create(name="custom-other", display_clock=False)
        self.client = Client()

    def make_frame(self, name="Kitchen", state=FrameState.STATE_ACTIVE):
        frame, credential = FrameService().register(UA, "10.0.0.5")
        Frame.objects.filter(pk=frame.pk).update(name=name)
        FrameState.objects.filter(frame=frame).update(state=state)
        return Frame.objects.get(pk=frame.pk), credential

    def frame_client(self, credential):
        client = Client()
        client.cookies[COOKIE_NAME] = credential
        return client

    def make_group(self, name, config):
        return FrameGroup.objects.create(name=name, config=config)

    def rel(self, resource_type, obj):
        return {"data": {"type": resource_type, "id": obj.external_id} if obj else None}

    def group_body(self, name, config, group=None):
        data = {"type": "frame_groups", "attributes": {"name": name}}
        if config is not _MISSING:
            data["relationships"] = {"config": self.rel("configs", config)}
        if group is not None:
            data["id"] = group.external_id
        return {"data": data}

    def frame_body(self, frame, group, **changes):
        attributes = {
            "name": frame.name,
            "description": frame.description,
            "device_type": frame.device_type,
            "keep_awake": frame.keep_awake,
            "touch_enabled": frame.touch_enabled,
            **changes,
        }
        data = {"type": "frames", "id": frame.external_id, "attributes": attributes}
        if group is not _MISSING:
            data["relationships"] = {"group": self.rel("frame_groups", group)}
        return {"data": data}

    def put_frame(self, frame, group, **changes):
        return self.client.put(
            f"{FRAMES}/{frame.external_id}",
            self.frame_body(frame, group, **changes),
            content_type=JSONAPI,
        )

    def assert_error(self, response, status_code, code):
        self.assertEqual(response.status_code, status_code, response.content)
        self.assertEqual(response.json()["errors"][0]["code"], code)


class TestFrameGroups(GroupTestBase):
    def test_create_read_rename_set_config_and_list_members(self):
        response = self.client.post(
            GROUPS, self.group_body("Downstairs", self.active), content_type=JSONAPI
        )
        self.assertEqual(response.status_code, 201, response.content)
        group = FrameGroup.objects.get(external_id=response.json()["data"]["id"])
        frame, _ = self.make_frame()
        Frame.objects.filter(pk=frame.pk).update(group=group)

        response = self.client.put(
            f"{GROUPS}/{group.external_id}",
            self.group_body("Upstairs", self.other, group),
            content_type=JSONAPI,
        )

        self.assertEqual(response.status_code, 200, response.content)
        data = response.json()["data"]
        self.assertEqual(data["attributes"]["name"], "Upstairs")
        self.assertEqual(
            data["relationships"]["config"]["data"],
            {"type": "configs", "id": self.other.external_id},
        )
        self.assertEqual(
            data["relationships"]["frames"]["data"],
            [{"type": "frames", "id": frame.external_id}],
        )
        listed = self.client.get(GROUPS).json()["data"]
        self.assertEqual([g["attributes"]["name"] for g in listed], ["Upstairs"])

    def test_a_group_needs_a_config(self):
        for config in (None, _MISSING):
            with self.subTest(config=config):
                self.assert_error(
                    self.client.post(
                        GROUPS, self.group_body("G", config), content_type=JSONAPI
                    ),
                    400,
                    "config_invalid",
                )
        self.assertFalse(FrameGroup.objects.exists())

    def test_group_names_are_unique(self):
        self.make_group("G", self.active)

        self.assert_error(
            self.client.post(
                GROUPS, self.group_body("G", self.other), content_type=JSONAPI
            ),
            400,
            "frame_group_name_taken",
        )

    def test_delete_leaves_frames_ungrouped_on_the_active_config(self):
        group = self.make_group("G", self.other)
        frame, _ = self.make_frame()
        Frame.objects.filter(pk=frame.pk).update(group=group)

        response = self.client.delete(f"{GROUPS}/{group.external_id}")

        self.assertEqual(response.status_code, 204)
        self.assertFalse(FrameGroup.objects.exists())
        frame.refresh_from_db()
        self.assertIsNone(frame.group)
        self.assertEqual(FrameSettingsResolver().for_frame(frame), self.active)

    def test_delete_drops_the_cached_copy_of_its_frames(self):
        group = self.make_group("G", self.other)
        frame, credential = self.make_frame()
        Frame.objects.filter(pk=frame.pk).update(group=group)
        FrameService.forget(frame)
        key = f"frame:{frame.credential_hash}"
        self.frame_client(credential).get("/api/v1/images")
        self.assertEqual(cache.get(key).group_id, group.pk)

        self.client.delete(f"{GROUPS}/{group.external_id}")

        self.assertIsNone(cache.get(key))

    def test_filters_are_rejected_on_the_group_list(self):
        self.make_group("G", self.active)
        self.assert_error(
            self.client.get(f"{GROUPS}?filter[name]=G"), 400, "invalid_query_parameter"
        )

    def test_unknown_group_answers_403_and_patch_is_not_routed(self):
        group = self.make_group("G", self.active)
        self.assertEqual(self.client.get(f"{GROUPS}/AAAAAAAAAAAAAAAA").status_code, 403)
        self.assertEqual(
            self.client.patch(
                f"{GROUPS}/{group.external_id}", {}, content_type=JSONAPI
            ).status_code,
            405,
        )


class TestServiceInterface(GroupTestBase):
    """Both services follow the common service interface."""

    def test_group_delete_is_destroy(self):
        service = FrameGroupService()
        group = self.make_group("G", self.active)
        frame, _ = self.make_frame()
        Frame.objects.filter(pk=frame.pk).update(group=group)

        service.delete(group.external_id)
        service.delete(group.external_id)  # an unknown id does nothing

        self.assertFalse(FrameGroup.objects.exists())
        frame.refresh_from_db()
        self.assertIsNone(frame.group)
        self.assertEqual(list(service.list()), [])

    def test_frame_destroy_drops_the_cached_frame(self):
        frame, credential = self.make_frame()
        key = f"frame:{frame.credential_hash}"
        self.frame_client(credential).get("/api/v1/images")  # caches it
        self.assertIsNotNone(cache.get(key))

        FrameService().destroy(frame.external_id)

        self.assertIsNone(cache.get(key))

    def test_group_read_and_list(self):
        service = FrameGroupService()
        b = self.make_group("B", self.active)
        a = self.make_group("A", self.other)

        self.assertEqual(service.read(a.external_id), a)
        with self.assertRaises(FrameGroup.DoesNotExist):
            service.read("AAAAAAAAAAAAAAAA")
        self.assertEqual(list(service.list()), [a, b])
        self.assertEqual(list(service.list(config=self.active)), [b])

    def test_frame_read_list_delete_and_destroy(self):
        service = FrameService()
        kept, _ = self.make_frame("Kept")
        gone, credential = self.make_frame("Gone")
        self.frame_client(credential).get("/api/v1/images")  # caches it

        self.assertEqual(service.read(kept.external_id), kept)
        service.delete(gone.external_id)

        self.assertEqual(list(service.list()), [kept])
        self.assertEqual(service.read(gone.external_id, deleted=True), gone)
        self.assertIsNone(cache.get(f"frame:{gone.credential_hash}"))
        self.assertIsNone(service.from_credential(credential))
        with self.assertRaises(Frame.DoesNotExist):
            service.read("AAAAAAAAAAAAAAAA")
        service.destroy(gone.external_id)
        self.assertFalse(Frame.objects.filter(pk=gone.pk).exists())
        with self.assertRaises(NotImplementedError):
            service.create({})


class TestFrameEdit(GroupTestBase):
    def test_put_changes_details_flags_and_group(self):
        frame, _ = self.make_frame()
        group = self.make_group("G", self.other)

        response = self.put_frame(
            frame,
            group,
            name="Hall",
            description="By the door",
            device_type="tv",
            keep_awake=False,
            touch_enabled=False,
        )

        self.assertEqual(response.status_code, 200, response.content)
        data = self.client.get(f"{FRAMES}/{frame.external_id}").json()["data"]
        self.assertEqual(
            {k: data["attributes"][k] for k in ("name", "description", "device_type")},
            {"name": "Hall", "description": "By the door", "device_type": "tv"},
        )
        self.assertFalse(data["attributes"]["keep_awake"])
        self.assertFalse(data["attributes"]["touch_enabled"])
        self.assertEqual(
            data["relationships"]["group"]["data"],
            {"type": "frame_groups", "id": group.external_id},
        )

    def test_a_new_device_type_keeps_the_flags_sent(self):
        frame, _ = self.make_frame()

        self.put_frame(frame, None, device_type="tv", touch_enabled=True)

        frame.refresh_from_db()
        self.assertEqual(frame.device_type, "tv")
        self.assertTrue(frame.touch_enabled)

    def test_moving_a_frame_to_another_group_leaves_it_in_that_group_only(self):
        frame, _ = self.make_frame()
        first = self.make_group("A", self.active)
        second = self.make_group("B", self.other)
        self.put_frame(frame, first)

        self.put_frame(frame, second)

        self.assertEqual(list(first.frames.all()), [])
        self.assertEqual(list(second.frames.all()), [frame])

    def test_bad_requests(self):
        frame, _ = self.make_frame()
        self.make_frame("Taken")
        cases = [
            (self.put_frame(frame, _MISSING), "frame_group_invalid"),
            (
                self.client.put(
                    f"{FRAMES}/{frame.external_id}",
                    {
                        "data": {
                            **self.frame_body(frame, None)["data"],
                            "relationships": {
                                "group": {
                                    "data": {
                                        "type": "frame_groups",
                                        "id": "AAAAAAAAAAAAAAAA",
                                    }
                                }
                            },
                        }
                    },
                    content_type=JSONAPI,
                ),
                "frame_group_invalid",
            ),
            (self.put_frame(frame, None, name="Taken"), "frame_name_taken"),
            (self.put_frame(frame, None, device_type="toaster"), "validation_error"),
        ]
        for response, code in cases:
            with self.subTest(code=code):
                self.assert_error(response, 400, code)

    def test_a_name_clash_found_by_the_database_is_reported_as_one(self):
        # Another request took the name between the check and the save.
        frame, _ = self.make_frame()
        with mock.patch.object(
            Frame,
            "save",
            side_effect=IntegrityError("UNIQUE constraint failed: frame.name"),
        ):
            response = self.put_frame(frame, None, name="Hall")

        self.assert_error(response, 400, "frame_name_taken")

    def test_another_constraint_failure_is_not_reported_as_a_name_clash(self):
        frame, _ = self.make_frame()
        with mock.patch.object(
            Frame, "save", side_effect=IntegrityError("FOREIGN KEY constraint failed")
        ):
            response = self.put_frame(frame, None, name="Hall")

        self.assertEqual(response.status_code, 500)
        self.assertNotEqual(response.json()["errors"][0]["code"], "frame_name_taken")

    def test_group_saves_raise_other_constraint_failures(self):
        service = FrameGroupService()
        group = self.make_group("G", self.active)
        failure = IntegrityError("FOREIGN KEY constraint failed")
        with mock.patch.object(FrameGroup.objects, "create", side_effect=failure):
            with self.assertRaises(IntegrityError):
                service.create({"name": "H", "config": self.active})
        with mock.patch.object(FrameGroup, "save", side_effect=failure):
            with self.assertRaises(IntegrityError):
                service.replace(group, "H", self.active)

    def test_a_put_reaches_the_frames_next_request_through_the_cache(self):
        flt = LibraryFilter.objects.create(name="frame")
        LibraryFilterRule.objects.create(library_filter=flt, tag=get_tag("frame"))
        self.other.library_filter = flt
        self.other.library_filter_enabled = True
        self.other.save()
        framed = make_image("framed.jpg", tags=["frame"])
        make_image("plain.jpg")
        frame, credential = self.make_frame()
        client = self.frame_client(credential)
        self.assertEqual(len(client.get("/api/v1/images").json()["data"]), 2)

        self.put_frame(frame, self.make_group("G", self.other))

        ids = [i["id"] for i in client.get("/api/v1/images").json()["data"]]
        self.assertEqual(ids, [framed.external_id])

    def test_filter_by_group(self):
        group = self.make_group("G", self.active)
        grouped, _ = self.make_frame("In")
        self.make_frame("Out")
        Frame.objects.filter(pk=grouped.pk).update(group=group)

        def names(value):
            data = self.client.get(f"{FRAMES}?filter[group]={value}").json()["data"]
            return [f["attributes"]["name"] for f in data]

        self.assertEqual(names(group.external_id), ["In"])
        self.assertEqual(names("none"), ["Out"])


class TestResolvedConfig(GroupTestBase):
    def clocks(self, *credentials):
        return [
            self.frame_client(c).get("/").context["display_clock"] for c in credentials
        ]

    def test_grouped_frames_show_their_groups_config_and_others_the_active(self):
        group = self.make_group("G", self.other)
        grouped, grouped_cred = self.make_frame("In")
        _, loose_cred = self.make_frame("Out")
        Frame.objects.filter(pk=grouped.pk).update(group=group)
        FrameService.forget(grouped)

        resolver = FrameSettingsResolver()
        self.assertEqual(
            resolver.for_frame(Frame.objects.get(pk=grouped.pk)), self.other
        )
        self.assertEqual(self.clocks(grouped_cred, loose_cred), ["false", "true"])

    def test_activating_a_config_a_group_shows_is_allowed(self):
        self.make_group("G", self.other)
        body = self.client.get(f"{CONFIGS}/{self.other.external_id}").json()["data"]
        body["attributes"]["is_active"] = True
        response = self.client.put(
            f"{CONFIGS}/{self.other.external_id}",
            {"data": body},
            content_type=JSONAPI,
        )
        self.assertEqual(response.status_code, 200, response.content)
        self.other.refresh_from_db()
        self.assertTrue(self.other.is_active)

    def test_image_list_on_a_grouped_cached_frame_adds_at_most_one_query(self):
        make_image("a.jpg")
        group = self.make_group("G", self.other)
        frame, credential = self.make_frame()
        Frame.objects.filter(pk=frame.pk).update(group=group)
        FrameService.forget(frame)
        client = self.frame_client(credential)

        def count(c):
            with CaptureQueriesContext(connection) as queries:
                self.assertEqual(c.get("/api/v1/images").status_code, 200)
            return len(queries.captured_queries)

        baseline = count(Client())
        count(client)  # warms the frame and status cache
        self.assertLessEqual(count(client), baseline + 1)


class TestPresetCopy(GroupTestBase):
    def post_copy(self, source, **attributes):
        relationships = {"library_filter": {"data": None}}
        if source is not None:
            relationships["source_config"] = self.rel("configs", source)
        return self.client.post(
            CONFIGS,
            {
                "data": {
                    "type": "configs",
                    "attributes": {"library_filter_enabled": False, **attributes},
                    "relationships": relationships,
                }
            },
            content_type=JSONAPI,
        )

    def test_copy_moves_every_group_on_the_preset_and_takes_its_active_state(self):
        g1 = self.make_group("G1", self.active)
        g2 = self.make_group("G2", self.active)
        g3 = self.make_group("G3", self.other)

        response = self.post_copy(self.active, display_clock=False, is_active=False)

        self.assertEqual(response.status_code, 201, response.content)
        copy = Config.objects.get(external_id=response.json()["data"]["id"])
        self.assertFalse(copy.display_clock)
        self.assertTrue(copy.is_active)
        for group in (g1, g2):
            group.refresh_from_db()
            self.assertEqual(group.config, copy)
        g3.refresh_from_db()
        self.assertEqual(g3.config, self.other)
        self.active.refresh_from_db()
        self.assertTrue(self.active.display_clock)
        self.assertFalse(self.active.is_active)

    def test_an_unknown_relationship_is_ignored(self):
        for value in ("abc", {"type": "things", "id": "x"}, []):
            with self.subTest(value=value):
                response = self.client.post(
                    CONFIGS,
                    {
                        "data": {
                            "type": "configs",
                            "attributes": {"library_filter_enabled": False},
                            "relationships": {
                                "library_filter": {"data": None},
                                "foo": {"data": value},
                            },
                        }
                    },
                    content_type=JSONAPI,
                )
                self.assertEqual(response.status_code, 201, response.content)
                self.assertNotIn("foo", response.json()["data"]["relationships"])
                Config.objects.filter(
                    external_id=response.json()["data"]["id"]
                ).delete()

    def test_source_must_be_a_preset(self):
        self.assert_error(self.post_copy(self.other), 400, "config_invalid")

    def test_a_source_that_is_not_an_identifier_object_is_rejected(self):
        group = self.make_group("G", self.active)
        count = Config.objects.count()
        for value in ([], "abc"):
            with self.subTest(value=value):
                response = self.client.post(
                    CONFIGS,
                    {
                        "data": {
                            "type": "configs",
                            "attributes": {"library_filter_enabled": False},
                            "relationships": {
                                "library_filter": {"data": None},
                                "source_config": {"data": value},
                            },
                        }
                    },
                    content_type=JSONAPI,
                )
                self.assert_error(response, 400, "config_invalid")
        self.assertEqual(Config.objects.count(), count)
        group.refresh_from_db()
        self.assertEqual(group.config, self.active)

    def test_at_the_limit_nothing_is_created_and_no_group_moves(self):
        group = self.make_group("G", self.active)
        for i in range(CONFIG_LIMIT - Config.objects.count()):
            Config.objects.create(name=f"custom-fill-{i}")
        count = Config.objects.count()

        self.assert_error(self.post_copy(self.active), 400, "config_limit_exceeded")

        self.assertEqual(Config.objects.count(), count)
        group.refresh_from_db()
        self.assertEqual(group.config, self.active)

    def test_a_failed_relink_leaves_no_copy_and_every_group_on_the_preset(self):
        group = self.make_group("G", self.active)
        count = Config.objects.count()

        with mock.patch(
            "django.db.models.query.QuerySet.update", side_effect=RuntimeError
        ):
            response = self.post_copy(self.active)

        self.assertEqual(response.status_code, 500)
        self.assertEqual(Config.objects.count(), count)
        group.refresh_from_db()
        self.assertEqual(group.config, self.active)
        self.active.refresh_from_db()
        self.assertTrue(self.active.is_active)


class TestConfigDelete(GroupTestBase):
    def test_a_config_a_group_shows_cannot_be_deleted_until_relinked(self):
        group = self.make_group("Downstairs", self.other)

        response = self.client.delete(f"{CONFIGS}/{self.other.external_id}")

        self.assert_error(response, 409, "config_in_use")
        self.assertIn("Downstairs", response.json()["errors"][0]["detail"])
        self.assertTrue(Config.objects.filter(pk=self.other.pk).exists())

        group.config = self.active
        group.save()
        response = self.client.delete(f"{CONFIGS}/{self.other.external_id}")
        self.assertEqual(response.status_code, 204)

    def test_the_detail_names_at_most_five_groups(self):
        for i in range(7):
            self.make_group(f"G{i}", self.other)

        detail = self.client.delete(f"{CONFIGS}/{self.other.external_id}").json()[
            "errors"
        ][0]["detail"]

        self.assertTrue(detail.endswith("G0, G1, G2, G3, G4 and 2 more"), detail)

    def test_a_group_added_after_the_check_still_answers_409(self):
        # A group created between the check and the delete is caught by the
        # database, which refuses to delete a config a group shows.
        real = ConfigService._group_names
        calls = []

        def late_group(config):
            calls.append(config)
            if len(calls) == 1:
                self.make_group("Late", self.other)
                return []
            return real(config)

        with mock.patch.object(ConfigService, "_group_names", staticmethod(late_group)):
            response = self.client.delete(f"{CONFIGS}/{self.other.external_id}")

        self.assert_error(response, 409, "config_in_use")
        self.assertIn("Late", response.json()["errors"][0]["detail"])
        self.assertTrue(Config.objects.filter(pk=self.other.pk).exists())
        self.assertEqual(len(calls), 2)


class TestCollectionQueries(GroupTestBase):
    def count(self, client, url):
        with CaptureQueriesContext(connection) as queries:
            self.assertEqual(client.get(url).status_code, 200)
        return len(queries.captured_queries)

    def test_states_of_a_grouped_frame_cost_the_same_for_one_or_many(self):
        frame, credential = self.make_frame()
        Frame.objects.filter(pk=frame.pk).update(group=self.make_group("G", self.other))
        client = self.frame_client(credential)
        url = f"/api/v1/frame_states?filter[frame]={frame.external_id}"
        client.get(url)  # warms the frame and status cache
        one = self.count(client, url)
        for _ in range(4):
            FrameState.objects.create(frame=frame, state=FrameState.STATE_ACTIVE)

        self.assertEqual(self.count(client, url), one)

    def test_states_of_grouped_frames_cost_one_query(self):
        # The states list loads each state's frame, group and config with the
        # rows, so fingerprinting a grouped frame reads nothing more. Two
        # frames in two groups, so no group is already known to the resolver.
        costs = {}
        for name in ("A", "B"):
            frame, credential = self.make_frame(name)
            Frame.objects.filter(pk=frame.pk).update(
                group=self.make_group(name, self.other)
            )
            FrameState.objects.create(frame=frame, state=FrameState.STATE_ACTIVE)
            client = self.frame_client(credential)
            url = f"/api/v1/frame_states?filter[frame]={frame.external_id}"
            client.get(url)  # warms the frame and status cache
            costs[name] = self.count(client, url)

        self.assertEqual(costs, {"A": 1, "B": 1})

    def test_statuses_of_grouped_frames_cost_the_same_for_one_or_many(self):
        group = self.make_group("G", self.other)
        frame, _ = self.make_frame("F0")
        Frame.objects.filter(pk=frame.pk).update(group=group)
        one = self.count(self.client, "/api/v1/frame_statuses")
        for i in range(1, 5):
            frame, _ = self.make_frame(f"F{i}")
            Frame.objects.filter(pk=frame.pk).update(
                group=self.make_group(f"G{i}", self.other)
            )

        self.assertEqual(self.count(self.client, "/api/v1/frame_statuses"), one)


class TestSettingsVersion(GroupTestBase):
    def version(self, frame, credential):
        data = (
            self.frame_client(credential)
            .get(f"/api/v1/frame_states?filter[frame]={frame.external_id}")
            .json()["data"]
        )
        return data[0]["attributes"]["settings_version"]

    def test_a_pending_frame_gets_a_version_that_changes_on_a_save(self):
        frame, credential = self.make_frame(state=FrameState.STATE_PENDING)
        before = self.version(frame, credential)
        self.assertRegex(before, r"^[0-9a-f]{16}$")

        self.active.display_clock = not self.active.display_clock
        self.active.save()

        self.assertNotEqual(self.version(frame, credential), before)

    def test_each_input_changes_the_version(self):
        frame, _ = self.make_frame()
        resolver = FrameSettingsResolver

        def version():
            return resolver().settings_version(Frame.objects.get(pk=frame.pk))

        seen = {version()}
        group = self.make_group("G", self.other)
        Frame.objects.filter(pk=frame.pk).update(group=group)
        seen.add(version())
        Frame.objects.filter(pk=frame.pk).update(keep_awake=False)
        seen.add(version())
        Frame.objects.filter(pk=frame.pk).update(touch_enabled=False)
        seen.add(version())
        with mock.patch(
            "smplfrm.services.frame_settings_resolver.VersionService.get_version",
            return_value="9.9.9",
        ):
            seen.add(version())
        self.assertEqual(len(seen), 5)

    def test_two_groups_on_one_config_give_different_versions(self):
        # The group is part of the fingerprint: moving a frame between two
        # groups that show the same config still reloads its page.
        first, _ = self.make_frame("First")
        second, _ = self.make_frame("Second")
        Frame.objects.filter(pk=first.pk).update(group=self.make_group("A", self.other))
        Frame.objects.filter(pk=second.pk).update(
            group=self.make_group("B", self.other)
        )
        first = Frame.objects.get(pk=first.pk)
        second = Frame.objects.get(pk=second.pk)

        self.assertNotEqual(
            FrameSettingsResolver().settings_version(first),
            FrameSettingsResolver().settings_version(second),
        )

    def test_a_blocked_frame_gets_none(self):
        frame, credential = self.make_frame(state=FrameState.STATE_BLOCKED)
        self.assertIsNone(self.version(frame, credential))

    def test_the_page_carries_only_the_frame_id_and_keep_awake(self):
        # The frame reads its settings version and touch flag from the API;
        # the page holds only what it needs before its first call.
        frame, credential = self.make_frame()
        html = self.frame_client(credential).get("/").content.decode()
        self.assertIn(f'data-frame-id="{frame.external_id}"', html)
        self.assertIn('data-keep-awake="true"', html)
        self.assertNotIn("data-settings-version", html)
        self.assertNotIn("data-touch-enabled", html)


# Leaves a relationship out of the request body.
_MISSING = object()
