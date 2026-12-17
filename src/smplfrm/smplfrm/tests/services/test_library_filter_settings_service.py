from django.test import TestCase

from smplfrm.models import Image, LibraryFilterSettings
from smplfrm.services import ImageService
from smplfrm.services.config_service import ConfigService
from smplfrm.services.library_filter.settings_service import (
    LibraryFilterSettingsService,
)
from smplfrm.tests.library_filter_fixtures import activate_filter, make_image


class TestLibraryFilterSettingsService(TestCase):
    def setUp(self):
        self.service = LibraryFilterSettingsService()

    def visible(self):
        return set(ImageService().visible_queryset())

    def test_get_returns_the_seeded_row(self):
        settings = self.service.get()

        self.assertEqual(settings, LibraryFilterSettings.objects.get())
        self.assertFalse(self.service.is_enabled())

    def test_get_recreates_a_missing_row(self):
        LibraryFilterSettings.objects.all().delete()

        self.service.get()

        self.assertEqual(LibraryFilterSettings.objects.count(), 1)

    def test_enabled_follows_the_active_config(self):
        config = ConfigService().load_config()
        config.library_filter_enabled = True
        config.save()

        self.assertTrue(self.service.is_enabled())

    def test_off_keeps_the_link_and_on_filters_again_with_no_other_call(self):
        framed = make_image("framed.jpg", tags=["frame"])
        plain = make_image("plain.jpg")
        library_filter = activate_filter("frame")
        settings = self.service.get()

        self.service.set_enabled(settings, True)
        self.assertEqual(self.visible(), {framed})

        self.service.set_enabled(settings, False)
        config = ConfigService().load_config()
        self.assertFalse(config.library_filter_enabled)
        self.assertEqual(config.library_filter, library_filter)
        self.assertEqual(self.visible(), {framed, plain})

        self.service.set_enabled(settings, True)
        self.assertEqual(self.visible(), {framed})

    def test_on_with_no_filter_shows_every_photo(self):
        make_image("plain.jpg")

        self.service.set_enabled(self.service.get(), True)

        self.assertTrue(self.service.is_enabled())
        self.assertEqual(len(self.visible()), Image.objects.count())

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
