import pytest

pytestmark = pytest.mark.django_db


def test_system_overview_is_admin_only(auth_api, make_user, admin_user, settings, tmp_path, monkeypatch):
    from apps.transcription import model_check

    monkeypatch.setattr(model_check, "whisper_model_path", lambda name: None)
    monkeypatch.setattr(model_check, "embedding_model_path", lambda repo: "/e")
    settings.ASR_ENABLED = True
    settings.RECORDINGS_ROOT = tmp_path / "rec"
    settings.EXPORTS_ROOT = tmp_path / "exp"
    settings.MODELS_ROOT = tmp_path / "models"
    assert auth_api(make_user("alice")).get("/api/system/").status_code == 403
    data = auth_api(admin_user).get("/api/system/").data
    assert data["services"]["database"] is True
    assert data["speech"]["languages"] == ["en", "hi"]
    assert data["retention"]["downloads_days"] == 7
    assert data["storage"]["recordings"]["free_gb"] > 0
    assert data["models"][0] == {"use": "Live transcript", "name": settings.WHISPER_MODEL, "installed": False}
