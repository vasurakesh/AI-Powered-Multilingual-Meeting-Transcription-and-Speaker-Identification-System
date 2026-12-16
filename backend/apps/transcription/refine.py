"""
Post-meeting refinement (Phase 6).

After the recording is stopped and the final WAV is built, the whole recording is
processed again, because the live pass had to work with short windows and decide
speakers as it went:

1. Speech recognition runs again over the final recording, take by take, with the
   same per-utterance language detection and translation as the live pass (and
   optionally a larger Whisper model). Timestamps come from the measured position of
   each take in the final WAV, so they line up with the downloadable audio. Speech
   the live pass missed (for example while the AI worker was down) is picked up.
   With REFINE_TRANSCRIBE=false the live text is kept and only speakers are refined.
2. Every speaker turn of the meeting is clustered together (`speakers.recluster`),
   then linked to the speakers found live, so names given during the meeting stay.
3. The final transcript replaces the live one in a single transaction. Segments a
   person edited are kept as they are, and speakers a person assigned by hand win.

The work runs in slices that re-queue themselves, so a long meeting does not block
live transcription of other meetings, and it resumes where it stopped after a restart.
Everything runs locally; no audio or text leaves the server.
"""

import logging
import re
import unicodedata
from datetime import timedelta

import numpy as np
from django.conf import settings
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from apps.meetings.models import AudioStatus, Meeting, ProcessingStatus
from apps.recordings import storage
from apps.recordings.models import RecordingTake
from apps.recordings.services import broadcast, recording_summary
from apps.speakers import embedding, recluster
from apps.speakers import services as speaker_services
from apps.speakers.models import EMBEDDING_DTYPE, Speaker

from . import engine
from .audio import SAMPLE_RATE, decode_window
from .models import RefinedTurn, SegmentSource, TranscriptSegment
from .pipeline import choose_cut, hear, segment_fields

logger = logging.getLogger(__name__)

LOCK_SECONDS = 900


# ---------------------------------------------------------------------------
# Starting, locking, progress


def can_start(meeting: Meeting) -> str | None:
    """Why refinement cannot start now, or None if it can."""
    if not settings.ASR_ENABLED:
        return "Speech recognition is disabled on this server."
    if meeting.audio_status not in (AudioStatus.READY, AudioStatus.INCOMPLETE) or not meeting.audio_file:
        return "The recording is not finalized yet."
    if meeting.processing_status == ProcessingStatus.POST_PROCESSING:
        return "The transcript is already being refined."
    if meeting.processing_status in (ProcessingStatus.PENDING, ProcessingStatus.LIVE):
        return "Live transcription is still finishing."
    return None


def start_refinement(meeting: Meeting, model: str | None = None, *, force_transcribe: bool = False) -> bool:
    """
    Queue refinement of a finished meeting. Returns False if it is already running or cannot run.

    `model` runs speech recognition with that Whisper model instead of the configured final-pass
    model; `force_transcribe` transcribes the whole recording again even with REFINE_TRANSCRIBE=false
    (the "Re-transcribe" action).
    """
    mode = "full" if (settings.REFINE_TRANSCRIBE or force_transcribe) else "speakers"
    model = (model or settings.REFINE_WHISPER_MODEL or settings.WHISPER_MODEL) if mode == "full" else None
    with transaction.atomic():
        started = (
            Meeting.objects.filter(pk=meeting.pk, audio_status__in=[AudioStatus.READY, AudioStatus.INCOMPLETE])
            .exclude(processing_status=ProcessingStatus.POST_PROCESSING)
            .exclude(audio_file="")
            .update(
                processing_status=ProcessingStatus.POST_PROCESSING,
                refine_progress=0.0,
                refine_error="",
                refine_lock_until=None,
                refine_summary={
                    "mode": mode,
                    "model": model,
                    "retranscribe": force_transcribe,
                    "started_at": timezone.now().isoformat(),
                },
                updated_at=timezone.now(),
            )
        )
        if not started:
            return False
        RefinedTurn.objects.filter(meeting=meeting).delete()
        RecordingTake.objects.filter(meeting=meeting).update(refine_until=0, asr_error="")

        def queue():
            from .tasks import refine_meeting_task

            refine_meeting_task.delay(meeting.pk)

        transaction.on_commit(queue)
    meeting.refresh_from_db()
    broadcast(meeting, "recording.status", recording_summary(meeting))
    logger.info("Meeting %s: refinement queued (%s, model %s)", meeting.meeting_id, mode, model or "default")
    return True


def claim(meeting_pk: int) -> bool:
    now = timezone.now()
    return bool(
        Meeting.objects.filter(pk=meeting_pk, processing_status=ProcessingStatus.POST_PROCESSING)
        .filter(Q(refine_lock_until__isnull=True) | Q(refine_lock_until__lt=now))
        .update(refine_lock_until=now + timedelta(seconds=LOCK_SECONDS))
    )


def release(meeting_pk: int) -> None:
    Meeting.objects.filter(pk=meeting_pk).update(refine_lock_until=None)


def _takes(meeting: Meeting) -> list[RecordingTake]:
    """Takes that made it into the final WAV, in order."""
    return [
        t for t in meeting.takes.order_by("index") if t.final_offset is not None and t.duration and t.duration > 0.05
    ]


def _report_progress(meeting: Meeting, takes: list[RecordingTake]) -> None:
    total = sum(t.duration for t in takes) or 1.0
    done = sum(min(t.refine_until, t.duration) for t in takes)
    progress = round(min(1.0, done / total), 4)
    Meeting.objects.filter(pk=meeting.pk).update(
        refine_progress=progress, refine_lock_until=timezone.now() + timedelta(seconds=LOCK_SECONDS)
    )
    broadcast(meeting, "refine.progress", {"progress": progress})


def fail(meeting: Meeting, exc: Exception) -> None:
    """Refinement failed: the live transcript stays as it is."""
    Meeting.objects.filter(pk=meeting.pk).update(
        processing_status=ProcessingStatus.FAILED,
        refine_error=str(exc)[:2000] or exc.__class__.__name__,
        refine_lock_until=None,
        updated_at=timezone.now(),
    )
    meeting.refresh_from_db()
    broadcast(meeting, "recording.status", recording_summary(meeting))


# ---------------------------------------------------------------------------
# Step 1: reprocess the audio, a slice at a time


def refine_slice(meeting: Meeting) -> bool:
    """Reprocess up to REFINE_SLICE_SECONDS of audio. Returns True when every take is done."""
    takes = _takes(meeting)
    budget = settings.REFINE_SLICE_SECONDS
    wav = storage.absolute(meeting.audio_file)
    summary = meeting.refine_summary or {}
    transcribe = summary.get("mode", "full") == "full"
    model = summary.get("model") or settings.REFINE_WHISPER_MODEL
    with engine.use_model(model if transcribe else None):
        for take in takes:
            while take.refine_until < take.duration - 0.05:
                if budget <= 0:
                    return False
                if transcribe:
                    budget -= _retranscribe_window(meeting, take, wav)
                else:
                    budget -= _embed_live_segments(meeting, take, wav, budget)
                _report_progress(meeting, takes)
    return True


def _context(meeting: Meeting) -> tuple[dict[str, str], str | None]:
    """Recent text per language and the last language, so a new slice continues where the last stopped."""
    prompts: dict[str, str] = {}
    last = None
    for row in RefinedTurn.objects.filter(meeting=meeting).order_by("-start_timestamp")[:20]:
        last = last or row.original_language
        prompts.setdefault(row.original_language, row.original_text[-200:])
    return prompts, last


def _retranscribe_window(meeting: Meeting, take: RecordingTake, wav) -> float:
    """Transcribe one window of a take from the final WAV, cut at a pause. Returns the seconds advanced."""
    start = take.refine_until
    remaining = take.duration - start
    length = min(remaining, settings.REFINE_WINDOW_SECONDS)
    window_full = length < remaining - 0.05
    audio = decode_window(wav, take.final_offset + start, length)
    if len(audio) < 0.05 * SAMPLE_RATE:
        advanced = remaining  # nothing left to decode in this take
    else:
        cut = choose_cut(audio, final=not window_full, window_full=window_full)
        advanced = max(cut.seconds, 0.01) if cut else len(audio) / SAMPLE_RATE
        if cut and cut.has_speech:
            piece = audio[: int(cut.seconds * SAMPLE_RATE)]
            prompts, previous = _context(meeting)
            rows = []
            for heard, voices in hear(piece, take.start_offset + start, prompts, previous):
                by_label = {v.label: v for v in voices or []}
                for h in heard:
                    voice = by_label.get(h.voice)
                    rows.append(
                        RefinedTurn(
                            meeting=meeting,
                            take=take,
                            embedding=voice.embedding.astype(EMBEDDING_DTYPE).tobytes() if voice is not None else None,
                            voice_seconds=voice.seconds if voice is not None else 0.0,
                            **segment_fields(h),
                        )
                    )
            RefinedTurn.objects.bulk_create(rows)
    take.refine_until = min(take.duration, start + advanced)
    take.save(update_fields=["refine_until"])
    return advanced


def _embed_live_segments(meeting: Meeting, take: RecordingTake, wav, budget: float) -> float:
    """Speaker-only refinement: embed the voice of each live segment of the take, keeping its text."""
    done = RefinedTurn.objects.filter(take=take).exclude(live_segment=None).values_list("live_segment_id", flat=True)
    segments = list(
        TranscriptSegment.objects.filter(meeting=meeting, take=take, is_manually_edited=False)
        .exclude(pk__in=list(done))
        .order_by("start_timestamp", "id")
    )
    batch, used = [], 0.0
    for seg in segments:
        batch.append(seg)
        used += seg.end_timestamp - seg.start_timestamp
        if used >= budget or len(batch) >= 64:
            break
    if not batch:
        take.refine_until = take.duration
        take.save(update_fields=["refine_until"])
        return 0.0
    clips = [
        decode_window(
            wav, take.final_offset + (s.start_timestamp - take.start_offset), s.end_timestamp - s.start_timestamp
        )
        for s in batch
    ]
    vectors = embedding.embed(clips) if settings.DIARIZATION_ENABLED else [None] * len(batch)
    rows = []
    for seg, vector in zip(batch, vectors, strict=True):
        rows.append(
            RefinedTurn(
                meeting=meeting,
                take=take,
                start_timestamp=seg.start_timestamp,
                end_timestamp=seg.end_timestamp,
                original_language=seg.original_language,
                is_mixed_language=seg.is_mixed_language,
                language_probability=seg.language_probability,
                original_text=seg.original_text,
                english_text=seg.english_text,
                words=seg.words,
                avg_logprob=seg.avg_logprob,
                no_speech_prob=seg.no_speech_prob,
                embedding=np.asarray(vector, dtype=EMBEDDING_DTYPE).tobytes() if vector is not None else None,
                voice_seconds=seg.end_timestamp - seg.start_timestamp,
                live_segment=seg,
            )
        )
    RefinedTurn.objects.bulk_create(rows)
    # Progress only; which segments are done is tracked through RefinedTurn.live_segment.
    take.refine_until = (
        take.duration
        if len(batch) == len(segments)
        else min(take.duration - 0.1, max(take.refine_until, batch[-1].end_timestamp - take.start_offset))
    )
    take.save(update_fields=["refine_until"])
    return used


# ---------------------------------------------------------------------------
# Readability


FILLERS = re.compile(r"(?i)(?<![\w'’-])(?:u+m+|u+h+m*|e+r+m+|h+m+|m{2,})(?![\w'’-])[,.]?\s*")


def tidy(text: str, language: str, *, remove_fillers: bool = False) -> str:
    """Normalise spacing, start with a capital and end with punctuation; optionally drop filler words."""
    text = " ".join(text.split())
    if remove_fillers and language == "en":
        text = FILLERS.sub("", text)
        text = re.sub(r"\s+([,.?!])", r"\1", text).strip(" ,")
    if not text:
        return text
    if text[0].isalpha() and text[0].islower() and text[0].isascii():
        text = text[0].upper() + text[1:]
    if unicodedata.category(text[-1])[0] in "LMN":  # ends in a letter, vowel sign or digit
        text += "।" if language == "hi" and not text[-1].isascii() else "."
    return text


# ---------------------------------------------------------------------------
# Steps 2 and 3: cluster speakers and replace the transcript


def _overlap(a_start, a_end, b_start, b_end) -> float:
    return max(0.0, min(a_end, b_end) - max(a_start, b_start))


def _best_overlap(turn, segments) -> tuple[TranscriptSegment | None, float]:
    best, best_overlap = None, 0.0
    for seg in segments:
        if seg.start_timestamp > turn.end_timestamp:
            break
        o = _overlap(turn.start_timestamp, turn.end_timestamp, seg.start_timestamp, seg.end_timestamp)
        if o > best_overlap:
            best, best_overlap = seg, o
    return best, best_overlap


@transaction.atomic
def finish(meeting: Meeting) -> dict:
    """Cluster all refined turns into speakers and replace the live transcript with the final one."""
    Meeting.objects.select_for_update().filter(pk=meeting.pk).first()
    meeting.refresh_from_db()
    turns = list(RefinedTurn.objects.filter(meeting=meeting).order_by("start_timestamp", "id"))
    existing = list(meeting.segments.order_by("start_timestamp", "id"))
    edited = [s for s in existing if s.is_manually_edited]
    manual_speaker = [s for s in existing if s.speaker_is_manual and not s.is_manually_edited]
    speakers_before = meeting.speakers.count()

    # A person's edit wins over anything the final pass heard at the same time.
    def covered_by_edit(turn):
        length = max(turn.end_timestamp - turn.start_timestamp, 1e-3)
        return any(
            _overlap(turn.start_timestamp, turn.end_timestamp, s.start_timestamp, s.end_timestamp) > 0.5 * length
            for s in edited
        )

    turns = [t for t in turns if not covered_by_edit(t)]
    speaker_of = _cluster_speakers(meeting, turns, existing)

    recovered = [t for t in turns if _best_overlap(t, existing)[1] < 0.2]
    remove_fillers = settings.TRANSCRIPT_REMOVE_FILLERS
    new_segments = []
    for turn in turns:
        speaker, is_manual = speaker_of.get(turn.pk), False
        seg, overlap = _best_overlap(turn, manual_speaker)
        if seg is not None and overlap > 0.5 * max(turn.end_timestamp - turn.start_timestamp, 1e-3):
            speaker, is_manual = seg.speaker, True
        english = turn.english_text or turn.original_text
        new_segments.append(
            TranscriptSegment(
                meeting=meeting,
                take_id=turn.take_id,
                speaker=speaker,
                speaker_is_manual=is_manual,
                start_timestamp=turn.start_timestamp,
                end_timestamp=max(turn.end_timestamp, turn.start_timestamp),
                original_language=turn.original_language,
                is_mixed_language=turn.is_mixed_language,
                language_probability=turn.language_probability,
                original_text=tidy(turn.original_text, turn.original_language, remove_fillers=remove_fillers),
                english_text=tidy(english, "en", remove_fillers=remove_fillers),
                words=turn.words,
                avg_logprob=turn.avg_logprob,
                no_speech_prob=turn.no_speech_prob,
                source=SegmentSource.FINAL,
                is_final=True,
            )
        )
    live_count = sum(1 for s in existing if s.source == SegmentSource.LIVE)
    meeting.segments.filter(is_manually_edited=False).delete()
    TranscriptSegment.objects.bulk_create(new_segments)
    meeting.segments.filter(is_manually_edited=True).update(is_final=True)

    _tidy_speakers(meeting)
    RefinedTurn.objects.filter(meeting=meeting).delete()
    summary = {
        **(meeting.refine_summary or {}),
        "finished_at": timezone.now().isoformat(),
        "live_segments": live_count,
        "final_segments": len(new_segments) + len(edited),
        "kept_edits": len(edited),
        "recovered_segments": len(recovered),
        "recovered_seconds": round(sum(t.end_timestamp - t.start_timestamp for t in recovered), 1),
        "speakers_before": speakers_before,
        "speakers_after": meeting.speakers.count(),
    }
    meeting.refine_summary = summary
    meeting.refined_at = timezone.now()
    meeting.refine_progress = 1.0
    meeting.refine_lock_until = None
    meeting.processing_status = ProcessingStatus.COMPLETED
    meeting.save(
        update_fields=[
            "refine_summary",
            "refined_at",
            "refine_progress",
            "refine_lock_until",
            "processing_status",
            "updated_at",
        ]
    )

    def notify():
        broadcast(meeting, "transcript.refined", {"summary": summary})
        speaker_services.broadcast_speakers(meeting)
        broadcast(meeting, "recording.status", recording_summary(meeting))

    transaction.on_commit(notify)
    logger.info("Meeting %s refined: %s", meeting.meeting_id, summary)
    return summary


def _cluster_speakers(meeting: Meeting, turns: list[RefinedTurn], existing) -> dict[int, Speaker | None]:
    """{turn pk: speaker} from whole-meeting clustering; turns without a voice take the live speaker there."""
    with_voice = [t for t in turns if t.embedding]
    speaker_of: dict[int, Speaker | None] = {}
    if with_voice:
        vectors = np.stack([np.frombuffer(bytes(t.embedding), dtype=EMBEDDING_DTYPE) for t in with_voice])
        seconds = np.array([max(t.end_timestamp - t.start_timestamp, 0.01) for t in with_voice])
        result = recluster.recluster(
            vectors,
            seconds,
            threshold=settings.DIARIZATION_RECLUSTER_THRESHOLD,
            max_speakers=speaker_services.max_speakers(meeting),
            min_turn_seconds=settings.DIARIZATION_MIN_TURN_SECONDS,
        )
        known = list(meeting.speakers.all())
        matches = recluster.match_clusters(
            result.centroids,
            [s.get_profile() for s in known],
            threshold=settings.DIARIZATION_KEEP_SPEAKER_SIMILARITY,
        )
        next_code = max([s.speaker_code for s in known], default=0) + 1
        by_cluster: dict[int, Speaker] = {}
        for cluster in range(len(result.centroids)):
            if cluster in matches:
                speaker = known[matches[cluster]]
            else:
                speaker = Speaker(meeting=meeting, speaker_code=next_code)
                next_code += 1
            speaker.set_profile(result.centroids[cluster].astype(EMBEDDING_DTYPE), float(result.seconds[cluster]))
            speaker.save()
            by_cluster[cluster] = speaker
        for turn, label in zip(with_voice, result.labels, strict=True):
            speaker_of[turn.pk] = by_cluster[int(label)]
    for turn in turns:
        if turn.pk not in speaker_of:
            seg, _ = _best_overlap(turn, existing)
            speaker_of[turn.pk] = seg.speaker if seg is not None else None
    return speaker_of


def _tidy_speakers(meeting: Meeting) -> None:
    """Drop speakers left without speech (unless named) and number the rest in order of first speech."""
    used = set(meeting.segments.exclude(speaker=None).values_list("speaker_id", flat=True))
    meeting.speakers.exclude(pk__in=used).filter(speaker_name="").delete()
    first: dict[int, float] = {}
    for speaker_id, start in meeting.segments.exclude(speaker=None).values_list("speaker_id", "start_timestamp"):
        first.setdefault(speaker_id, start)
    speakers = sorted(meeting.speakers.all(), key=lambda s: (first.get(s.pk, float("inf")), s.speaker_code))
    # Two steps, so the unique (meeting, code) constraint holds at every point.
    offset = max([s.speaker_code for s in speakers], default=0) + 1
    for i, speaker in enumerate(speakers):
        Speaker.objects.filter(pk=speaker.pk).update(speaker_code=offset + i)
    for i, speaker in enumerate(speakers):
        Speaker.objects.filter(pk=speaker.pk).update(speaker_code=i + 1)
    speaker_services.refresh_stats(meeting)
