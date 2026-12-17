"""
Whether the AI models this server is configured to use are installed.

The deployment runs offline (HF_HUB_OFFLINE=1), so a model that is not in the models
volume cannot be downloaded when it is first needed: transcription then fails. These
checks only look at the local model cache and never contact the internet.
"""

from __future__ import annotations

from pathlib import Path

from django.conf import settings

INSTALL_HINT = (
    "Copy the models from the offline bundle (scripts/offline-install.sh), or build a bundle that includes "
    "this model with scripts/offline-bundle.sh on a PC with internet access. "
    "`docker compose exec asr-worker python manage.py download_models` lists what is missing."
)


MINUTES_USE = "Minutes of Meeting"


class ModelNotInstalled(RuntimeError):
    """A configured model is not in the local model cache and cannot be downloaded offline."""


def whisper_model_path(name: str) -> str | None:
    """Local folder of a Whisper model, or None if it is not installed."""
    if Path(name).exists():
        return name
    from faster_whisper import download_model

    try:
        return download_model(name, cache_dir=settings.WHISPER_DOWNLOAD_ROOT or None, local_files_only=True)
    except Exception:  # noqa: BLE001 - any failure here means "not installed"
        return None


def embedding_model_path(repo: str) -> str | None:
    if Path(repo).exists():
        return repo
    from huggingface_hub import snapshot_download

    try:
        return snapshot_download(repo, local_files_only=True)
    except Exception:  # noqa: BLE001
        return None


def missing_whisper_message(name: str) -> str:
    return f"The Whisper model '{name}' is not installed on this server. {INSTALL_HINT}"


def missing_embedding_message(repo: str) -> str:
    return f"The speaker model '{repo}' is not installed on this server. {INSTALL_HINT}"


def is_missing_model_error(exc: BaseException) -> bool:
    """True for the errors faster-whisper and pyannote raise when a model is not in the cache."""
    try:
        from huggingface_hub.errors import LocalEntryNotFoundError
    except ImportError:  # pragma: no cover - older huggingface_hub
        from huggingface_hub.utils import LocalEntryNotFoundError
    return isinstance(exc, LocalEntryNotFoundError)


def installed_whisper_models() -> list[dict]:
    """
    Whisper models a person can choose for one run, each with whether it is installed locally.

    Candidates are WHISPER_MODEL_CHOICES plus the configured live and final models. Only the
    local cache is checked, so this works offline.
    """
    live = settings.WHISPER_MODEL
    final = settings.REFINE_WHISPER_MODEL or settings.WHISPER_MODEL
    names = [*settings.WHISPER_MODEL_CHOICES, live, final]
    names = [n for i, n in enumerate(names) if n and n not in names[:i]]
    return [
        {
            "name": name,
            "installed": whisper_model_path(name) is not None,
            "live_default": name == live,
            "final_default": name == final,
        }
        for name in names
    ]


def status() -> list[dict]:
    """One row per configured model: what it is used for, its name and whether it is installed."""
    rows: list[dict] = []
    if settings.ASR_ENABLED:
        names = [("Live transcript", settings.WHISPER_MODEL)]
        if settings.REFINE_ENABLED and settings.REFINE_TRANSCRIBE:
            names.append(("Final transcript", settings.REFINE_WHISPER_MODEL or settings.WHISPER_MODEL))
        seen: dict[str, bool] = {}
        for use, name in names:
            if name not in seen:
                seen[name] = whisper_model_path(name) is not None
            rows.append({"use": use, "name": name, "installed": seen[name]})
    if settings.DIARIZATION_ENABLED:
        repo = settings.DIARIZATION_EMBEDDING_MODEL
        rows.append(
            {"use": "Speaker identification", "name": repo, "installed": embedding_model_path(repo) is not None}
        )
    if settings.MINUTES_AI_ENABLED:
        from apps.minutes import llm

        rows.append({"use": MINUTES_USE, "name": settings.MINUTES_MODEL, "installed": llm.is_installed()})
    return rows
