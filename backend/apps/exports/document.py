"""
The transcript as every export format sees it: meeting details, speakers and the
chronological sequence of speaker turns, with each line's timestamp worked out once.

Timestamps:
- `start`/`end` are seconds on the meeting timeline (pauses excluded), as stored.
- `audio_start`/`audio_end` are positions in the downloadable recording (meeting.wav),
  from each take's measured offset, so subtitles line up with the audio file.
- `clock` is the wall-clock time the words were spoken, from the browser time stamped on
  each audio chunk, so pauses in the meeting are accounted for.
"""

import bisect
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from django.conf import settings
from django.utils import timezone

from apps.meetings.models import Meeting, MeetingSource, TranscriptionMode
from apps.speakers.services import turn_counts
from apps.transcription.models import TranscriptSegment

LANGUAGE_NAMES = {"en": "English", "hi": "Hindi"}
# Dictation: a pause this long (seconds) starts a new paragraph.
PARAGRAPH_GAP_SECONDS = 2.5


def language_name(code: str) -> str:
    return LANGUAGE_NAMES.get(code, code.upper())


def zone(name: str | None) -> ZoneInfo:
    try:
        return ZoneInfo(name or settings.TIME_ZONE)
    except (ZoneInfoNotFoundError, ValueError):
        return ZoneInfo(settings.TIME_ZONE)


def format_elapsed(seconds: float) -> str:
    seconds = max(0, int(seconds))
    return f"{seconds // 3600:02d}:{seconds % 3600 // 60:02d}:{seconds % 60:02d}"


@dataclass
class SpeakerInfo:
    id: int | None
    code: int | None
    name: str
    seconds: float = 0.0
    share: float = 0.0
    turns: int = 0
    segments: int = 0

    @property
    def label(self) -> str:
        return f"PERSON {self.code}" if self.code else "UNKNOWN SPEAKER"

    @property
    def heading(self) -> str:
        return f"{self.label} ({self.name})" if self.name else self.label

    @property
    def display_name(self) -> str:
        return self.name or (f"Person {self.code}" if self.code else "Unknown speaker")


@dataclass
class Line:
    id: int
    start: float
    end: float
    audio_start: float
    audio_end: float
    clock: datetime | None
    language: str
    mixed: bool
    original_text: str
    english_text: str
    is_final: bool
    is_manually_edited: bool

    @property
    def english(self) -> str:
        return self.english_text or self.original_text

    @property
    def show_original(self) -> bool:
        return self.language != "en" and bool(self.original_text) and self.original_text != self.english


@dataclass
class Turn:
    speaker: SpeakerInfo
    lines: list[Line] = field(default_factory=list)


@dataclass
class TranscriptDocument:
    meeting: Meeting
    title: str
    description: str
    meeting_date: datetime
    started: datetime | None
    ended: datetime | None
    duration: float
    tz: ZoneInfo
    mode: str  # TranscriptionMode value
    timestamps: str  # "clock" or "elapsed"
    is_final: bool
    speakers: list[SpeakerInfo]
    turns: list[Turn]
    generated_at: datetime

    @property
    def lines(self) -> list[Line]:
        return [line for turn in self.turns for line in turn.lines]

    @property
    def is_dictation(self) -> bool:
        """One person dictating: written as plain paragraphs, without speaker headings."""
        return self.meeting.source == MeetingSource.DICTATION

    @property
    def kind(self) -> str:
        return "Dictation" if self.is_dictation else "Meeting transcript"

    def paragraphs(self, gap: float = PARAGRAPH_GAP_SECONDS) -> list[list[Line]]:
        """Lines joined into paragraphs, a new one after a pause of `gap` seconds or longer (dictation)."""
        out: list[list[Line]] = []
        for line in self.lines:
            if out and line.start - out[-1][-1].end < gap:
                out[-1].append(line)
            else:
                out.append([line])
        return out

    @staticmethod
    def join(texts) -> str:
        return " ".join(t.strip() for t in texts if t and t.strip())

    @property
    def bilingual(self) -> bool:
        return self.mode == TranscriptionMode.ORIGINAL_AND_ENGLISH

    @property
    def languages(self) -> list[str]:
        seen: dict[str, None] = {}
        for line in self.lines:
            seen.setdefault(line.language, None)
        return [language_name(code) for code in seen]

    def stamp(self, line: Line) -> str:
        if self.timestamps == "clock" and line.clock is not None:
            return line.clock.astimezone(self.tz).strftime("%H:%M:%S")
        return format_elapsed(line.start)

    def local(self, value: datetime | None) -> datetime | None:
        return value.astimezone(self.tz) if value else None

    @property
    def date_text(self) -> str:
        when = self.local(self.started or self.meeting_date)
        return f"{when.day} {when.strftime('%B %Y')}"

    @property
    def time_text(self) -> str:
        start, end = self.local(self.started), self.local(self.ended)
        if not start:
            return ""
        text = start.strftime("%H:%M")
        if end:
            text += f" – {end.strftime('%H:%M')}"
        return f"{text} ({start.tzname()})"

    @property
    def duration_text(self) -> str:
        return format_elapsed(self.duration)

    @property
    def stage_text(self) -> str:
        return "Final transcript" if self.is_final else "Draft transcript (live, not yet refined)"


class WallClock:
    """Meeting-timeline seconds -> wall-clock time, from the browser time stamped on each chunk."""

    def __init__(self, meeting: Meeting):
        rows = (
            meeting.audio_chunks.exclude(recorded_at=None)
            .order_by("end_timestamp")
            .values_list("end_timestamp", "recorded_at")
        )
        self.points = [(t, at) for t, at in rows]
        self.times = [t for t, _ in self.points]
        self.fallback = meeting.start_time

    def at(self, seconds: float) -> datetime | None:
        if not self.points:
            return self.fallback + timedelta(seconds=seconds) if self.fallback else None
        # The chunk that ends at or after this moment was recorded without a pause inside it.
        i = bisect.bisect_left(self.times, seconds)
        if i >= len(self.points):
            t, at = self.points[-1]
        else:
            t, at = self.points[i]
        return at - timedelta(seconds=t - seconds)


class AudioPosition:
    """Meeting-timeline seconds -> position in the final recording (meeting.wav)."""

    def __init__(self, meeting: Meeting):
        self.takes = [
            (t.start_offset, t.start_offset + t.duration, t.final_offset)
            for t in meeting.takes.order_by("start_offset")
            if t.final_offset is not None and t.duration
        ]

    def at(self, seconds: float) -> float:
        for start, end, offset in self.takes:
            if start - 0.5 <= seconds <= end + 0.5:
                return max(0.0, offset + seconds - start)
        return seconds


def build(meeting: Meeting, *, mode: str | None = None, timestamps: str = "clock", tz: str | None = None):
    """Collect everything an export needs from the database."""
    speakers = {s.pk: s for s in meeting.speakers.all()}
    turns_by_speaker = turn_counts(meeting)
    clock = WallClock(meeting)
    audio = AudioPosition(meeting)
    segments = list(
        TranscriptSegment.objects.filter(meeting=meeting)
        .order_by("start_timestamp", "id")
        .only(
            "id",
            "speaker_id",
            "start_timestamp",
            "end_timestamp",
            "original_language",
            "is_mixed_language",
            "original_text",
            "english_text",
            "is_final",
            "is_manually_edited",
        )
    )
    total_speech = sum(max(0.0, s.end_timestamp - s.start_timestamp) for s in segments) or 1.0
    infos: dict[int | None, SpeakerInfo] = {}
    for speaker in speakers.values():
        infos[speaker.pk] = SpeakerInfo(
            id=speaker.pk,
            code=speaker.speaker_code,
            name=speaker.speaker_name,
            turns=turns_by_speaker.get(speaker.pk, 0),
        )
    unknown = SpeakerInfo(id=None, code=None, name="")

    turns: list[Turn] = []
    for seg in segments:
        info = infos.get(seg.speaker_id, unknown)
        info.seconds += max(0.0, seg.end_timestamp - seg.start_timestamp)
        info.segments += 1
        line = Line(
            id=seg.pk,
            start=seg.start_timestamp,
            end=seg.end_timestamp,
            audio_start=round(audio.at(seg.start_timestamp), 3),
            audio_end=round(audio.at(seg.end_timestamp), 3),
            clock=clock.at(seg.start_timestamp),
            language=seg.original_language,
            mixed=seg.is_mixed_language,
            original_text=seg.original_text,
            english_text=seg.english_text,
            is_final=seg.is_final,
            is_manually_edited=seg.is_manually_edited,
        )
        if turns and turns[-1].speaker is info:
            turns[-1].lines.append(line)
        else:
            turns.append(Turn(info, [line]))
    if unknown.segments:
        unknown.turns = sum(1 for t in turns if t.speaker is unknown)
    used = [i for i in infos.values() if i.segments] + ([unknown] if unknown.segments else [])
    for info in used:
        info.share = info.seconds / total_speech
    used.sort(key=lambda i: (i.code is None, i.code or 0))

    return TranscriptDocument(
        meeting=meeting,
        title=meeting.meeting_title,
        description=meeting.description,
        meeting_date=meeting.meeting_date,
        started=meeting.start_time,
        ended=meeting.end_time,
        duration=meeting.audio_duration or (segments[-1].end_timestamp if segments else 0.0),
        tz=zone(tz),
        mode=mode or meeting.transcription_mode,
        timestamps=timestamps if timestamps in ("clock", "elapsed") else "clock",
        is_final=meeting.refined_at is not None,
        speakers=used,
        turns=turns,
        generated_at=timezone.now(),
    )
