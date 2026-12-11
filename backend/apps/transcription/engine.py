"""
Speech recognition with Faster-Whisper, run locally.

The model is loaded once per worker process. Only the languages listed in
ASR_LANGUAGES are considered when detecting language, which avoids Whisper
mistaking accented English or Hindi for a related language.
"""

import logging
import threading
from dataclasses import dataclass, field

import numpy as np
from django.conf import settings

from .audio import SAMPLE_RATE

logger = logging.getLogger(__name__)

_model = None
_lock = threading.Lock()


def get_model():
    global _model
    if _model is None:
        with _lock:
            if _model is None:
                from faster_whisper import WhisperModel

                device = settings.WHISPER_DEVICE
                compute = settings.WHISPER_COMPUTE_TYPE or ("float16" if device == "cuda" else "int8")
                logger.info("Loading Whisper model %s on %s (%s)", settings.WHISPER_MODEL, device, compute)
                _model = WhisperModel(
                    settings.WHISPER_MODEL,
                    device=device,
                    compute_type=compute,
                    cpu_threads=settings.WHISPER_CPU_THREADS,
                    download_root=settings.WHISPER_DOWNLOAD_ROOT or None,
                )
    return _model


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
