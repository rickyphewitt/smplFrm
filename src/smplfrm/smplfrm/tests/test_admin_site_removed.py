"""The Django admin site is not part of smplFrm."""

import pytest
from django.apps import apps
from django.conf import settings
from django.test import Client


def test_the_admin_app_is_not_installed():
    assert "django.contrib.admin" not in settings.INSTALLED_APPS
    assert not apps.is_installed("django.contrib.admin")


@pytest.mark.parametrize("path", ["/admin/", "/admin/login/", "/admin"])
def test_admin_routes_do_not_exist(path):
    assert Client().get(path).status_code == 404
