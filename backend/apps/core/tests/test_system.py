import pytest

pytestmark = pytest.mark.django_db


def test_system_overview_is_admin_only(auth_api, make_user, admin_user, settings, tmp_path):
    settings.RECORDINGS_ROOT = tmp_path / "rec"
    settings.EXPORTS_ROOT = tmp_path / "exp"
    settings.MODELS_ROOT = tmp_path / "models"
    assert auth_api(make_user("alice")).get("/api/system/").status_code == 403
    data = auth_api(admin_user).get("/api/system/").data
    assert data["services"]["database"] is True
    assert data["speech"]["languages"] == ["en", "hi"]
    assert data["retention"]["downloads_days"] == 7
    assert data["storage"]["recordings"]["free_gb"] > 0
