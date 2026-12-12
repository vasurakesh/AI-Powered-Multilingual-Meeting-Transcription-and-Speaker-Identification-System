"""
Speaker embeddings with Pyannote, run locally.

The default model (pyannote/wespeaker-voxceleb-resnet34-LM, CC-BY-4.0) is not
gated, so no Hugging Face token is needed. It is downloaded once into the model
cache (HF_HOME) and loaded once per worker process.
"""

import logging
import threading

import numpy as np
from django.conf import settings

from apps.transcription import model_check
from apps.transcription.audio import SAMPLE_RATE

logger = logging.getLogger(__name__)

_model = None
_device = None
_lock = threading.Lock()


def get_model():
    global _model, _device
    if _model is None:
        with _lock:
            if _model is None:
                import torch
                from pyannote.audio import Model

                device = settings.DIARIZATION_DEVICE
                if device == "cuda" and not torch.cuda.is_available():
                    logger.warning("DIARIZATION_DEVICE=cuda but no GPU is visible; using CPU")
                    device = "cpu"
                logger.info("Loading speaker embedding model %s on %s", settings.DIARIZATION_EMBEDDING_MODEL, device)
                try:
                    model = Model.from_pretrained(settings.DIARIZATION_EMBEDDING_MODEL)
                except Exception as exc:
                    if model_check.is_missing_model_error(exc):
                        raise model_check.ModelNotInstalled(
                            model_check.missing_embedding_message(settings.DIARIZATION_EMBEDDING_MODEL)
                        ) from exc
                    raise
                if model is None:
                    raise RuntimeError(f"Could not load {settings.DIARIZATION_EMBEDDING_MODEL}")
                _device = torch.device(device)
                model.eval()
                _model = model.to(_device)
    return _model


def normalize(vectors: np.ndarray) -> np.ndarray:
    vectors = np.atleast_2d(np.asarray(vectors, dtype=np.float32))
    norms = np.linalg.norm(vectors, axis=1, keepdims=True)
    return vectors / np.maximum(norms, 1e-9)


def embed(clips: list[np.ndarray]) -> np.ndarray:
    """One L2-normalised voice embedding per clip (16 kHz mono float32). Clips of equal length are batched."""
    import torch

    model = get_model()
    out: list[np.ndarray | None] = [None] * len(clips)
    by_length: dict[int, list[int]] = {}
    for i, clip in enumerate(clips):
        if len(clip) < SAMPLE_RATE // 4:  # too short for a meaningful embedding: pad by repeating
            clip = np.resize(clip, SAMPLE_RATE // 4) if len(clip) else np.zeros(SAMPLE_RATE // 4, np.float32)
            clips[i] = clip
        by_length.setdefault(len(clip), []).append(i)
    with torch.inference_mode():
        for indices in by_length.values():
            for start in range(0, len(indices), 32):
                batch = indices[start : start + 32]
                waveforms = torch.from_numpy(np.stack([clips[i] for i in batch]).astype(np.float32))[:, None, :]
                vectors = model(waveforms.to(_device)).detach().cpu().numpy()
                for i, vector in zip(batch, vectors, strict=True):
                    out[i] = vector
    return normalize(np.stack(out))
