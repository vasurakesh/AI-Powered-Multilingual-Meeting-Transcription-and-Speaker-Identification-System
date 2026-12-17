"""
Meeting analytics (spec Module 11).

Everything is computed from the transcript itself, so it always agrees with what users
see, including manual corrections. The functions return plain dicts so later additions
(AI summaries, action items, decisions, minutes) can sit next to them in the same API.
"""

from __future__ import annotations

from collections import Counter
from datetime import date

from django.db.models import Count, F, Q, Sum, Window
from django.db.models.functions import Lag, TruncMonth

from apps.meetings.models import Meeting, MeetingSource
from apps.speakers.models import Speaker
from apps.transcription.models import TranscriptSegment


def visible_meetings(user, date_from: date | None = None, date_to: date | None = None):
    qs = Meeting.objects.filter(pk__in=Meeting.objects.visible_to(user).values("pk")).exclude(
        source=MeetingSource.DICTATION
    )
    if date_from:
        qs = qs.filter(meeting_date__date__gte=date_from)
    if date_to:
        qs = qs.filter(meeting_date__date__lte=date_to)
    return qs


def turn_starts(meetings):
    """Segments that start a speaking turn: the speaker differs from the previous segment's."""
    ranked = (
        TranscriptSegment.objects.filter(meeting__in=meetings)
        .annotate(
            previous_speaker=Window(
                Lag("speaker_id"), partition_by=[F("meeting_id")], order_by=[F("start_timestamp"), F("id")]
            )
        )
        .values("meeting_id", "speaker_id", "previous_speaker")
    )
    # Filtering on a window expression needs Django 4.2+; it becomes a subquery.
    return ranked.filter(speaker_id__isnull=False).filter(
        Q(previous_speaker__isnull=True) | ~Q(previous_speaker=F("speaker_id"))
    )


def overview(user, date_from: date | None = None, date_to: date | None = None, recent: int = 50) -> dict:
    meetings = visible_meetings(user, date_from, date_to)
    totals = meetings.aggregate(
        meetings=Count("pk"),
        recorded=Count("pk", filter=Q(audio_duration__gt=0)),
        seconds=Sum("audio_duration"),
    )
    speakers = Speaker.objects.filter(meeting__in=meetings, segment_count__gt=0)
    speaker_total = speakers.count()
    segments = TranscriptSegment.objects.filter(meeting__in=meetings)
    speech = segments.exclude(speaker=None).aggregate(start=Sum("start_timestamp"), end=Sum("end_timestamp"))
    speaking_seconds = (speech["end"] or 0.0) - (speech["start"] or 0.0)

    turns_by_meeting = Counter(turn_starts(meetings).values_list("meeting_id", flat=True).iterator(chunk_size=5000))
    total_turns = sum(turns_by_meeting.values())

    speakers_by_meeting = dict(speakers.values("meeting_id").annotate(n=Count("pk")).values_list("meeting_id", "n"))
    recorded = totals["recorded"] or 0
    by_month = (
        meetings.annotate(month=TruncMonth("meeting_date"))
        .values("month")
        .annotate(meetings=Count("pk"), seconds=Sum("audio_duration"))
        .order_by("month")
    )
    rows = []
    for m in meetings.select_related("created_by").order_by("-meeting_date", "-created_at")[:recent]:
        rows.append(
            {
                "meeting_id": str(m.meeting_id),
                "meeting_title": m.meeting_title,
                "meeting_date": m.meeting_date.isoformat(),
                "owner": m.created_by.username,
                "duration_seconds": m.audio_duration or 0.0,
                "speakers": speakers_by_meeting.get(m.pk, 0),
                "turns": turns_by_meeting.get(m.pk, 0),
                "processing_status": m.processing_status,
            }
        )
    return {
        "totals": {
            "meetings": totals["meetings"] or 0,
            "recorded_meetings": recorded,
            "recording_hours": round((totals["seconds"] or 0.0) / 3600, 2),
            "speakers_detected": speaker_total,
            "average_speakers_per_meeting": round(speaker_total / recorded, 1) if recorded else 0.0,
            "speaking_turns": total_turns,
            "average_turn_seconds": round(speaking_seconds / total_turns, 1) if total_turns else 0.0,
            "transcript_segments": segments.count(),
        },
        "by_month": [
            {
                "month": row["month"].date().isoformat()[:7] if row["month"] else None,
                "meetings": row["meetings"],
                "recording_hours": round((row["seconds"] or 0.0) / 3600, 2),
            }
            for row in by_month
        ],
        "meetings": rows,
    }


def meeting_speakers(meeting: Meeting) -> dict:
    """Speaker-wise statistics for one meeting, from its chronological transcript."""
    stats: dict[int, dict] = {}
    previous = None
    turn = None
    for seg in meeting.segments.order_by("start_timestamp", "id").values(
        "speaker_id", "start_timestamp", "end_timestamp"
    ):
        sid = seg["speaker_id"]
        length = seg["end_timestamp"] - seg["start_timestamp"]
        if sid is None:
            previous = None
            continue
        s = stats.setdefault(sid, {"seconds": 0.0, "segments": 0, "turns": 0, "longest_turn": 0.0})
        s["seconds"] += length
        s["segments"] += 1
        if sid != previous:
            s["turns"] += 1
            turn = {"speaker": sid, "start": seg["start_timestamp"]}
        s["longest_turn"] = max(s["longest_turn"], seg["end_timestamp"] - turn["start"])
        previous = sid
    duration = meeting.audio_duration or 0.0
    speech = sum(s["seconds"] for s in stats.values())
    speakers = []
    for sp in meeting.speakers.order_by("speaker_code"):
        s = stats.get(sp.pk)
        if not s:
            continue
        speakers.append(
            {
                "id": sp.pk,
                "speaker_code": sp.speaker_code,
                "label": sp.default_label,
                "display_name": sp.display_name,
                "speaking_seconds": round(s["seconds"], 1),
                "share_of_meeting": round(100 * s["seconds"] / duration, 1) if duration else None,
                "share_of_speech": round(100 * s["seconds"] / speech, 1) if speech else None,
                "turns": s["turns"],
                "segments": s["segments"],
                "average_turn_seconds": round(s["seconds"] / s["turns"], 1),
                "longest_turn_seconds": round(s["longest_turn"], 1),
            }
        )
    return {
        "meeting_id": str(meeting.meeting_id),
        "meeting_title": meeting.meeting_title,
        "duration_seconds": duration,
        "speech_seconds": round(speech, 1),
        "silence_share": round(100 * max(0.0, duration - speech) / duration, 1) if duration else None,
        "speakers": speakers,
    }
