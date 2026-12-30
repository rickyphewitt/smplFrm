"""Root conftest for smplfrm test suite.

Clears the Django cache before each test to prevent throttle state
from leaking between tests.
"""

import pytest
from accounts.models import User
from django.contrib.auth.models import Group
from django.core.cache import cache
from rest_framework.test import APIClient

from smplfrm.tests.session_client import (
    SESSION_PASSWORD,
    SESSION_USERNAME,
    SessionClient,
)


@pytest.fixture(autouse=True)
def _clear_cache():
    """Reset cache before each test so throttle counters don't leak."""
    cache.clear()
    yield
    cache.clear()


@pytest.fixture
def logged_in_client(db):
    """An API client that acts as a logged-in administrator.

    Tests that need a signed-in caller take this fixture instead of building
    their own user, so there is one place to change when the way a caller signs
    in changes. Today no route checks who the caller is, so the client is
    treated like any other; it only carries a user that holds the `admin`
    group, which is how the administrator role is stored. Because the client
    is signed in, requests count against the signed-in throttle bucket, not the
    anonymous one.
    """
    user = User.objects.create_user(
        username="admin@example.com", password="test-password-not-used"
    )
    user.groups.add(Group.objects.get_or_create(name="admin")[0])
    client = APIClient()
    client.force_authenticate(user=user)
    return client


@pytest.fixture
def email_user(db):
    """A user who can log in: the name is an email address, the password is set.

    No route or command makes a user yet, so login tests make theirs here.
    Django's own `createsuperuser` makes a name that is not an email address
    and cannot log in.
    """
    return User.objects.create_user(
        username=SESSION_USERNAME, password=SESSION_PASSWORD
    )


@pytest.fixture
def anonymous_client(db):
    """A browser with no cookies, held to the CSRF rule."""
    return SessionClient()


@pytest.fixture
def session_client(email_user):
    """A browser logged in as `email_user` through the real login route."""
    client = SessionClient()
    response = client.login()
    assert response.status_code == 201, response.content
    return client
