"""
A stand-in for the speaker-embedding model: each "voice" is a sine tone, and the
embedding is the energy at each voice's frequency. Mixed audio gives a mixed vector,
like a real embedding of two people talking.
"""

import numpy as np

from apps.transcription.audio import SAMPLE_RATE

VOICE_HZ = [200, 350, 500, 650, 800]


def tone(voice: int, seconds: float, volume: float = 0.3) -> np.ndarray:
    t = np.arange(int(seconds * SAMPLE_RATE)) / SAMPLE_RATE
    return (volume * np.sin(2 * np.pi * VOICE_HZ[voice] * t)).astype(np.float32)


def silence(seconds: float) -> np.ndarray:
    return np.zeros(int(seconds * SAMPLE_RATE), dtype=np.float32)


def fake_embed(clips):
    out = []
    for clip in clips:
        spectrum = np.abs(np.fft.rfft(clip))
        freqs = np.fft.rfftfreq(len(clip), 1 / SAMPLE_RATE)
        vector = np.array([spectrum[np.abs(freqs - hz) < 20].sum() for hz in VOICE_HZ]) + 1e-3
        out.append(vector / np.linalg.norm(vector))
    return np.stack(out).astype(np.float32)


def voice_vector(voice: int) -> np.ndarray:
    return fake_embed([tone(voice, 1.0)])[0]
