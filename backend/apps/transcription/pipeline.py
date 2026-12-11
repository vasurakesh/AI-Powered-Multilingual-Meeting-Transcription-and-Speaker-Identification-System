"""
Live transcription of a take, window by window.

Each pass decodes the audio after `take.asr_until`, finds a pause with voice
activity detection, and transcribes up to that pause, so words are not cut in
half. The window then advances to the pause. Because the cursor only moves
forward under a per-take lock, a segment is never produced twice.

Pipeline per window: audio -> VAD -> utterances -> speaker turns (diarization)
-> language detection (English/Hindi/...) -> transcription -> English translation
(non-English only) -> speaker matching -> segments.
"""

import logging
from collections.abc import Iterator
from dataclasses import dataclass

import numpy as np
from django.conf import settings
from django.db.models import Max

from apps.meetings.models import AudioStatus, Meeting
from apps.recordings import storage
from apps.recordings.models import ChunkStatus, RecordingTake
from apps.recordings.services import broadcast, transcription_progress
from apps.speakers import diarize, embedding
from apps.speakers import services as speaker_services

from . import engine
from .audio import SAMPLE_RATE, decode_window
from .models import SegmentSource, TranscriptSegment

logger = logging.getLogger(__name__)


@dataclass
class Cut:
    seconds: float  # how much of the window to process now
    has_speech: bool


def available_seconds(take: RecordingTake) -> float:
    """Seconds of this take already joined into its stream file."""
    if take.duration is not None:
        return take.duration
    end = (
        take.chunks.filter(processing_status__in=[ChunkStatus.ASSEMBLED, ChunkStatus.PROCESSED])
        .aggregate(end=Max("end_timestamp"))
        .get("end")
    )
    return max(0.0, (end or 0.0) - take.start_offset)


def take_is_final(take: RecordingTake) -> bool:
    """No more audio will arrive for this take."""
    status = Meeting.objects.filter(pk=take.meeting_id).values_list("audio_status", flat=True).first()
    return status in (AudioStatus.READY, AudioStatus.INCOMPLETE, AudioStatus.FAILED)


def choose_cut(audio: np.ndarray, *, final: bool, window_full: bool) -> Cut | None:
    """
    Decide how much of `audio` to transcribe now. Returns None to wait for more audio.
    Cuts in the middle of the last pause; forced at the window end if nobody paused.
    """
    from faster_whisper.vad import VadOptions, get_speech_timestamps

    total = len(audio) / SAMPLE_RATE
    if total <= 0:
        return None
    speech = get_speech_timestamps(
        audio,
        VadOptions(min_silence_duration_ms=settings.ASR_MIN_PAUSE_MS, speech_pad_ms=100),
    )
    if not speech:
        # Silence: skip it, but keep the tail in case speech is just starting.
        keep = 0.0 if final else min(1.0, total)
        return Cut(total - keep, False) if total - keep > 0.5 or final else None
    if final:
        return Cut(total, True)
    pause = settings.ASR_MIN_PAUSE_MS / 1000
    min_window = settings.ASR_MIN_WINDOW_SECONDS
    gaps = []
    for a, b in zip(speech, speech[1:], strict=False):
        gaps.append((a["end"] / SAMPLE_RATE, b["start"] / SAMPLE_RATE))
    last_end = speech[-1]["end"] / SAMPLE_RATE
    if total - last_end >= pause:
        gaps.append((last_end, total))
    candidates = [(g0 + g1) / 2 for g0, g1 in gaps if (g0 + g1) / 2 >= min_window]
    if candidates:
        return Cut(candidates[-1], True)
    if window_full:
        return Cut(total, True)  # a very long utterance: cut at the window edge
    return None


def transcribe_take(take: RecordingTake) -> int:
    """Transcribe as much of the take as is ready. Returns the number of segments created."""
    meeting: Meeting = take.meeting
    stream = storage.absolute(take.stream_file)
    created = 0
    prompts: dict[str, str] = {}  # recent text per language, used as context
    while True:
        take.refresh_from_db(fields=["asr_until", "duration"])
        final = take_is_final(take)
        available = available_seconds(take)
        start = take.asr_until
        remaining = available - start
        if remaining <= 0.05 or (not final and remaining < settings.ASR_MIN_WINDOW_SECONDS):
            break
        length = min(remaining, settings.ASR_MAX_WINDOW_SECONDS)
        window_full = length >= settings.ASR_MAX_WINDOW_SECONDS
        audio = decode_window(stream, start, length)
        if len(audio) == 0:
            break
        is_last_window = final and not window_full
        cut = choose_cut(audio, final=is_last_window, window_full=window_full)
        if cut is None:
            break
        piece = audio[: int(cut.seconds * SAMPLE_RATE)]
        segments = _recognize(meeting, take, piece, start, prompts) if cut.has_speech else []
        created += len(segments)
        take.asr_until = start + max(cut.seconds, 0.01)
        take.asr_error = ""
        take.save(update_fields=["asr_until", "asr_error"])
        broadcast(meeting, "transcript.progress", transcription_progress(meeting))
        for seg in segments:
            broadcast(meeting, "transcript.segment", serialize_segment(seg))
        if any(seg.speaker_id for seg in segments):
            for source, target in speaker_services.merge_duplicates(meeting):
                speaker_services.broadcast_speakers(meeting, merged={"source": source, "target": target})
            speaker_services.refresh_stats(meeting)
            speaker_services.broadcast_speakers(meeting)
    return created


@dataclass
class Utterance:
    start: float  # seconds within the window
    end: float


def split_utterances(audio: np.ndarray) -> list[Utterance]:
    """
    Group speech into utterances separated by clear pauses. Language is detected
    per utterance, so a switch between English and Hindi speakers is caught even
    inside one window.
    """
    from faster_whisper.vad import VadOptions, get_speech_timestamps

    regions = get_speech_timestamps(audio, VadOptions(min_silence_duration_ms=300, speech_pad_ms=150))
    split_gap = settings.ASR_UTTERANCE_PAUSE_MS / 1000
    max_len = settings.ASR_MAX_UTTERANCE_SECONDS
    groups: list[Utterance] = []
    for r in regions:
        s, e = r["start"] / SAMPLE_RATE, r["end"] / SAMPLE_RATE
        if groups and s - groups[-1].end < split_gap and e - groups[-1].start <= max_len:
            groups[-1].end = e
        else:
            groups.append(Utterance(s, e))
    return groups


# Prompts in the target script keep Whisper writing that language (an English prompt
# before Hindi speech can make it answer in English).
DEFAULT_PROMPTS = {"hi": "नमस्ते, आज की बैठक शुरू करते हैं।"}


@dataclass
class Heard:
    """Recognised speech for one speaker turn, before it is saved."""

    start: float  # meeting timeline
    end: float
    language: engine.LanguageGuess
    text: str
    english: str
    words: list
    avg_logprob: float
    no_speech_prob: float
    voice: int | None  # local voice label from diarization


def _speaker_turns(clip: np.ndarray):
    """Speaker turns inside an utterance. Diarization problems must not stop transcription."""
    duration = len(clip) / SAMPLE_RATE
    if not settings.DIARIZATION_ENABLED:
        return [diarize.Turn(0.0, duration, 0)], None
    try:
        return diarize.find_turns(
            clip,
            embedding.embed,
            change_threshold=settings.DIARIZATION_CHANGE_THRESHOLD,
            min_turn_seconds=settings.DIARIZATION_MIN_TURN_SECONDS,
        )
    except Exception:
        logger.exception("Speaker diarization failed; continuing without speaker labels")
        return [diarize.Turn(0.0, duration, 0)], None


def _recognize_clip(clip, prompts, previous_language) -> tuple[engine.LanguageGuess, list] | None:
    guess = engine.detect_language(clip)
    # Very short clips give unreliable detection: keep the previous language unless sure.
    if previous_language and len(clip) / SAMPLE_RATE < 2.0 and guess.probability < 0.8:
        guess = engine.LanguageGuess(previous_language, guess.probability, guess.mixed, guess.probabilities)
    results = [
        r
        for r in engine.transcribe(
            clip, guess.code, initial_prompt=prompts.get(guess.code) or DEFAULT_PROMPTS.get(guess.code)
        )
        if not (r.no_speech_prob > 0.6 and r.avg_logprob < -1.0)  # likely a hallucination on noise
    ]
    return (guess, results) if results else None


# Whisper's segment times are quantised and tend to start late and end early (by 0.2-0.4 s on
# the Phase 8 test meetings); the voice-activity boundaries of the clip are more precise. Whisper's
# own times win only when they disagree by more than this, i.e. the clip has a stretch of
# non-speech that Whisper skipped.
BOUNDARY_TRUST_SECONDS = 1.0


def speech_bounds(results, piece_seconds: float) -> tuple[float, float]:
    """Start and end of the recognised speech within a clip, in seconds."""
    first = results[0].start
    last = max(results[-1].end, first)
    start = first if first > BOUNDARY_TRUST_SECONDS else 0.0
    end = last if piece_seconds - last > BOUNDARY_TRUST_SECONDS else piece_seconds
    return start, max(end, start)


def hear(
    audio: np.ndarray, timeline: float, prompts: dict[str, str], previous_language: str | None
) -> Iterator[tuple[list[Heard], list[diarize.LocalVoice] | None]]:
    """
    Recognise speech in `audio`, which starts at `timeline` seconds on the meeting timeline.
    Yields, per utterance, the speaker turns heard (language detection, transcription,
    translation) and the local voices that said something (None without diarization).
    Voice labels are only unique within one utterance.
    """
    for utt in split_utterances(audio):
        clip = audio[int(utt.start * SAMPLE_RATE) : int(utt.end * SAMPLE_RATE) + 1]
        if len(clip) < 0.3 * SAMPLE_RATE:
            continue
        turns, voices = _speaker_turns(clip)
        heard: list[Heard] = []
        for turn in turns:
            piece = clip[int(turn.start * SAMPLE_RATE) : int(turn.end * SAMPLE_RATE) + 1]
            if len(piece) < 0.3 * SAMPLE_RATE:
                continue
            recognized = _recognize_clip(piece, prompts, previous_language)
            if recognized is None:
                continue
            guess, results = recognized
            text = " ".join(r.text for r in results).strip()
            english = text if guess.code == "en" else engine.translate_to_english(piece, guess.code)
            offset = timeline + utt.start + turn.start
            start_in, end_in = speech_bounds(results, len(piece) / SAMPLE_RATE)
            heard.append(
                Heard(
                    start=offset + start_in,
                    end=offset + end_in,
                    language=guess,
                    text=text,
                    english=english,
                    words=[
                        [round(offset + w[0], 2), round(offset + w[1], 2), w[2], w[3]] for r in results for w in r.words
                    ],
                    avg_logprob=sum(r.avg_logprob for r in results) / len(results),
                    no_speech_prob=max(r.no_speech_prob for r in results),
                    voice=turn.label if voices is not None else None,
                )
            )
            previous_language = guess.code
            prompts[guess.code] = text[-200:]
        if not heard:
            continue
        # Only voices that said something count, so noise does not create people.
        spoken = {h.voice for h in heard}
        yield heard, ([v for v in voices if v.label in spoken] if voices is not None else None)


def segment_fields(h: Heard) -> dict:
    """TranscriptSegment fields for recognised speech."""
    return {
        "start_timestamp": round(h.start, 3),
        "end_timestamp": round(max(h.end, h.start), 3),
        "original_language": h.language.code,
        "is_mixed_language": h.language.mixed,
        "language_probability": round(h.language.probability, 4),
        "original_text": h.text,
        "english_text": h.english,
        "words": h.words,
        "avg_logprob": h.avg_logprob,
        "no_speech_prob": h.no_speech_prob,
    }


def _recognize(meeting, take, audio: np.ndarray, start: float, prompts: dict[str, str]) -> list[TranscriptSegment]:
    """Recognise a live window, link its voices to the meeting's speakers, and save the segments."""
    previous_language = (
        TranscriptSegment.objects.filter(take=take)
        .order_by("-start_timestamp")
        .values_list("original_language", flat=True)
        .first()
    )
    saved = []
    for heard, voices in hear(audio, take.start_offset + start, prompts, previous_language):
        speakers = {}
        if voices:
            try:
                speakers, _ = speaker_services.assign_speakers(meeting, voices)
            except Exception:
                logger.exception("Speaker assignment failed; segments saved without speaker")
        for h in heard:
            saved.append(
                TranscriptSegment.objects.create(
                    meeting=meeting,
                    take=take,
                    speaker=speakers.get(h.voice),
                    source=SegmentSource.LIVE,
                    **segment_fields(h),
                )
            )
    return saved


def serialize_segment(seg: TranscriptSegment) -> dict:
    return {
        "id": seg.pk,
        "start": seg.start_timestamp,
        "end": seg.end_timestamp,
        "language": seg.original_language,
        "mixed": seg.is_mixed_language,
        "original_text": seg.original_text,
        "english_text": seg.english_text,
        "speaker_id": seg.speaker_id,
        "speaker_is_manual": seg.speaker_is_manual,
        "source": seg.source,
        "is_final": seg.is_final,
        "is_manually_edited": seg.is_manually_edited,
        "auto_original_text": seg.auto_original_text,
        "auto_english_text": seg.auto_english_text,
        "edited_by_name": seg.edited_by.username if seg.edited_by_id and seg.edited_by else None,
        "edited_at": seg.edited_at.isoformat() if seg.edited_at else None,
    }
