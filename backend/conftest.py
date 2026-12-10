import pytest


@pytest.fixture
def password():
    return "Str0ng-Passw0rd!"


@pytest.fixture
def make_user(db, password):
    from apps.accounts.models import Role, User

    def _make(username="alice", role=Role.USER, **extra):
        return User.objects.create_user(
            username=username, email=f"{username}@example.com", password=password, role=role, **extra
        )

    return _make


@pytest.fixture
def admin_user(make_user):
    from apps.accounts.models import Role

    return make_user("admin", role=Role.ADMIN)


@pytest.fixture
def api():
    from rest_framework.test import APIClient

    return APIClient()


@pytest.fixture
def auth_api(api):
    def _as(user):
        client = type(api)()
        client.force_authenticate(user)
        return client

    return _as
