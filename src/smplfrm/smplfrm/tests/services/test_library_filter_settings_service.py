from django.test import TestCase

from smplfrm.models import LibraryFilterRule, LibraryFilterSettings
from smplfrm.services.config_service import ConfigService
from smplfrm.services.library_filter.exceptions import FilterNotChosen, RuleRequired
from smplfrm.services.library_filter.settings_service import (
    LibraryFilterSettingsService,
)
from smplfrm.tests.library_filter_fixtures import activate_filter


class TestLibraryFilterSettingsService(TestCase):
    def setUp(self):
        self.service = LibraryFilterSettingsService()

    def test_get_returns_the_seeded_row(self):
        settings = self.service.get()

        self.assertEqual(settings, LibraryFilterSettings.objects.get())
        self.assertFalse(self.service.is_enabled())

    def test_get_recreates_a_missing_row(self):
        LibraryFilterSettings.objects.all().delete()

        self.service.get()

        self.assertEqual(LibraryFilterSettings.objects.count(), 1)

    def test_enabled_follows_the_active_config(self):
        activate_filter("frame")

        self.assertTrue(self.service.is_enabled())

    def test_off_unlinks_and_on_brings_the_filter_back(self):
        library_filter = activate_filter("frame")
        settings = self.service.get()

        self.service.set_enabled(settings, False)
        config = ConfigService().load_config()
        self.assertIsNone(config.library_filter)
        self.assertEqual(config.last_library_filter, library_filter)

        self.service.set_enabled(settings, True)
        self.assertEqual(ConfigService().load_config().library_filter, library_filter)

    def test_on_with_no_filter_to_bring_back_is_refused(self):
        with self.assertRaises(FilterNotChosen):
            self.service.set_enabled(self.service.get(), True)

        self.assertFalse(self.service.is_enabled())

    def test_on_with_a_filter_that_has_no_rules_is_refused(self):
        library_filter = activate_filter("frame")
        settings = self.service.get()
        self.service.set_enabled(settings, False)
        LibraryFilterRule.objects.filter(library_filter=library_filter).update(
            deleted=True
        )

        with self.assertRaises(RuleRequired):
            self.service.set_enabled(settings, True)

    def test_read_and_list(self):
        settings = self.service.get()

        self.assertEqual(self.service.read(settings.external_id), settings)
        self.assertEqual(list(self.service.list()), [settings])

    def test_singleton_cannot_be_created_or_deleted(self):
        settings = self.service.get()
        with self.assertRaises(NotImplementedError):
            self.service.create({"enabled": True})
        with self.assertRaises(NotImplementedError):
            self.service.delete(settings.external_id)
        with self.assertRaises(NotImplementedError):
            self.service.destroy(settings.external_id)
