"""The read-only frames, frame_statuses and frame_states routes."""

from django.conf import settings
from django.db import connection
from django.test import Client, TestCase, override_settings
from django.test.utils import CaptureQueriesContext

from smplfrm.models import Config, Frame, FrameState, FrameStatus
from smplfrm.services.frame_service import COOKIE_NAME, FrameService
from smplfrm.services.frame_settings_resolver import FrameSettingsResolver

JSONAPI = "application/vnd.api+json"
UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) Safari/605.1.15"
PLAYING = "lock=held;fullscreen=1;standalone=browser;visibility=hidden"


def anon_rate(rate):
    rest = dict(settings.REST_FRAMEWORK)
    rest["DEFAULT_THROTTLE_RATES"] = {
        **settings.REST_FRAMEWORK["DEFAULT_THROTTLE_RATES"],
        "global_anon": rate,
    }
    return override_settings(REST_FRAMEWORK=rest)


class FrameApiTestBase(TestCase):
    def setUp(self):
        Config.objects.get_or_create(is_active=True, defaults={"name": "test"})
        self.service = FrameService()

    def make_frame(self, name, state=FrameState.STATE_PENDING):
        frame, credential = self.service.register(UA, "10.0.0.5")
        Frame.objects.filter(pk=frame.pk).update(name=name)
        FrameState.objects.filter(frame=frame).update(state=state)
        return Frame.objects.get(pk=frame.pk), credential

    def client_for(self, credential):
        client = Client()
        client.cookies[COOKIE_NAME] = credential
        return client

    def assert_error(self, response, status_code, code=None):
        self.assertEqual(response.status_code, status_code, response.content)
        if code:
            self.assertEqual(response.json()["errors"][0]["code"], code)


class TestFrames(FrameApiTestBase):
    def test_list_puts_pending_frames_first_then_orders_by_name(self):
        self.make_frame("b-active", FrameState.STATE_ACTIVE)
        self.make_frame("z-pending")
        self.make_frame("a-active", FrameState.STATE_ACTIVE)
        response = Client().get("/api/v1/frames")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"], JSONAPI)
        names = [item["attributes"]["name"] for item in response.json()["data"]]
        self.assertEqual(names, ["z-pending", "a-active", "b-active"])

    def test_detail_shows_details_and_links_the_status_by_its_own_id(self):
        frame, _ = self.make_frame("Kitchen")
        response = Client().get(f"/api/v1/frames/{frame.external_id}")
        data = response.json()["data"]
        self.assertEqual(data["type"], "frames")
        self.assertEqual(data["id"], frame.external_id)
        self.assertEqual(
            set(data["attributes"]),
            {
                "name",
                "description",
                "device_type",
                "keep_awake",
                "touch_enabled",
                "created",
                "updated",
            },
        )
        status = data["relationships"]["status"]["data"]
        self.assertEqual(status["type"], "frame_statuses")
        self.assertEqual(status["id"], frame.status.external_id)
        self.assertNotEqual(status["id"], frame.external_id)
        state = data["relationships"]["state"]["data"]
        self.assertEqual(
            state,
            {
                "type": "frame_states",
                "id": FrameState.objects.get(frame=frame).external_id,
            },
        )

    def test_state_relationship_points_at_the_newest_state(self):
        frame, _ = self.make_frame("Kitchen")
        newer = FrameState.objects.create(frame=frame, state=FrameState.STATE_ACTIVE)
        response = Client().get("/api/v1/frames?filter[state]=active")
        data = response.json()["data"]
        self.assertEqual(len(data), 1)
        self.assertEqual(
            data[0]["relationships"]["state"]["data"]["id"], newer.external_id
        )
        self.assertEqual(
            Client().get("/api/v1/frames?filter[state]=pending").json()["data"], []
        )

    def test_credential_hash_is_never_serialized(self):
        frame, _ = self.make_frame("Kitchen")
        body = Client().get("/api/v1/frames").content.decode()
        self.assertNotIn(frame.credential_hash, body)
        self.assertNotIn("credential", body)

    def test_filter_by_state(self):
        self.make_frame("Kitchen", FrameState.STATE_ACTIVE)
        self.make_frame("Hall")
        response = Client().get("/api/v1/frames?filter[state]=active")
        names = [item["attributes"]["name"] for item in response.json()["data"]]
        self.assertEqual(names, ["Kitchen"])

    def test_bad_filter_or_param_is_rejected(self):
        for query in ("filter[state]=gone", "filter[name]=x", "sort=name"):
            with self.subTest(query):
                self.assert_error(
                    Client().get(f"/api/v1/frames?{query}"),
                    400,
                    "invalid_query_parameter",
                )

    def test_unknown_or_removed_id_is_403(self):
        frame, _ = self.make_frame("Kitchen")
        Frame.objects.filter(pk=frame.pk).update(deleted=True)
        self.assert_error(Client().get(f"/api/v1/frames/{frame.external_id}"), 403)
        self.assert_error(Client().get("/api/v1/frames/AAAAAAAAAAAAAAAA"), 403)
        self.assertEqual(Client().get("/api/v1/frames").json()["data"], [])

    def test_write_methods_are_not_allowed(self):
        frame, _ = self.make_frame("Kitchen")
        detail = f"/api/v1/frames/{frame.external_id}"
        self.assert_error(
            Client().post("/api/v1/frames", {}, content_type=JSONAPI), 405
        )
        self.assert_error(Client().patch(detail, {}, content_type=JSONAPI), 405)
        self.assert_error(Client().delete(detail), 405)

    @anon_rate("3/minute")
    def test_fourth_request_in_a_minute_is_throttled(self):
        for _ in range(3):
            self.assertEqual(Client().get("/api/v1/frames").status_code, 200)
        self.assert_error(Client().get("/api/v1/frames"), 429, "rate_limited")


class TestFrameStatuses(FrameApiTestBase):
    def test_status_has_its_own_id_and_links_its_frame(self):
        frame, credential = self.make_frame("Kitchen")
        Frame.objects.filter(pk=frame.pk).update(keep_awake=True)
        self.client_for(credential).get(
            "/api/v1/images", headers={"X-Smplfrm-Display": PLAYING}
        )
        status = FrameStatus.objects.get(frame=frame)
        response = Client().get(f"/api/v1/frame_statuses/{status.external_id}")
        data = response.json()["data"]
        self.assertEqual(data["type"], "frame_statuses")
        self.assertEqual(data["id"], status.external_id)
        self.assertNotEqual(data["id"], frame.external_id)
        self.assertEqual(
            data["relationships"]["frame"]["data"],
            {"type": "frames", "id": frame.external_id},
        )
        attributes = data["attributes"]
        self.assertEqual(attributes["health"], "asleep")
        self.assertEqual(attributes["fullscreen"], "1")
        self.assertEqual(attributes["display_mode"], "browser")
        self.assertEqual(attributes["lock"], "held")
        self.assertIsNone(attributes["video"])

    def test_frame_id_is_not_a_status_id(self):
        frame, _ = self.make_frame("Kitchen")
        self.assert_error(
            Client().get(f"/api/v1/frame_statuses/{frame.external_id}"), 403
        )

    def test_list_follows_the_frames_order_and_filters_by_frame(self):
        active, _ = self.make_frame("a-active", FrameState.STATE_ACTIVE)
        pending, _ = self.make_frame("z-pending")
        response = Client().get("/api/v1/frame_statuses")
        frame_ids = [
            item["relationships"]["frame"]["data"]["id"]
            for item in response.json()["data"]
        ]
        self.assertEqual(frame_ids, [pending.external_id, active.external_id])

        response = Client().get(
            f"/api/v1/frame_statuses?filter[frame]={active.external_id}"
        )
        self.assertEqual(len(response.json()["data"]), 1)

    def test_write_methods_are_not_allowed(self):
        frame, _ = self.make_frame("Kitchen")
        detail = f"/api/v1/frame_statuses/{frame.status.external_id}"
        self.assert_error(
            Client().post("/api/v1/frame_statuses", {}, content_type=JSONAPI), 405
        )
        self.assert_error(Client().put(detail, {}, content_type=JSONAPI), 405)
        self.assert_error(Client().delete(detail), 405)


class TestFrameStates(FrameApiTestBase):
    URI = "/api/v1/frame_states"

    def states_of(self, frame, credential):
        return self.client_for(credential).get(
            f"{self.URI}?filter[frame]={frame.external_id}"
        )

    def test_registration_creates_exactly_one_state(self):
        frame, _ = self.make_frame("Kitchen")
        self.assertEqual(FrameState.objects.filter(frame=frame).count(), 1)

    def test_filter_returns_the_frames_state(self):
        frame, credential = self.make_frame("Kitchen")
        response = self.states_of(frame, credential)
        self.assertEqual(response.status_code, 200, response.content)
        self.assertIn("no-store", response["Cache-Control"])
        data = response.json()["data"]
        self.assertEqual(len(data), 1)
        state = FrameState.objects.get(frame=frame)
        self.assertEqual(data[0]["type"], "frame_states")
        self.assertEqual(data[0]["id"], state.external_id)
        self.assertNotEqual(data[0]["id"], frame.external_id)
        self.assertEqual(
            data[0]["attributes"],
            {
                "state": "pending",
                "approved_at": None,
                "pairing_code": None,
                "pairing_expires_at": None,
                "settings_version": FrameSettingsResolver().settings_version(frame),
            },
        )
        self.assertEqual(
            data[0]["relationships"]["frame"]["data"],
            {"type": "frames", "id": frame.external_id},
        )

    def test_filter_lists_the_frames_states_newest_first(self):
        frame, credential = self.make_frame("Kitchen")
        first = FrameState.objects.get(frame=frame)
        newer = FrameState.objects.create(frame=frame, state=FrameState.STATE_ACTIVE)
        data = self.states_of(frame, credential).json()["data"]
        self.assertEqual(
            [(item["id"], item["attributes"]["state"]) for item in data],
            [(newer.external_id, "active"), (first.external_id, "pending")],
        )

    def test_filter_returns_only_that_frames_states(self):
        frame, credential = self.make_frame("Kitchen")
        self.make_frame("Hall")
        ids = [item["id"] for item in self.states_of(frame, credential).json()["data"]]
        self.assertEqual(ids, [FrameState.objects.get(frame=frame).external_id])

    def test_another_frames_filter_returns_that_frames_states(self):
        _, credential = self.make_frame("Kitchen")
        other, _ = self.make_frame("Hall")
        data = (
            self.client_for(credential)
            .get(f"{self.URI}?filter[frame]={other.external_id}")
            .json()["data"]
        )
        self.assertEqual(
            [item["id"] for item in data],
            [FrameState.objects.get(frame=other).external_id],
        )

    def test_unknown_frame_filter_gives_an_empty_list(self):
        response = Client().get(f"{self.URI}?filter[frame]=AAAAAAAAAAAAAAAA")
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.json()["data"], [])

    def test_missing_filter_answers_400(self):
        self.make_frame("Kitchen")
        self.assert_error(Client().get(self.URI), 400, "filter_required")

    def test_no_cookie_is_needed(self):
        frame, _ = self.make_frame("Kitchen")
        state = FrameState.objects.get(frame=frame)
        for path in (
            f"{self.URI}?filter[frame]={frame.external_id}",
            f"{self.URI}/{state.external_id}",
        ):
            with self.subTest(path):
                self.assertEqual(Client().get(path).status_code, 200)

    def test_detail_returns_the_state(self):
        frame, _ = self.make_frame("Kitchen")
        state = FrameState.objects.get(frame=frame)
        response = Client().get(f"{self.URI}/{state.external_id}")
        self.assertEqual(response.status_code, 200, response.content)
        self.assertIn("no-store", response["Cache-Control"])
        self.assertEqual(response.json()["data"]["id"], state.external_id)

    def test_unknown_state_id_or_a_frame_id_answers_403(self):
        frame, _ = self.make_frame("Kitchen")
        for state_id in (frame.external_id, "AAAAAAAAAAAAAAAA"):
            with self.subTest(state_id):
                self.assert_error(Client().get(f"{self.URI}/{state_id}"), 403)

    def test_write_methods_are_not_allowed(self):
        frame, _ = self.make_frame("Kitchen")
        client = Client()
        collection = f"{self.URI}?filter[frame]={frame.external_id}"
        detail = f"{self.URI}/{FrameState.objects.get(frame=frame).external_id}"
        for url in (collection, self.URI, detail):
            with self.subTest(url):
                self.assert_error(client.post(url, {}, content_type=JSONAPI), 405)
                self.assert_error(client.put(url, {}, content_type=JSONAPI), 405)
                self.assert_error(client.patch(url, {}, content_type=JSONAPI), 405)
                self.assert_error(client.delete(url), 405)
                self.assertEqual(client.options(url).status_code, 200)

    def test_detail_route_rejects_the_frame_filter(self):
        frame, credential = self.make_frame("Kitchen")
        state = FrameState.objects.get(frame=frame)
        response = self.client_for(credential).get(
            f"{self.URI}/{state.external_id}?filter[frame]={frame.external_id}"
        )
        self.assert_error(response, 400, "invalid_query_parameter")

    def test_only_the_frame_filter_is_accepted(self):
        frame, credential = self.make_frame("Kitchen")
        client = self.client_for(credential)
        own = f"filter[frame]={frame.external_id}"
        for query in (
            f"{own}&filter[state]=active",
            f"{own}&page[number]=1",
            f"{own}&sort=name",
        ):
            with self.subTest(query):
                self.assert_error(
                    client.get(f"{self.URI}?{query}"), 400, "invalid_query_parameter"
                )


class TestDisplayRouteQueryCost(FrameApiTestBase):
    def queries_for_image_list(self, client):
        with CaptureQueriesContext(connection) as queries:
            response = client.get(
                "/api/v1/images", headers={"X-Smplfrm-Display": PLAYING}
            )
        self.assertEqual(response.status_code, 200)
        return len(queries.captured_queries)

    def test_cached_frame_adds_at_most_one_query_to_the_image_list(self):
        _, credential = self.make_frame("Kitchen", FrameState.STATE_ACTIVE)
        baseline = self.queries_for_image_list(Client())
        client = self.client_for(credential)
        self.queries_for_image_list(client)  # warms the frame and status cache
        self.assertLessEqual(self.queries_for_image_list(client), baseline + 1)
