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


def test_status_lists_each_configured_model(monkeypatch, settings, tmp_path):
    settings.ASR_ENABLED = True
    settings.WHISPER_MODEL = "small"
    settings.REFINE_ENABLED = True
    settings.REFINE_TRANSCRIBE = True
    settings.REFINE_WHISPER_MODEL = "medium"
    settings.DIARIZATION_ENABLED = True
    monkeypatch.setattr(model_check, "whisper_model_path", lambda name: "/m" if name == "small" else None)
    monkeypatch.setattr(model_check, "embedding_model_path", lambda repo: "/e")
    settings.MINUTES_MODEL = "Qwen/Qwen3-4B-Instruct-2507"
    settings.MODELS_ROOT = tmp_path
    rows = model_check.status()
    assert [(r["use"], r["name"], r["installed"]) for r in rows] == [
        ("Live transcript", "small", True),
        ("Final transcript", "medium", False),
        ("Speaker identification", settings.DIARIZATION_EMBEDDING_MODEL, True),
        ("Minutes of Meeting", "Qwen/Qwen3-4B-Instruct-2507", False),
    ]
    model = tmp_path / "llm" / "Qwen3-4B-Instruct-2507"
    model.mkdir(parents=True)
    (model / "model.bin").write_bytes(b"x")
    (model / "tokenizer.json").write_text("{}")
    assert model_check.status()[-1]["installed"] is True


def test_installed_whisper_models_include_configured_ones(monkeypatch, settings):
    settings.WHISPER_MODEL_CHOICES = ["small", "medium", "large-v3"]
    settings.WHISPER_MODEL = "small"
    settings.REFINE_WHISPER_MODEL = "/models/my-ct2-model"
    installed = {"small", "large-v3", "/models/my-ct2-model"}
    monkeypatch.setattr(model_check, "whisper_model_path", lambda name: "/m" if name in installed else None)
    rows = model_check.installed_whisper_models()
    assert [(r["name"], r["installed"], r["live_default"], r["final_default"]) for r in rows] == [
        ("small", True, True, False),
        ("medium", False, False, False),
        ("large-v3", True, False, False),
        ("/models/my-ct2-model", True, False, True),
    ]
