import logging

from django.conf import settings
from django.db import transaction
from django.db.models import Count, Max, Sum
from django.utils import timezone

from apps.meetings.models import Meeting
from apps.recordings.services import broadcast

from .diarize import KnownSpeaker, LocalVoice, find_duplicates, match_speakers, update_profile
from .embedding import normalize
from .models import Speaker

logger = logging.getLogger(__name__)


def max_speakers(meeting: Meeting) -> int:
    return meeting.max_speakers or settings.DIARIZATION_MAX_SPEAKERS


@transaction.atomic
def assign_speakers(meeting: Meeting, voices: list[LocalVoice]) -> tuple[dict[int, Speaker], bool]:
    """
    Map local voices to the meeting's speakers, creating new ones as needed and updating
    voice profiles. Returns ({label: Speaker}, whether a speaker was created).
    Locks the meeting row so parallel workers cannot create the same speaker twice.
    """
    if not voices:
        return {}, False
    Meeting.objects.select_for_update().filter(pk=meeting.pk).first()
    speakers = {s.pk: s for s in Speaker.objects.filter(meeting=meeting)}
    known = [KnownSpeaker(s.pk, s.get_profile()) for s in speakers.values() if s.get_profile() is not None]
    matches = match_speakers(
        voices,
        known,
        threshold=settings.DIARIZATION_MATCH_THRESHOLD,
        max_speakers=max_speakers(meeting),
        min_new_seconds=settings.DIARIZATION_MIN_TURN_SECONDS,
    )
    by_label = {v.label: v for v in voices}
    created: dict[object, Speaker] = {}
    next_code = (Speaker.objects.filter(meeting=meeting).aggregate(m=Max("speaker_code"))["m"] or 0) + 1
    for label, match in sorted(matches.items(), key=lambda item: item[0]):
        if match.is_new and match.key not in created:
            voice = by_label[label]
            speaker = Speaker(meeting=meeting, speaker_code=next_code)
            speaker.set_profile(voice.embedding, voice.seconds)
            speaker.save()
            created[match.key] = speaker
            speakers[speaker.pk] = speaker
            next_code += 1
            logger.info("Meeting %s: new speaker %s", meeting.pk, speaker.default_label)
    result: dict[int, Speaker] = {}
    touched: set[int] = set()
    for label, match in matches.items():
        speaker = created[match.key] if isinstance(match.key, tuple) else speakers[match.key]
        result[label] = speaker
        if match.is_new:
            continue
        voice = by_label[label]
        profile = speaker.get_profile()
        speaker.set_profile(
            update_profile(profile, speaker.voice_profile_seconds, voice.embedding, voice.seconds),
            speaker.voice_profile_seconds + voice.seconds,
        )
        touched.add(speaker.pk)
    for pk in touched:
        speakers[pk].save(update_fields=["voice_profile", "voice_profile_seconds", "updated_at"])
    return result, bool(created)


def merge_duplicates(meeting: Meeting) -> list[tuple[int, int]]:
    """
    Merge speakers whose voice profiles show they are one person. Speakers that a person
    has named are left alone (those are corrected by hand). Returns [(source_pk, target_pk)].
    """
    speakers = [s for s in Speaker.objects.filter(meeting=meeting) if s.get_profile() is not None]
    by_pk = {s.pk: s for s in speakers}
    known = [KnownSpeaker(s.pk, s.get_profile()) for s in speakers]
    merged = []
    for keep, drop in find_duplicates(known, settings.DIARIZATION_DUPLICATE_THRESHOLD):
        target, source = by_pk[keep], by_pk[drop]
        if target.speaker_name and source.speaker_name:
            continue
        logger.info("Meeting %s: %s and %s are one voice; merging", meeting.pk, source, target)
        merge_speakers(meeting, source, target)
        merged.append((drop, keep))
    return merged


def refresh_stats(meeting: Meeting) -> None:
    """Recount each speaker's segments and speaking time from the transcript."""
    from apps.transcription.models import TranscriptSegment

    totals = {
        row["speaker"]: row
        for row in TranscriptSegment.objects.filter(meeting=meeting, speaker__isnull=False)
        .values("speaker")
        .annotate(n=Count("id"), start=Sum("start_timestamp"), end=Sum("end_timestamp"))
    }
    for speaker in Speaker.objects.filter(meeting=meeting):
        row = totals.get(speaker.pk)
        speaker.segment_count = row["n"] if row else 0
        speaker.total_speaking_duration = round((row["end"] - row["start"]) if row else 0.0, 2)
        speaker.save(update_fields=["segment_count", "total_speaking_duration", "updated_at"])


def turn_counts(meeting: Meeting) -> dict[int, int]:
    """Speaking turns per speaker: consecutive segments by the same speaker count once."""
    counts: dict[int, int] = {}
    previous = object()
    for speaker_id in meeting.segments.order_by("start_timestamp", "id").values_list("speaker_id", flat=True):
        if speaker_id is not None and speaker_id != previous:
            counts[speaker_id] = counts.get(speaker_id, 0) + 1
        previous = speaker_id
    return counts


def speaker_list(meeting: Meeting) -> list[dict]:
    from .serializers import SpeakerSerializer

    turns = turn_counts(meeting)
    return SpeakerSerializer(meeting.speakers.all(), many=True, context={"turns": turns}).data


def broadcast_speakers(meeting: Meeting, **extra) -> None:
    broadcast(meeting, "speakers.updated", {"speakers": speaker_list(meeting), **extra})


@transaction.atomic
def merge_speakers(meeting: Meeting, source: Speaker, target: Speaker) -> Speaker:
    """The same person was detected twice: move `source`'s segments to `target` and combine voice profiles."""
    if source.pk == target.pk:
        raise ValueError("Choose two different speakers.")
    Meeting.objects.select_for_update().filter(pk=meeting.pk).first()
    source_profile, target_profile = source.get_profile(), target.get_profile()
    if source_profile is not None and target_profile is not None:
        seconds = source.voice_profile_seconds + target.voice_profile_seconds
        combined = normalize(
            target_profile * max(target.voice_profile_seconds, 1e-3) + source_profile * source.voice_profile_seconds
        )[0]
        target.set_profile(combined, seconds)
    elif source_profile is not None:
        target.set_profile(source_profile, source.voice_profile_seconds)
    if not target.speaker_name and source.speaker_name:
        target.speaker_name = source.speaker_name
    target.save()
    meeting.segments.filter(speaker=source).update(speaker=target, updated_at=timezone.now())
    source.delete()
    refresh_stats(meeting)
    target.refresh_from_db()
    return target


@transaction.atomic
def reassign_segment(segment, speaker: Speaker | None, *, create_new: bool = False):
    """
    Correct one segment's speaker. With `create_new`, the segment starts a new speaker
    (to split two people who were merged by mistake).
    """
    meeting = segment.meeting
    Meeting.objects.select_for_update().filter(pk=meeting.pk).first()
    if create_new:
        code = (Speaker.objects.filter(meeting=meeting).aggregate(m=Max("speaker_code"))["m"] or 0) + 1
        speaker = Speaker.objects.create(meeting=meeting, speaker_code=code)
    segment.speaker = speaker
    segment.speaker_is_manual = True
    segment.save(update_fields=["speaker", "speaker_is_manual", "updated_at"])
    refresh_stats(meeting)
    return segment
