"""
Filesystem layout under RECORDINGS_ROOT (a persistent Docker volume):

    <meeting_id>/take_001/000000.part   raw chunk as uploaded
    <meeting_id>/take_001.webm          chunks of take 1 joined in order
    <meeting_id>/meeting.wav            final recording (all takes, PCM WAV)

Paths stored in the database are relative to RECORDINGS_ROOT, so the volume
can be mounted elsewhere without a migration.
"""

from pathlib import Path

from django.conf import settings

EXTENSIONS = {"audio/webm": "webm", "audio/ogg": "ogg", "audio/mp4": "m4a"}


def root() -> Path:
    path = Path(settings.RECORDINGS_ROOT)
    path.mkdir(parents=True, exist_ok=True)
    return path


def absolute(relative: str) -> Path:
    resolved = (root() / relative).resolve()
    if root().resolve() not in resolved.parents:
        raise ValueError("Path escapes the recordings root.")
    return resolved


def meeting_dir(meeting) -> str:
    return str(meeting.meeting_id)


def take_stream_path(meeting, index: int, mime_type: str) -> str:
    return f"{meeting_dir(meeting)}/take_{index:03d}.{EXTENSIONS.get(mime_type, 'bin')}"


def chunk_path(meeting, take_index: int, sequence: int) -> str:
    return f"{meeting_dir(meeting)}/take_{take_index:03d}/{sequence:06d}.part"


def final_audio_path(meeting) -> str:
    return f"{meeting_dir(meeting)}/meeting.wav"


def base_mime(content_type: str) -> str:
    """'audio/webm;codecs=opus' -> 'audio/webm'."""
    return content_type.split(";", 1)[0].strip().lower()
