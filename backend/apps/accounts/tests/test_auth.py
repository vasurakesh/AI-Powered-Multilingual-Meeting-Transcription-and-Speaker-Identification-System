import pytest
from django.contrib.auth.hashers import identify_hasher

from apps.accounts.models import Role, User
from apps.core.models import AuditLog

pytestmark = pytest.mark.django_db


def login(api, username, password):
    return api.post("/api/auth/login/", {"username": username, "password": password}, format="json")


def test_password_is_hashed(make_user, password):
    user = make_user()
    assert user.password != password
    assert identify_hasher(user.password)


def test_login_returns_tokens_and_profile(api, make_user, password):
    make_user("alice")
    res = login(api, "alice", password)
    assert res.status_code == 200
    assert {"access", "refresh", "user"} <= res.data.keys()
    assert res.data["user"]["username"] == "alice"
    assert res.data["user"]["role"] == Role.USER
    assert AuditLog.objects.filter(action="auth.login", username="alice").exists()


def test_login_wrong_password_is_rejected_and_audited(api, make_user):
    make_user("alice")
    res = login(api, "alice", "wrong-password")
    assert res.status_code == 401
    assert AuditLog.objects.filter(action="auth.login_failed", username="alice").exists()


def test_inactive_user_cannot_login(api, make_user, password):
    make_user("bob", is_active=False)
    assert login(api, "bob", password).status_code == 401


def test_me_requires_auth(api):
    assert api.get("/api/auth/me/").status_code == 401


def test_me_and_profile_update_cannot_change_role(api, make_user, password):
    make_user("alice")
    token = login(api, "alice", password).data["access"]
    api.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")
    res = api.patch("/api/auth/me/", {"first_name": "Alice", "role": "admin"}, format="json")
    assert res.status_code == 200
    user = User.objects.get(username="alice")
    assert user.first_name == "Alice"
    assert user.role == Role.USER


def test_logout_blacklists_refresh_token(api, make_user, password):
    make_user("alice")
    tokens = login(api, "alice", password).data
    api.credentials(HTTP_AUTHORIZATION=f"Bearer {tokens['access']}")
    assert api.post("/api/auth/logout/", {"refresh": tokens["refresh"]}, format="json").status_code == 205
    api.credentials()
    res = api.post("/api/auth/refresh/", {"refresh": tokens["refresh"]}, format="json")
    assert res.status_code == 401


def test_change_password(api, make_user, password):
    user = make_user("alice")
    api.force_authenticate(user)
    bad = api.post(
        "/api/auth/change-password/", {"current_password": "nope", "new_password": "An0ther-Str0ng!"}, format="json"
    )
    assert bad.status_code == 400
    ok = api.post(
        "/api/auth/change-password/",
        {"current_password": password, "new_password": "An0ther-Str0ng!"},
        format="json",
    )
    assert ok.status_code == 204
    user.refresh_from_db()
    assert user.check_password("An0ther-Str0ng!")


def test_superuser_gets_admin_role():
    user = User.objects.create_superuser("root", "root@example.com", "x")
    assert user.role == Role.ADMIN
    assert user.is_admin_role
