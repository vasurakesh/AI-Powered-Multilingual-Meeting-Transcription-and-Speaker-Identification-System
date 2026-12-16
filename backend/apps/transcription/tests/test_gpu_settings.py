import os
import subprocess
import sys

import ctranslate2
import pytest

from apps.transcription import engine


@pytest.mark.parametrize(
    ("supported", "expected"),
    [
        ({"float32", "int8", "int8_float32", "float16", "int8_float16"}, "float16"),  # Volta and newer
        ({"float32", "int8", "int8_float32"}, "int8_float32"),  # Pascal, e.g. Quadro P6000 (6.1)
        ({"float32"}, "float32"),  # older cards
    ],
)
def test_gpu_compute_type_follows_what_the_card_supports(monkeypatch, supported, expected):
    monkeypatch.setattr(ctranslate2, "get_supported_compute_types", lambda device, *a: supported)
    assert engine.default_compute_type("cuda") == expected


def test_cpu_uses_int8():
    assert engine.default_compute_type("cpu") == "int8"


ROUTE = (
    "import django; django.setup(); from config.celery import app; "
    "r = app.amqp.router; "
    "print(r.route({}, 'transcription.refine_meeting')['queue'].name, "
    "r.route({}, 'transcription.transcribe_take')['queue'].name)"
)


@pytest.mark.parametrize(("refine_queue", "expected"), [(None, "asr asr"), ("refine", "refine asr")])
def test_final_pass_can_go_to_its_own_worker(refine_queue, expected):
    env = {**os.environ, "DJANGO_SETTINGS_MODULE": "config.test_settings"}
    env.pop("REFINE_QUEUE", None)
    if refine_queue:
        env["REFINE_QUEUE"] = refine_queue
    out = subprocess.run([sys.executable, "-c", ROUTE], env=env, capture_output=True, text=True, check=True)
    assert out.stdout.strip() == expected


@pytest.mark.parametrize(("keep", "loads"), [(True, ["small", "large-v3"]), (False, ["small", "large-v3", "small"])])
def test_switching_models_reloads_only_when_not_kept(monkeypatch, settings, keep, loads):
    settings.WHISPER_MODEL = "small"
    settings.WHISPER_KEEP_MODELS = keep
    monkeypatch.setattr(engine, "_model", None)
    monkeypatch.setattr(engine, "_model_name", None)
    monkeypatch.setattr(engine, "_cache", {})
    loaded = []
    monkeypatch.setattr(engine, "_load", lambda name: loaded.append(name) or f"model:{name}")
    assert engine.get_model() == "model:small"
    with engine.use_model("large-v3"):
        assert engine.get_model() == "model:large-v3"
    assert engine.get_model() == "model:small"
    assert loaded == loads
