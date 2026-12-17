"""
Making and finding downloadable files.

A request names a format and display options. If an identical file was already made
from the same content (same fingerprint), it is reused; otherwise a background task
makes it. The WAV and a single-take original recording are served straight from the
recordings volume, so nothing is copied.
"""

import hashlib
import json
import logging
import re
import zipfile
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from django.conf import settings
from django.core import signing
from django.db import transaction
from django.db.models import Count, Max
from django.utils import timezone

from apps.meetings.models import AudioStatus, Meeting, TranscriptionMode
from apps.recordings import storage
from apps.recordings.ffmpeg import _run

from . import document
from .models import AUDIO_KINDS, MINUTES_KINDS, TRANSCRIPT_KINDS, ExportKind, ExportStatus, MeetingExport

logger = logging.getLogger(__name__)

EXTENSIONS = {
    ExportKind.PDF: "pdf",
    ExportKind.DOCX: "docx",
    ExportKind.TXT: "txt",
    ExportKind.SRT: "srt",
    ExportKind.JSON: "json",
    ExportKind.WAV: "wav",
    ExportKind.MP3: "mp3",
    ExportKind.MOM_XLSX: "xlsx",
    ExportKind.MOM_DOCX: "docx",
}
CONTENT_TYPES = {
    "pdf": "application/pdf",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "txt": "text/plain; charset=utf-8",
    "srt": "application/x-subrip; charset=utf-8",
    "json": "application/json; charset=utf-8",
    "wav": "audio/wav",
    "mp3": "audio/mpeg",
    "webm": "audio/webm",
    "ogg": "audio/ogg",
    "m4a": "audio/mp4",
    "zip": "application/zip",
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
}
DOWNLOAD_SALT = "exports.download"


class ExportError(ValueError):
    """The export cannot be made in the meeting's current state."""


# ---------------------------------------------------------------------------
# Options and fingerprints


def _zone_name(raw: dict) -> str:
    tz = raw.get("tz") or settings.TIME_ZONE
    try:
        ZoneInfo(tz)
    except (ZoneInfoNotFoundError, ValueError):
        tz = settings.TIME_ZONE
    return tz


def normalise_options(meeting: Meeting, kind: str, raw: dict) -> dict:
    if kind in MINUTES_KINDS:
        return {"tz": _zone_name(raw)}
    if kind not in TRANSCRIPT_KINDS:
        return {}
    mode = raw.get("mode") or meeting.transcription_mode
    if mode not in TranscriptionMode.values:
        raise ExportError(f"Unknown transcript mode '{mode}'.")
    timestamps = raw.get("timestamps") or "clock"
    if timestamps not in ("clock", "elapsed"):
        raise ExportError("timestamps must be 'clock' or 'elapsed'.")
    return {"mode": mode, "timestamps": timestamps, "tz": _zone_name(raw)}


def fingerprint(meeting: Meeting, kind: str, options: dict) -> str:
    """Changes whenever anything the file shows changes."""
    parts: dict = {"kind": kind, "options": options, "audio": [meeting.audio_file, meeting.audio_duration]}
    if kind in MINUTES_KINDS:
        minutes = getattr(meeting, "minutes", None)
        items = minutes.items.aggregate(n=Count("id"), changed=Max("updated_at")) if minutes else {}
        parts.update(
            details=[meeting.meeting_title, str(meeting.meeting_date), str(meeting.start_time)],
            minutes=[minutes.pk, str(minutes.updated_at), str(minutes.generated_at)] if minutes else None,
            items=[items.get("n"), str(items.get("changed"))],
            names=list(meeting.speakers.order_by("pk").values_list("pk", "speaker_code", "speaker_name")),
        )
    elif kind in TRANSCRIPT_KINDS:
        seg = meeting.segments.aggregate(n=Count("id"), changed=Max("updated_at"))
        spk = meeting.speakers.aggregate(n=Count("id"), changed=Max("updated_at"))
        parts.update(
            details=[
                meeting.meeting_title,
                meeting.description,
                str(meeting.meeting_date),
                str(meeting.start_time),
                str(meeting.end_time),
                str(meeting.refined_at),
            ],
            segments=[seg["n"], str(seg["changed"])],
            speakers=[spk["n"], str(spk["changed"])],
            names=list(meeting.speakers.order_by("pk").values_list("pk", "speaker_code", "speaker_name")),
            chunks=meeting.audio_chunks.count(),
        )
    else:
        parts["takes"] = list(meeting.takes.order_by("index").values_list("index", "duration", "stream_file"))
    return hashlib.sha256(json.dumps(parts, sort_keys=True, default=str).encode()).hexdigest()


# ---------------------------------------------------------------------------
# Paths and names


def exports_root() -> Path:
    path = Path(settings.EXPORTS_ROOT)
    path.mkdir(parents=True, exist_ok=True)
    return path


def export_absolute(relative: str) -> Path:
    resolved = (exports_root() / relative).resolve()
    if exports_root().resolve() not in resolved.parents:
        raise ValueError("Path escapes the exports root.")
    return resolved


def file_absolute(export: MeetingExport) -> Path:
    return storage.absolute(export.file_path) if export.in_recordings else export_absolute(export.file_path)


def download_name(meeting: Meeting, ext: str, suffix: str = "") -> str:
    """'Monthly software review - 2026-12-11.pdf' (characters Windows forbids removed)."""
    title = re.sub(r'[\\/:*?"<>|\x00-\x1f]+', " ", meeting.meeting_title).strip(" .") or "meeting"
    day = (meeting.start_time or meeting.meeting_date).astimezone(ZoneInfo(settings.TIME_ZONE)).date().isoformat()
    return f"{title[:120]} - {day}{suffix}.{ext}"


# ---------------------------------------------------------------------------
# Requesting


def request_export(meeting: Meeting, kind: str, raw_options: dict, user) -> MeetingExport:
    if kind not in ExportKind.values:
        raise ExportError(f"Unknown format '{kind}'.")
    if kind in AUDIO_KINDS and meeting.audio_status not in (AudioStatus.READY, AudioStatus.INCOMPLETE):
        raise ExportError("The recording is not available yet. It is ready a few seconds after the meeting is stopped.")
    if kind in TRANSCRIPT_KINDS and not meeting.segments.exists():
        raise ExportError("This meeting has no transcript yet.")
    if kind in MINUTES_KINDS:
        from apps.minutes.models import MeetingMinutes, MinutesStatus

        minutes = MeetingMinutes.objects.filter(meeting=meeting).first()
        if minutes is None or minutes.status != MinutesStatus.READY:
            raise ExportError("Generate the Minutes of Meeting first.")
    options = normalise_options(meeting, kind, raw_options)
    fp = fingerprint(meeting, kind, options)

    existing = (
        MeetingExport.objects.filter(meeting=meeting, file_type=kind, fingerprint=fp)
        .exclude(status=ExportStatus.FAILED)
        .first()
    )
    if existing and (existing.status == ExportStatus.PENDING or file_absolute(existing).exists()):
        return existing

    export = MeetingExport.objects.create(
        meeting=meeting, file_type=kind, options=options, fingerprint=fp, created_by=user
    )
    if kind == ExportKind.WAV or (kind == ExportKind.ORIGINAL and _single_take(meeting)):
        _serve_from_recordings(export)  # nothing to make
        return export

    def queue():
        from .tasks import build_export_task

        build_export_task.delay(export.pk)

    transaction.on_commit(queue)
    return export


def _single_take(meeting: Meeting):
    takes = [t for t in meeting.takes.order_by("index") if t.next_sequence > 0]
    return takes[0] if len(takes) == 1 else None


def _serve_from_recordings(export: MeetingExport) -> None:
    meeting = export.meeting
    if export.file_type == ExportKind.WAV:
        rel, name = meeting.audio_file, download_name(meeting, "wav")
    else:
        take = _single_take(meeting)
        ext = Path(take.stream_file).suffix.lstrip(".")
        rel, name = take.stream_file, download_name(meeting, ext, " (original recording)")
    export.file_path = rel
    export.in_recordings = True
    export.file_name = name
    export.size_bytes = storage.absolute(rel).stat().st_size
    export.status = ExportStatus.READY
    export.generated_at = timezone.now()
    export.save()


# ---------------------------------------------------------------------------
# Building (Celery task body)


def build(export: MeetingExport) -> MeetingExport:
    meeting = export.meeting
    kind = export.file_type
    if kind == ExportKind.WAV or (kind == ExportKind.ORIGINAL and _single_take(meeting)):
        _serve_from_recordings(export)
        return export
    folder = exports_root() / str(meeting.meeting_id)
    folder.mkdir(parents=True, exist_ok=True)
    ext = "zip" if kind == ExportKind.ORIGINAL else EXTENSIONS[kind]
    final = folder / f"export_{export.pk}.{ext}"
    partial = final.with_suffix(final.suffix + ".part")

    if kind in TRANSCRIPT_KINDS:
        partial.write_bytes(render_transcript(meeting, kind, export.options))
        name = download_name(meeting, ext)
    elif kind in MINUTES_KINDS:
        partial.write_bytes(render_minutes(meeting, kind, export.options))
        name = download_name(meeting, ext, " - MoM")
    elif kind == ExportKind.MP3:
        _encode_mp3(meeting, partial)
        name = download_name(meeting, "mp3")
    else:
        _zip_takes(meeting, partial)
        name = download_name(meeting, "zip", " (original recording)")
    partial.replace(final)  # appears complete or not at all

    export.file_path = str(final.relative_to(exports_root()))
    export.file_name = name
    export.size_bytes = final.stat().st_size
    export.status = ExportStatus.READY
    export.generated_at = timezone.now()
    export.error = ""
    export.save()
    _remove_superseded(export)
    return export


def render_transcript(meeting: Meeting, kind: str, options: dict) -> bytes:
    from .docx_render import render_docx
    from .pdf_render import render_pdf
    from .text import render_json, render_srt, render_txt

    doc = document.build(
        meeting, mode=options.get("mode"), timestamps=options.get("timestamps", "clock"), tz=options.get("tz")
    )
    renderer = {
        ExportKind.PDF: render_pdf,
        ExportKind.DOCX: render_docx,
        ExportKind.TXT: render_txt,
        ExportKind.SRT: render_srt,
        ExportKind.JSON: render_json,
    }[kind]
    return renderer(doc)


def render_minutes(meeting: Meeting, kind: str, options: dict) -> bytes:
    from apps.minutes.models import MeetingMinutes
    from apps.minutes.render import render_docx, render_xlsx

    minutes = MeetingMinutes.objects.select_related("meeting").get(meeting=meeting)
    renderer = render_xlsx if kind == ExportKind.MOM_XLSX else render_docx
    return renderer(minutes, options.get("tz"))


def _encode_mp3(meeting: Meeting, out: Path) -> None:
    """MP3 from the final recording: VBR around 190 kbit/s, well above what speech needs."""
    source = storage.absolute(meeting.audio_file)
    _run(
        [
            settings.FFMPEG_BINARY,
            "-nostdin",
            "-v",
            "error",
            "-y",
            "-i",
            str(source),
            "-codec:a",
            "libmp3lame",
            "-q:a",
            "2",
            "-metadata",
            f"title={meeting.meeting_title}",
            "-metadata",
            "comment=Recorded with MeetScribe",
            "-f",
            "mp3",
            str(out),
        ],
        timeout=6 * 3600,
    )


def _zip_takes(meeting: Meeting, out: Path) -> None:
    """Several takes (after a reload or microphone change): each file exactly as the browser recorded it."""
    takes = [t for t in meeting.takes.order_by("index") if t.next_sequence > 0]
    notes = ["Original browser recordings, one file per take, exactly as uploaded.", ""]
    with zipfile.ZipFile(out, "w", compression=zipfile.ZIP_STORED, allowZip64=True) as archive:
        for take in takes:
            path = storage.absolute(take.stream_file)
            if not path.exists():
                continue
            archive.write(path, arcname=path.name)
            notes.append(
                f"{path.name}: starts at {document.format_elapsed(take.start_offset)} of the meeting"
                + (f", {take.duration:.1f} s" if take.duration else "")
            )
        archive.writestr("README.txt", "\r\n".join(notes) + "\r\n")


def _remove_superseded(export: MeetingExport) -> None:
    """Older files of the same format and options are out of date: delete them."""
    older = MeetingExport.objects.filter(
        meeting=export.meeting, file_type=export.file_type, options=export.options
    ).exclude(pk=export.pk)
    for old in older:
        if not old.in_recordings and old.file_path:
            try:
                export_absolute(old.file_path).unlink(missing_ok=True)
            except (OSError, ValueError):
                logger.warning("Could not delete old export %s", old.file_path)
        old.delete()


def fail(export: MeetingExport, exc: Exception) -> None:
    export.status = ExportStatus.FAILED
    export.error = str(exc)[:2000] or exc.__class__.__name__
    export.save(update_fields=["status", "error"])


# ---------------------------------------------------------------------------
# Download links


def download_token(export: MeetingExport, user) -> str:
    return signing.dumps({"e": export.pk, "u": user.pk}, salt=DOWNLOAD_SALT, compress=True)


def read_download_token(token: str) -> tuple[int, int]:
    data = signing.loads(token, salt=DOWNLOAD_SALT, max_age=settings.EXPORT_LINK_SECONDS)
    return int(data["e"]), int(data["u"])


def content_type(export: MeetingExport) -> str:
    return CONTENT_TYPES.get(Path(export.file_name).suffix.lstrip(".").lower(), "application/octet-stream")
