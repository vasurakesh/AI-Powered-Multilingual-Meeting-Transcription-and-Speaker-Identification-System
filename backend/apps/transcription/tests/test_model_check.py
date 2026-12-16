import faster_whisper
import pytest
from huggingface_hub.errors import LocalEntryNotFoundError

from apps.transcription import engine, model_check


@pytest.fixture
def fresh_engine(monkeypatch):
    monkeypatch.setattr(engine, "_model", None)
    monkeypatch.setattr(engine, "_model_name", None)
    monkeypatch.setattr(engine, "_cache", {})


def test_missing_whisper_model_gives_a_clear_error(fresh_engine, monkeypatch, settings):
    settings.WHISPER_MODEL = "medium"

    def offline(*a, **k):
        raise LocalEntryNotFoundError("Cannot find an appropriate cached snapshot folder")

    monkeypatch.setattr(faster_whisper, "WhisperModel", offline)
    with pytest.raises(model_check.ModelNotInstalled) as err:
        engine.get_model()
    assert "'medium' is not installed" in str(err.value)
    assert "offline-install.sh" in str(err.value)


def test_other_load_errors_are_not_reworded(fresh_engine, monkeypatch):
    def broken(*a, **k):
        raise RuntimeError("unsupported CPU")

    monkeypatch.setattr(faster_whisper, "WhisperModel", broken)
    with pytest.raises(RuntimeError, match="unsupported CPU"):
        engine.get_model()


def test_status_lists_each_configured_model(monkeypatch, settings):
    settings.ASR_ENABLED = True
    settings.WHISPER_MODEL = "small"
    settings.REFINE_ENABLED = True
    settings.REFINE_TRANSCRIBE = True
    settings.REFINE_WHISPER_MODEL = "medium"
    settings.DIARIZATION_ENABLED = True
    monkeypatch.setattr(model_check, "whisper_model_path", lambda name: "/m" if name == "small" else None)
    monkeypatch.setattr(model_check, "embedding_model_path", lambda repo: "/e")
    rows = model_check.status()
    assert [(r["use"], r["name"], r["installed"]) for r in rows] == [
        ("Live transcript", "small", True),
        ("Final transcript", "medium", False),
        ("Speaker identification", settings.DIARIZATION_EMBEDDING_MODEL, True),
    ]
