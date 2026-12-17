"""
Making the Minutes of Meeting (MoM) from the final transcript.

The transcript is read in parts small enough for the local model. Each part is a list of
numbered speaker turns; the model answers with the points it finds and the line each comes
from, so the speaker and the time a point was raised come from the transcript itself.
Deadlines ("by Friday") are worked out from the meeting date.
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
from dataclasses import dataclass
from datetime import datetime, timedelta

from django.conf import settings
from django.db import transaction
from django.db.models import Count, Max
from django.utils import timezone

from apps.exports import document
from apps.meetings.models import Meeting, ProcessingStatus, TranscriptionMode

from . import dates, llm, rules
from .models import ItemCategory, MeetingMinutes, MinutesItem, MinutesMethod, MinutesStatus

logger = logging.getLogger(__name__)

LOCK_SECONDS = 20 * 60  # renewed after each part; a run that stops renewing it was interrupted
UNIT_MAX_WORDS = 120  # a long speaker turn is split into several numbered lines


class MinutesError(ValueError):
    """The minutes cannot be made in the meeting's current state."""


@dataclass
class Unit:
    """One numbered transcript line given to the model: part of a speaker turn."""

    number: int
    speaker: str
    text: str
    start: float
    clock: datetime | None


# ---------------------------------------------------------------------------
# State


def transcript_version(meeting: Meeting) -> str:
    """Changes whenever the transcript or a speaker name changes, so the page can say the MoM is out of date."""
    seg = meeting.segments.aggregate(n=Count("id"), changed=Max("updated_at"))
    names = list(meeting.speakers.order_by("pk").values_list("pk", "speaker_name"))
    parts = [seg["n"], str(seg["changed"]), names, str(meeting.refined_at)]
    return hashlib.sha256(json.dumps(parts, default=str).encode()).hexdigest()[:32]


def generation_blocker(meeting: Meeting) -> str | None:
    """Why minutes cannot be generated now, or None."""
    if meeting.processing_status != ProcessingStatus.COMPLETED:
        return "The minutes can be generated once the meeting is transcribed and refined completely."
    if not meeting.segments.exists():
        return "This meeting has no transcript."
    return None


def is_interrupted(minutes: MeetingMinutes) -> bool:
    return (
        minutes.status == MinutesStatus.GENERATING
        and minutes.lock_until is not None
        and minutes.lock_until < timezone.now()
    )


def request_generation(meeting: Meeting, user) -> MeetingMinutes:
    """Start (or restart) making the minutes in the background. Edits to an earlier MoM are replaced."""
    blocker = generation_blocker(meeting)
    if blocker:
        raise MinutesError(blocker)
    with transaction.atomic():
        minutes, _ = MeetingMinutes.objects.select_for_update().get_or_create(meeting=meeting)
        if minutes.status == MinutesStatus.GENERATING and minutes.lock_until and not is_interrupted(minutes):
            return minutes  # already running
        minutes.status = MinutesStatus.GENERATING
        minutes.progress = 0.0
        minutes.error = ""
        minutes.requested_by = user
        minutes.requested_at = timezone.now()
        minutes.lock_until = timezone.now() + timedelta(seconds=LOCK_SECONDS)
        minutes.save()

        def queue():
            from .tasks import generate_minutes_task

            generate_minutes_task.delay(minutes.pk)

        transaction.on_commit(queue)
    return minutes


# ---------------------------------------------------------------------------
# Generating


def transcript_units(meeting: Meeting) -> list[Unit]:
    doc = document.build(meeting, mode=TranscriptionMode.ENGLISH, timestamps="clock")
    units: list[Unit] = []
    for turn in doc.turns:
        speaker = turn.speaker
        label = f"Person {speaker.code}" if speaker.code else "Unknown speaker"
        if speaker.name:
            label += f" ({speaker.name})"
        current: list[str] = []
        first = None
        for line in turn.lines:
            text = line.english.strip()
            if not text:
                continue
            if current and len(" ".join(current).split()) + len(text.split()) > UNIT_MAX_WORDS:
                units.append(Unit(len(units) + 1, label, " ".join(current), first.start, first.clock))
                current = []
            if not current:
                first = line
            current.append(text)
        if current:
            units.append(Unit(len(units) + 1, label, " ".join(current), first.start, first.clock))
    return units


def chunks(units: list[Unit], max_words: int, overlap: int = 2) -> list[list[Unit]]:
    """Parts of about max_words, each starting with the last `overlap` lines of the one before (for context)."""
    parts: list[list[Unit]] = []
    current: list[Unit] = []
    words = 0
    for unit in units:
        n = len(unit.text.split())
        if current and words + n > max_words:
            parts.append(current)
            current = current[-overlap:] if overlap else []
            words = sum(len(u.text.split()) for u in current)
        current.append(unit)
        words += n
    if current and (not parts or current[-1] is not parts[-1][-1]):
        parts.append(current)
    return parts


def numbered(units: list[Unit]) -> str:
    return "\n".join(f"[L{u.number}] {u.speaker}: {u.text}" for u in units)


def _words(text: str) -> set[str]:
    return {w for w in re.findall(r"[a-z0-9]+", text.lower()) if len(w) > 2}


def _same_point(a: str, b: str) -> bool:
    wa, wb = _words(a), _words(b)
    if not wa or not wb:
        return a.strip().lower() == b.strip().lower()
    return len(wa & wb) / min(len(wa), len(wb)) >= 0.75


def _local_date(meeting: Meeting, when: datetime | None):
    tz = document.zone(None)
    return (when or meeting.start_time or meeting.meeting_date).astimezone(tz).date()


def _clean_person(person: str, unit: Unit | None, names: dict[str, str]) -> str:
    """Who the point belongs to; the speaker who raised it when the model could not tell."""
    person = person.strip().strip(".")
    label = re.match(r"^person (\d+)\b", person, re.IGNORECASE)
    if label and names.get(label.group(1)):
        return names[label.group(1)]  # "Person 2" -> "Vikram" when the speaker has been named
    if person.lower() in {"everyone", "all", "team", "the team", "all members"}:
        return "All"
    if person.lower() in {"", "unknown", "n/a", "none"}:
        if unit is None:
            return ""
        return _clean_person(unit.speaker, None, names) if unit.speaker.startswith("Person") else unit.speaker
    return person[:255]


def build_items(meeting: Meeting, units: list[Unit], points: list[llm.RawPoint]) -> list[MinutesItem]:
    by_number = {u.number: u for u in units}
    names = {str(code): name for code, name in meeting.speakers.values_list("speaker_code", "speaker_name") if name}
    tz = document.zone(None)
    items: list[MinutesItem] = []
    for point in points:
        unit = by_number.get(point.line) if point.line else None
        category = ItemCategory.ACTION if point.category == "action" else ItemCategory.INFO
        duplicate = next((i for i in items if i.category == category and _same_point(i.content, point.point)), None)
        if duplicate:
            if not duplicate.due_text and point.due:
                duplicate.due_text = point.due[:255]
            continue
        item = MinutesItem(
            category=category,
            content=point.point[:4000],
            person=_clean_person(point.person, unit, names),
            due_text=point.due[:255] if category == ItemCategory.ACTION else "",
            raised_at=unit.clock if unit else None,
            source_start=unit.start if unit else None,
            speaker_label=unit.speaker if unit else "",
        )
        items.append(item)
    for item in items:
        if item.due_text:
            deadline = dates.parse_deadline(item.due_text, _local_date(meeting, item.raised_at))
            if deadline:
                item.due_at = timezone.make_aware(deadline.as_datetime(), tz)
                item.due_has_time = deadline.at is not None
    items.sort(key=lambda i: (i.source_start is None, i.source_start or 0))
    for position, item in enumerate(items, start=1):
        item.position = position
    return items


def use_ai() -> bool:
    return settings.MINUTES_AI_ENABLED and llm.is_installed()


def generate(minutes: MeetingMinutes, on_progress=None) -> MeetingMinutes:
    """Read the whole transcript and replace the MoM items (Celery task body)."""
    meeting = minutes.meeting
    version = transcript_version(meeting)
    units = transcript_units(meeting)
    method = MinutesMethod.AI if use_ai() else MinutesMethod.RULES
    points: list[llm.RawPoint] = []
    if method == MinutesMethod.AI:
        parts = chunks(units, settings.MINUTES_CHUNK_WORDS)
        for index, part in enumerate(parts, start=1):
            points.extend(llm.extract(numbered(part)))
            _progress(minutes, index / len(parts), on_progress)
    else:
        points = rules.extract([(u.number, u.speaker, u.text) for u in units])
    items = build_items(meeting, units, points)
    with transaction.atomic():
        minutes.items.all().delete()
        for item in items:
            item.minutes = minutes
        MinutesItem.objects.bulk_create(items)
        minutes.status = MinutesStatus.READY
        minutes.method = method
        minutes.model_name = settings.MINUTES_MODEL if method == MinutesMethod.AI else ""
        minutes.progress = 1.0
        minutes.error = ""
        minutes.transcript_version = version
        minutes.generated_at = timezone.now()
        minutes.lock_until = None
        minutes.save()
    logger.info("Minutes for %s: %d points (%s)", meeting.meeting_id, len(items), method)
    return minutes


def _progress(minutes: MeetingMinutes, value: float, on_progress) -> None:
    minutes.progress = round(min(value, 0.99), 3)
    minutes.lock_until = timezone.now() + timedelta(seconds=LOCK_SECONDS)
    MeetingMinutes.objects.filter(pk=minutes.pk).update(
        progress=minutes.progress, lock_until=minutes.lock_until, updated_at=timezone.now()
    )
    if on_progress:
        on_progress(minutes)


def fail(minutes: MeetingMinutes, exc: Exception) -> None:
    minutes.status = MinutesStatus.FAILED
    minutes.error = (str(exc) or exc.__class__.__name__)[:2000]
    minutes.lock_until = None
    minutes.save(update_fields=["status", "error", "lock_until", "updated_at"])


# ---------------------------------------------------------------------------
# Display


def when_text(item: MinutesItem, tz) -> str:
    """The Date & Time column: the deadline of an action point, else when the point was raised."""
    if item.due_at:
        due = item.due_at.astimezone(tz)
        text = f"{due.day} {due.strftime('%b %Y')}"
        if item.due_has_time:
            text += due.strftime(", %I:%M %p").replace(" 0", " ")
        return f"Due: {text}"
    if item.due_text:
        return f"Due: {item.due_text}"
    if item.raised_at:
        at = item.raised_at.astimezone(tz)
        return f"{at.day} {at.strftime('%b %Y')}" + at.strftime(", %I:%M %p").replace(" 0", " ")
    return ""
