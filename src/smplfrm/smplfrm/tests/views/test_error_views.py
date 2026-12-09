"""Tests for the custom 400 handler that explains a rejected host.

Django rejects a request whose Host header is not in ALLOWED_HOSTS with a
DisallowedHost error. The handler turns that into a short page that names
SMPL_FRM_HOST and logs one WARNING line. Every other 400 keeps Django's
default behaviour.
"""

import logging

from django.conf import settings
from django.core.exceptions import SuspiciousOperation
from django.test import RequestFactory, TestCase, override_settings
from django.views import defaults
from rest_framework.test import APIClient

from smplfrm.models import Config
from smplfrm.views import errors

WRONG_HOST = "192.168.1.50:8321"


class _RootCapture(logging.Handler):
    """Collects every record that reaches the root logger's handlers."""

    def __init__(self):
        super().__init__(level=logging.DEBUG)
        self.records = []

    def emit(self, record):
        self.records.append(record)


class _RootLogTestCase(TestCase):
    """Attaches a capture handler to the root logger, like the console one."""

    def setUp(self):
        self.capture = _RootCapture()
        logging.getLogger().addHandler(self.capture)
        self.addCleanup(logging.getLogger().removeHandler, self.capture)

    def warnings_and_above(self):
        return [r for r in self.capture.records if r.levelno >= logging.WARNING]


@override_settings(SMPL_FRM_HOST="frame.local", ALLOWED_HOSTS=["frame.local"])
class TestWrongHostPage(_RootLogTestCase):
    """A request for a host not in ALLOWED_HOSTS gets the explaining page."""

    def test_wrong_host_returns_400(self):
        response = self.client.get("/", HTTP_HOST=WRONG_HOST)
        self.assertEqual(response.status_code, 400)

    def test_page_names_setting_and_host(self):
        response = self.client.get("/", HTTP_HOST=WRONG_HOST)
        body = response.content.decode()
        self.assertIn("SMPL_FRM_HOST", body)
        self.assertIn(
            f"smplFrm does not answer to '{WRONG_HOST}'. "
            "Open the address set in SMPL_FRM_HOST, or change it.",
            body,
        )

    def test_page_is_plain_html_without_external_assets(self):
        response = self.client.get("/", HTTP_HOST=WRONG_HOST)
        self.assertTrue(response["Content-Type"].startswith("text/html"))
        body = response.content.decode().lower()
        for marker in ("<script", "<link", "<img", "src=", "href="):
            self.assertNotIn(marker, body)

    def test_page_does_not_show_configured_value(self):
        response = self.client.get("/", HTTP_HOST=WRONG_HOST)
        self.assertNotIn("frame.local", response.content.decode())

    def test_host_with_html_is_escaped(self):
        response = self.client.get("/", HTTP_HOST="<script>alert(1)</script>")
        body = response.content.decode()
        self.assertEqual(response.status_code, 400)
        self.assertNotIn("<script>", body)
        self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", body)

    def test_long_host_is_cut(self):
        response = self.client.get("/", HTTP_HOST="a" * 5000)
        body = response.content.decode()
        self.assertIn("a" * errors.MAX_HOST_LENGTH, body)
        self.assertNotIn("a" * (errors.MAX_HOST_LENGTH + 1), body)

    def test_logs_one_warning_line(self):
        self.client.get("/", HTTP_HOST=WRONG_HOST)
        records = self.warnings_and_above()
        self.assertEqual(len(records), 1, [r.getMessage() for r in records])
        self.assertEqual(records[0].levelno, logging.WARNING)
        self.assertEqual(
            records[0].getMessage(),
            f"Rejected host '{WRONG_HOST}'. Screens must open the name in "
            "SMPL_FRM_HOST (now 'frame.local'). Set SMPL_FRM_HOST in config.env.",
        )

    def test_django_rejected_host_line_is_silenced(self):
        """Django's own ERROR line goes to a NullHandler and stops there.

        With no handler at all, Python's logging.lastResort would still print
        it, so an empty handler list is not enough.
        """
        config = settings.LOGGING["loggers"]["django.security.DisallowedHost"]
        self.assertFalse(config["propagate"])
        self.assertEqual(len(config["handlers"]), 1)
        handler = settings.LOGGING["handlers"][config["handlers"][0]]
        self.assertEqual(handler["class"], "logging.NullHandler")

    def test_log_line_has_no_control_characters(self):
        request = RequestFactory().get("/", HTTP_HOST="evil\nINFO fake line")
        errors.bad_request(request, errors.DisallowedHost("bad"))
        message = self.warnings_and_above()[0].getMessage()
        self.assertNotIn("\n", message)


@override_settings(SMPL_FRM_HOST="frame.local", ALLOWED_HOSTS=["frame.local"])
class TestConfiguredHost(TestCase):
    """A request for the configured host is served as usual."""

    def setUp(self):
        Config.objects.all().delete()
        Config.objects.create(name="smplFrm Default", is_active=True)

    def test_configured_host_returns_200(self):
        response = self.client.get("/", HTTP_HOST="frame.local")
        self.assertEqual(response.status_code, 200)


class TestOtherBadRequests(_RootLogTestCase):
    """Every 400 that is not a rejected host keeps Django's default."""

    def test_other_suspicious_operation_uses_default_page(self):
        request = RequestFactory().get("/")
        exception = SuspiciousOperation("something odd")
        response = errors.bad_request(request, exception)
        expected = defaults.bad_request(request, exception)
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.content, expected.content)
        self.assertNotIn("SMPL_FRM_HOST", response.content.decode())
        self.assertEqual(self.warnings_and_above(), [])

    def test_bad_json_body_is_unchanged(self):
        config = Config.objects.create(name="Custom", is_active=False)
        response = APIClient().put(
            f"/api/v1/configs/{config.external_id}",
            "{not json",
            content_type="application/vnd.api+json",
        )
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response["Content-Type"], "application/vnd.api+json")
        self.assertIn("errors", response.json())
        self.assertNotIn("SMPL_FRM_HOST", response.content.decode())
