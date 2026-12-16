"""
Speech recognition with Faster-Whisper, run locally.

The model is loaded once per worker process. Only the languages listed in
ASR_LANGUAGES are considered when detecting language, which avoids Whisper
mistaking accented English or Hindi for a related language.
"""

import logging
import threading
from contextlib import contextmanager
from dataclasses import dataclass, field

import numpy as np
from django.conf import settings

from . import model_check
from .audio import SAMPLE_RATE

logger = logging.getLogger(__name__)

_model = None
_model_name: str | None = None
_cache: dict[str, object] = {}  # other loaded models, kept when WHISPER_KEEP_MODELS is on
_override: str | None = None  # set by use_model() for the post-meeting pass
_lock = threading.Lock()


def model_name() -> str:
    return _override or settings.WHISPER_MODEL


def default_compute_type(device: str) -> str:
    """int8 on CPU; on a GPU float16 where it is supported, else int8_float32 (Pascal, compute capability 6.1)."""
    if device != "cuda":
        return "int8"
    try:
        import ctranslate2

        supported = ctranslate2.get_supported_compute_types("cuda")
    except Exception:  # noqa: BLE001 - no usable GPU: let WhisperModel report the real error
        return "float16"
    for choice in ("float16", "int8_float32", "float32"):
        if choice in supported:
            return choice
    return "float32"


def get_model():
    """
    The Whisper model in use. By default only one is kept in memory and switching models
    unloads the other. With WHISPER_KEEP_MODELS (default on a GPU) every model loaded stays
    loaded, so a worker that does both live and final passes does not reload on each switch.
    """
    global _model, _model_name
    name = model_name()
    if _model is None or _model_name != name:
        with _lock:
            if _model is None or _model_name != name:
                if settings.WHISPER_KEEP_MODELS:
                    if _model is not None and _model_name:
                        _cache[_model_name] = _model
                    if name in _cache:
                        _model, _model_name = _cache.pop(name), name
                        return _model
                _model = None  # free the previous model before loading another
                _model = _load(name)
                _model_name = name
    return _model


def _load(name: str):
    from faster_whisper import WhisperModel

    device = settings.WHISPER_DEVICE
    compute = settings.WHISPER_COMPUTE_TYPE or default_compute_type(device)
    logger.info("Loading Whisper model %s on %s (%s)", name, device, compute)
    try:
        return WhisperModel(
            name,
            device=device,
            compute_type=compute,
            cpu_threads=settings.WHISPER_CPU_THREADS,
            download_root=settings.WHISPER_DOWNLOAD_ROOT or None,
        )
    except Exception as exc:
        if model_check.is_missing_model_error(exc):
            raise model_check.ModelNotInstalled(model_check.missing_whisper_message(name)) from exc
        raise


@contextmanager
def use_model(name: str | None):
    """Run the enclosed recognition with another Whisper model (None or "" = the default)."""
    global _override
    previous = _override
    _override = name or None
    try:
        yield
    finally:
        _override = previous


@dataclass
class LanguageGuess:
    code: str
    probability: float
    mixed: bool
    probabilities: dict[str, float] = field(default_factory=dict)


def detect_language(audio: np.ndarray, allowed: list[str] | None = None) -> LanguageGuess:
    """Most likely language among the allowed ones; `mixed` when a second allowed language is also plausible."""
    allowed = allowed or settings.ASR_LANGUAGES
    _, _, all_probs = get_model().detect_language(audio=audio[: 30 * SAMPLE_RATE])
    probs = {code: p for code, p in all_probs if code in allowed}
    if not probs:
        return LanguageGuess(allowed[0], 0.0, False)
    total = sum(probs.values()) or 1.0
    ranked = sorted(((p / total, c) for c, p in probs.items()), reverse=True)
    best_p, best = ranked[0]
    mixed = len(ranked) > 1 and ranked[1][0] >= settings.ASR_MIXED_LANGUAGE_THRESHOLD
    return LanguageGuess(best, best_p, mixed, {c: round(p, 4) for p, c in ranked})


@dataclass
class Recognized:
    start: float
    end: float
    text: str
    words: list
    avg_logprob: float
    no_speech_prob: float


def transcribe(audio: np.ndarray, language: str, *, initial_prompt: str | None = None) -> list[Recognized]:
    segments, _ = get_model().transcribe(
        audio,
        language=language,
        task="transcribe",
        beam_size=settings.WHISPER_BEAM_SIZE,
        word_timestamps=True,
        vad_filter=True,
        condition_on_previous_text=False,
        initial_prompt=initial_prompt,
    )
    out = []
    for s in segments:
        text = s.text.strip()
        if not text:
            continue
        words = [[round(w.start, 2), round(w.end, 2), w.word, round(w.probability, 3)] for w in (s.words or [])]
        out.append(Recognized(s.start, s.end, text, words, s.avg_logprob, s.no_speech_prob))
    return out


def translate_to_english(audio: np.ndarray, language: str) -> str:
    """Whisper's speech translation: audio in `language` -> English text."""
    segments, _ = get_model().transcribe(
        audio,
        language=language,
        task="translate",
        beam_size=settings.WHISPER_BEAM_SIZE,
        without_timestamps=True,
        condition_on_previous_text=False,
    )
    return " ".join(s.text.strip() for s in segments).strip()
