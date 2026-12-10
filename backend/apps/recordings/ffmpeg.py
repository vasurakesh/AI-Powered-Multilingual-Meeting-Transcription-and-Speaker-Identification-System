import json
import logging
import subprocess
import uuid
from pathlib import Path

from django.conf import settings

logger = logging.getLogger(__name__)


class FFmpegError(RuntimeError):
    pass


def _run(args: list[str], timeout: int) -> subprocess.CompletedProcess:
    try:
        result = subprocess.run(args, capture_output=True, text=True, timeout=timeout, check=False)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise FFmpegError(str(exc)) from exc
    if result.returncode != 0:
        raise FFmpegError(result.stderr.strip().splitlines()[-1] if result.stderr.strip() else "ffmpeg failed")
    return result


def probe_duration(path: Path) -> float:
    result = _run(
        [settings.FFPROBE_BINARY, "-v", "error", "-show_entries", "format=duration", "-of", "json", str(path)],
        timeout=120,
    )
    try:
        return float(json.loads(result.stdout)["format"]["duration"])
    except (KeyError, TypeError, ValueError) as exc:
        raise FFmpegError(f"Could not read duration of {path.name}") from exc


def decoded_duration(path: Path) -> float:
    """
    Duration found by decoding the whole stream. Needed for MediaRecorder WebM
    files, whose headers carry no duration. Streams from disk; memory use is flat.
    """
    result = _run(
        [
            settings.FFMPEG_BINARY,
            "-nostdin",
            "-v",
            "error",
            "-i",
            str(path),
            "-map",
            "0:a:0",
            "-f",
            "null",
            "-progress",
            "pipe:1",
            "-",
        ],
        timeout=3600,
    )
    seconds = 0.0
    for line in result.stdout.splitlines():
        if line.startswith("out_time_us="):
            try:
                seconds = max(seconds, int(line.split("=", 1)[1]) / 1_000_000)
            except ValueError:
                continue
    return seconds


def concat_to_wav(inputs: list[Path], output: Path, sample_rate: int) -> None:
    """Decode every input in order and write one mono PCM WAV (RF64 when over 4 GB)."""
    if not inputs:
        raise FFmpegError("No audio to assemble.")
    args = [settings.FFMPEG_BINARY, "-nostdin", "-v", "error", "-y"]
    for path in inputs:
        args += ["-i", str(path)]
    streams = "".join(f"[{i}:a:0]" for i in range(len(inputs)))
    args += [
        "-filter_complex",
        f"{streams}concat=n={len(inputs)}:v=0:a=1[out]",
        "-map",
        "[out]",
        "-ac",
        "1",
        "-ar",
        str(sample_rate),
        "-c:a",
        "pcm_s16le",
        "-rf64",
        "auto",
        str(output),
    ]
    tmp = output.with_name(f"{output.stem}.{uuid.uuid4().hex}.tmp.wav")
    args[-1] = str(tmp)
    _run(args, timeout=6 * 3600)
    tmp.replace(output)
