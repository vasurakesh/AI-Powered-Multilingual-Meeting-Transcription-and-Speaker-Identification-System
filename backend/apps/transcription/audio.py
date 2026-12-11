import subprocess
from pathlib import Path

import numpy as np
from django.conf import settings

SAMPLE_RATE = 16000


class DecodeError(RuntimeError):
    pass


def decode_window(path: Path, start: float, duration: float | None = None) -> np.ndarray:
    """
    Decode [start, start+duration) of any FFmpeg-readable file to 16 kHz mono
    float32, the format Whisper and the VAD expect. Only the window is held in memory.
    """
    args = [settings.FFMPEG_BINARY, "-nostdin", "-v", "error", "-ss", f"{max(0.0, start):.3f}"]
    if duration is not None:
        args += ["-t", f"{max(0.0, duration):.3f}"]
    args += ["-i", str(path), "-map", "0:a:0", "-ac", "1", "-ar", str(SAMPLE_RATE), "-f", "s16le", "-"]
    try:
        proc = subprocess.run(args, capture_output=True, timeout=600, check=False)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise DecodeError(str(exc)) from exc
    if proc.returncode != 0 and not proc.stdout:
        raise DecodeError(proc.stderr.decode(errors="replace").strip()[-300:] or "ffmpeg failed")
    return np.frombuffer(proc.stdout, dtype=np.int16).astype(np.float32) / 32768.0
