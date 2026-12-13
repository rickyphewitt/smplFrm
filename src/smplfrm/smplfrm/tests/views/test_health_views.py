"""Tests for GET /health and GET /ready (#323)."""

import json
import re
from unittest import mock

from django.conf import settings
from django.core.cache import cache
from django.test import TestCase, override_settings

from smplfrm.services.version_service import VersionService

# Docker's HEALTHCHECK calls http://localhost:8321/ready.
HOST = "localhost:8321"


class TestHealthView(TestCase):
    def test_health_returns_200_without_db_or_redis(self):
        with (
            mock.patch("smplfrm.views.health.HealthService") as service,
            self.assertNumQueries(0),
        ):
            response = self.client.get("/health", HTTP_HOST=HOST)
        service.assert_not_called()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"status": "ok"})

    def test_head_is_allowed(self):
        self.assertEqual(self.client.head("/health", HTTP_HOST=HOST).status_code, 200)

    def test_post_is_rejected(self):
        self.assertEqual(self.client.post("/health", HTTP_HOST=HOST).status_code, 405)

    def test_not_cached(self):
        response = self.client.get("/health", HTTP_HOST=HOST)
        self.assertIn("no-cache", response["Cache-Control"])


@mock.patch("smplfrm.views.health.HealthService")
class TestReadyView(TestCase):
    def test_ready_returns_200_when_no_check_fails(self, service):
        service.return_value.failed_checks.return_value = []
        response = self.client.get("/ready", HTTP_HOST=HOST)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"status": "ok"})

    def test_ready_returns_503_naming_failed_checks(self, service):
        service.return_value.failed_checks.return_value = ["redis", "beat"]
        response = self.client.get("/ready", HTTP_HOST=HOST)
        self.assertEqual(response.status_code, 503)
        self.assertEqual(
            response.json(), {"status": "unavailable", "failed": ["redis", "beat"]}
        )
        self.assertIn("no-cache", response["Cache-Control"])

    def test_not_rate_limited(self, service):
        service.return_value.failed_checks.return_value = []
        cache.clear()
        statuses = {
            self.client.get("/ready", HTTP_HOST=HOST).status_code for _ in range(30)
        }
        self.assertEqual(statuses, {200})

    @override_settings(
        SMPL_FRM_HOST="frame.local", ALLOWED_HOSTS=["localhost", "frame.local"]
    )
    def test_localhost_answers_when_smpl_frm_host_is_set(self, service):
        # The #318 host check must not block Docker's localhost HEALTHCHECK.
        service.return_value.failed_checks.return_value = []
        self.assertEqual(self.client.get("/ready", HTTP_HOST=HOST).status_code, 200)

    def test_not_under_api_v1(self, service):
        service.return_value.failed_checks.return_value = []
        self.assertEqual(
            self.client.get("/api/v1/ready", HTTP_HOST=HOST).status_code, 404
        )


class TestReadyBodyLeaksNothing(TestCase):
    """The /ready body names failed checks only (#323)."""

    def test_body_has_no_path_secret_or_version(self):
        secret = "s3cret-redis-password"

        class Boom(Exception):
            pass

        with (
            mock.patch("smplfrm.services.health_service._redis_client") as client,
            mock.patch(
                "django.db.connection.ensure_connection",
                side_effect=Boom(f"/app/src/smplfrm/db/db.sqlite3 {secret}"),
            ),
        ):
            client.return_value.ping.side_effect = Boom(
                f"redis://:{secret}@cache:6379/1 refused"
            )
            client.return_value.get.side_effect = Boom(secret)
            response = self.client.get("/ready", HTTP_HOST=HOST)

        self.assertEqual(response.status_code, 503)
        body = response.content.decode()
        data = json.loads(body)
        self.assertEqual(set(data), {"status", "failed"})
        self.assertTrue(
            set(data["failed"]) <= {"database", "migrations", "redis", "worker", "beat"}
        )
        self.assertIn("redis", data["failed"])
        self.assertIn("database", data["failed"])
        for leak in (
            secret,
            settings.REDIS_PASSWORD,
            settings.SECRET_KEY,
            str(settings.BASE_DIR),
            "/",
            "sqlite",
            "redis://",
            VersionService().get_version(),
        ):
            with self.subTest(leak=leak):
                self.assertNotIn(leak, body)
        self.assertIsNone(re.search(r"\d+\.\d+", body), "no version-like string")
