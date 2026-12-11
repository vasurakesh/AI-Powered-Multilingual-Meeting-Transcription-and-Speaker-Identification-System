"""
Live transcription of a take, window by window.

Each pass decodes the audio after `take.asr_until`, finds a pause with voice
activity detection, and transcribes up to that pause, so words are not cut in
half. The window then advances to the pause. Because the cursor only moves
forward under a per-take lock, a segment is never produced twice.

Pipeline per window: audio -> VAD -> language detection (English/Hindi/...)
-> transcription -> English translation (non-English only) -> segments.
"""

import logging
from dataclasses import dataclass

import numpy as np
from django.conf import settings
from django.db.models import Max

from apps.meetings.models import AudioStatus, Meeting
from apps.recordings import storage
from apps.recordings.models import ChunkStatus, RecordingTake
from apps.recordings.services import broadcast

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
        for seg in segments:
            broadcast(meeting, "transcript.segment", serialize_segment(seg))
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


def _recognize(meeting, take, audio: np.ndarray, start: float, prompts: dict[str, str]) -> list[TranscriptSegment]:
    timeline = take.start_offset + start
    saved = []
    previous_language = (
        TranscriptSegment.objects.filter(take=take)
        .order_by("-start_timestamp")
        .values_list("original_language", flat=True)
        .first()
    )
    for utt in split_utterances(audio):
        clip = audio[int(utt.start * SAMPLE_RATE) : int(utt.end * SAMPLE_RATE) + 1]
        if len(clip) < 0.3 * SAMPLE_RATE:
            continue
        guess = engine.detect_language(clip)
        # Very short clips give unreliable detection: keep the previous language unless sure.
        if previous_language and utt.end - utt.start < 2.0 and guess.probability < 0.8:
            guess = engine.LanguageGuess(previous_language, guess.probability, guess.mixed, guess.probabilities)
        results = [
            r
            for r in engine.transcribe(
                clip, guess.code, initial_prompt=prompts.get(guess.code) or DEFAULT_PROMPTS.get(guess.code)
            )
            if not (r.no_speech_prob > 0.6 and r.avg_logprob < -1.0)  # likely a hallucination on noise
        ]
        if not results:
            continue
        text = " ".join(r.text for r in results).strip()
        english = text if guess.code == "en" else engine.translate_to_english(clip, guess.code)
        offset = timeline + utt.start
        words = [[round(offset + w[0], 2), round(offset + w[1], 2), w[2], w[3]] for r in results for w in r.words]
        seg_start = offset + results[0].start
        seg_end = offset + max(results[-1].end, results[0].start)
        saved.append(
            TranscriptSegment.objects.create(
                meeting=meeting,
                take=take,
                start_timestamp=round(seg_start, 3),
                end_timestamp=round(seg_end, 3),
                original_language=guess.code,
                is_mixed_language=guess.mixed,
                language_probability=round(guess.probability, 4),
                original_text=text,
                english_text=english,
                words=words,
                avg_logprob=sum(r.avg_logprob for r in results) / len(results),
                no_speech_prob=max(r.no_speech_prob for r in results),
                source=SegmentSource.LIVE,
            )
        )
        previous_language = guess.code
        prompts[guess.code] = text[-200:]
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
        "source": seg.source,
        "is_final": seg.is_final,
        "is_manually_edited": seg.is_manually_edited,
    }
