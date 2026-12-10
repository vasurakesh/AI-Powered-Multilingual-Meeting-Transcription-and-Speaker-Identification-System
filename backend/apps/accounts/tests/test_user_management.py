import pytest

from apps.accounts.models import Role, User

pytestmark = pytest.mark.django_db


def test_normal_user_cannot_manage_users(auth_api, make_user):
    client = auth_api(make_user("alice"))
    assert client.get("/api/auth/users/").status_code == 403
    assert client.post("/api/auth/users/", {}, format="json").status_code == 403


def test_admin_creates_user_with_validated_password(auth_api, admin_user):
    client = auth_api(admin_user)
    weak = client.post(
        "/api/auth/users/",
        {"username": "carol", "email": "carol@example.com", "password": "123", "role": "user"},
        format="json",
    )
    assert weak.status_code == 400
    res = client.post(
        "/api/auth/users/",
        {"username": "carol", "email": "carol@example.com", "password": "Str0ng-Passw0rd!", "role": "user"},
        format="json",
    )
    assert res.status_code == 201, res.data
    assert "password" not in res.data
    assert User.objects.get(username="carol").check_password("Str0ng-Passw0rd!")


def test_admin_delete_deactivates(auth_api, admin_user, make_user):
    bob = make_user("bob")
    assert auth_api(admin_user).delete(f"/api/auth/users/{bob.pk}/").status_code == 204
    bob.refresh_from_db()
    assert bob.is_active is False


def test_admin_cannot_demote_or_deactivate_self(auth_api, admin_user):
    client = auth_api(admin_user)
    assert client.patch(f"/api/auth/users/{admin_user.pk}/", {"role": "user"}, format="json").status_code == 400
    assert client.delete(f"/api/auth/users/{admin_user.pk}/").status_code == 400


def test_admin_promotes_user(auth_api, admin_user, make_user):
    bob = make_user("bob")
    res = auth_api(admin_user).patch(f"/api/auth/users/{bob.pk}/", {"role": "admin"}, format="json")
    assert res.status_code == 200
    bob.refresh_from_db()
    assert bob.role == Role.ADMIN


def test_admin_resets_password(auth_api, admin_user, make_user):
    bob = make_user("bob")
    res = auth_api(admin_user).post(
        f"/api/auth/users/{bob.pk}/set-password/", {"new_password": "Res3t-Passw0rd!"}, format="json"
    )
    assert res.status_code == 204
    bob.refresh_from_db()
    assert bob.check_password("Res3t-Passw0rd!")
