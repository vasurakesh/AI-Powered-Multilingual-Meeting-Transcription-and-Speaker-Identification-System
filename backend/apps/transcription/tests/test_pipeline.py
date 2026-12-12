"""
Pipeline tests with a fake speech engine and fake voice-activity detection, so
they run without downloading models. Real-speech runs are described in the PR.
"""

import shutil
import subprocess

import numpy as np
import pytest

from apps.meetings.models import AudioStatus, Meeting, ProcessingStatus, RecordingStatus
from apps.recordings import storage
from apps.recordings.models import AudioChunk, ChunkStatus, RecordingTake
from apps.recordings.services import recording_summary
from apps.transcription import engine, pipeline
from apps.transcription.audio import SAMPLE_RATE, decode_window
from apps.transcription.models import TranscriptSegment
from apps.transcription.tasks import transcribe_take_task

pytestmark = [
    pytest.mark.django_db(transaction=True),
    pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg not installed"),
]

# Fake "speech": utterances every 10 s lasting 6 s; even ones Hindi, odd ones English.
UTTERANCE_EVERY = 10.0
UTTERANCE_LEN = 6.0


def fake_vad(audio, vad_options=None, sampling_rate=SAMPLE_RATE, **kw):
    """Speech regions derived from the encoded tone: non-silent samples count as speech."""
    loud = np.abs(audio) > 0.01
    regions, start = [], None
    for i in range(0, len(loud), 160):
        on = loud[i : i + 160].any()
        if on and start is None:
            start = i
        elif not on and start is not None:
            regions.append({"start": start, "end": i})
            start = None
    if start is not None:
        regions.append({"start": start, "end": len(loud)})
    return regions


class FakeEngine:
    def __init__(self):
        self.translations = 0

    def detect(self, audio, allowed=None):
        # Louder tone = "Hindi" (see make_audio).
        lang = "hi" if np.abs(audio).max() > 0.05 else "en"  # sine amplitude is 1/8 x volume
        return engine.LanguageGuess(lang, 0.95, False, {lang: 0.95})

    def transcribe(self, audio, language, initial_prompt=None):
        dur = len(audio) / SAMPLE_RATE
        text = "नमस्ते सभी" if language == "hi" else "Good morning everyone"
        return [engine.Recognized(0.1, dur - 0.1, text, [[0.1, 0.5, text.split()[0], 0.9]], -0.2, 0.01)]

    def translate(self, audio, language):
        self.translations += 1
        return "Hello everyone"


@pytest.fixture
def fake(monkeypatch, settings, tmp_path):
    settings.RECORDINGS_ROOT = tmp_path / "rec"
    settings.ASR_ENABLED = True
    settings.ASR_MIN_WINDOW_SECONDS = 6
    settings.ASR_MAX_WINDOW_SECONDS = 28
    import faster_whisper.vad as vad

    monkeypatch.setattr(vad, "get_speech_timestamps", fake_vad)
    f = FakeEngine()
    monkeypatch.setattr(engine, "detect_language", f.detect)
    monkeypatch.setattr(engine, "transcribe", f.transcribe)
    monkeypatch.setattr(engine, "translate_to_english", f.translate)
    return f


def make_audio(path, seconds: int):
    """Tone bursts standing in for speech: 6 s on, 4 s off; alternate loud (hi) and quiet (en)."""
    parts = []
    for i in range(0, seconds, int(UTTERANCE_EVERY)):
        vol = 0.6 if (i // 10) % 2 == 0 else 0.15
        parts.append(f"sine=frequency=300:duration={UTTERANCE_LEN},volume={vol}")
    filters = ";".join(f"{p}[s{i}];anullsrc=r=48000:cl=mono,atrim=duration=4[z{i}]" for i, p in enumerate(parts))
    concat = "".join(f"[s{i}][z{i}]" for i in range(len(parts)))
    graph = f"{filters};{concat}concat=n={2 * len(parts)}:v=0:a=1"
    subprocess.run(
        ["ffmpeg", "-v", "error", "-y", "-filter_complex", graph, "-ac", "1", "-c:a", "libopus", "-f", "webm"]
        + [str(path)],
        check=True,
    )


@pytest.fixture
def take(make_user, fake):
    owner = make_user("owner")
    meeting = Meeting.objects.create(
        meeting_title="ASR",
        meeting_date="2026-12-10T10:00:00Z",
        created_by=owner,
        recording_consent=True,
        recording_status=RecordingStatus.RECORDING,
        audio_status=AudioStatus.RECEIVING,
    )
    t = RecordingTake.objects.create(
        meeting=meeting, index=1, mime_type="audio/webm", stream_file=storage.take_stream_path(meeting, 1, "audio/webm")
    )
    path = storage.absolute(t.stream_file)
    path.parent.mkdir(parents=True, exist_ok=True)
    make_audio(path, 40)
    return t


def arrive(take, until: float):
    """Mark audio up to `until` seconds as received (as if chunks had been joined)."""
    seq = take.chunks.count()
    AudioChunk.objects.create(
        meeting=take.meeting,
        take=take,
        chunk_sequence=seq,
        audio_file="x",
        start_timestamp=0,
        end_timestamp=until,
        size_bytes=1,
        sha256="x",
        processing_status=ChunkStatus.ASSEMBLED,
    )


def finish(take):
    Meeting.objects.filter(pk=take.meeting_id).update(
        recording_status=RecordingStatus.STOPPED, audio_status=AudioStatus.READY
    )
    take.duration = 40.0
    take.save()


def test_decode_window_returns_requested_slice(take):
    audio = decode_window(storage.absolute(take.stream_file), 10, 5)
    assert len(audio) == pytest.approx(5 * SAMPLE_RATE, abs=SAMPLE_RATE * 0.05)


def test_waits_for_enough_audio(take):
    arrive(take, 3)
    assert pipeline.transcribe_take(take) == 0
    take.refresh_from_db()
    assert take.asr_until == 0


def test_live_passes_cut_at_pauses_and_never_duplicate(take, fake):
    for until in (5, 10, 15, 20, 25, 30, 35, 40):
        arrive(take, until)
        pipeline.transcribe_take(take)
        pipeline.transcribe_take(take)  # a repeated run must not produce duplicates
    finish(take)
    pipeline.transcribe_take(take)

    segs = list(TranscriptSegment.objects.filter(meeting=take.meeting).order_by("start_timestamp"))
    assert len(segs) == 4  # four utterances in 40 s
    starts = [s.start_timestamp for s in segs]
    assert starts == sorted(starts)
    for i, s in enumerate(segs):
        assert s.start_timestamp == pytest.approx(i * 10 + 0.1, abs=0.3)
        assert s.end_timestamp <= (i * 10) + 6.2
    assert [s.original_language for s in segs] == ["hi", "en", "hi", "en"]
    hindi = segs[0]
    assert hindi.original_text == "नमस्ते सभी" and hindi.english_text == "Hello everyone"
    english = segs[1]
    assert english.english_text == english.original_text == "Good morning everyone"
    assert fake.translations == 2  # only Hindi utterances are translated
    take.refresh_from_db()
    assert take.asr_until == pytest.approx(40, abs=0.1)


def test_segments_use_meeting_timeline_for_later_takes(take):
    take.start_offset = 100.0  # e.g. second take after a reload
    take.save()
    finish(take)
    pipeline.transcribe_take(take)
    first = TranscriptSegment.objects.filter(take=take).order_by("start_timestamp").first()
    assert first.start_timestamp == pytest.approx(100.1, abs=0.3)
    assert first.words[0][0] == pytest.approx(100.1, abs=0.3)


def test_task_completes_meeting_and_respects_lock(take):
    finish(take)
    RecordingTake.objects.filter(pk=take.pk).update(asr_lock_until="2999-01-01T00:00:00Z")
    assert transcribe_take_task(take.pk) == "busy"
    RecordingTake.objects.filter(pk=take.pk).update(asr_lock_until=None)
    assert transcribe_take_task(take.pk) == "4 segment(s)"
    take.refresh_from_db()
    assert take.asr_lock_until is None
    assert Meeting.objects.get(pk=take.meeting_id).processing_status == ProcessingStatus.COMPLETED


def test_engine_failure_does_not_touch_recording(take, monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("model crashed")

    monkeypatch.setattr(engine, "transcribe", boom)
    arrive(take, 20)
    assert transcribe_take_task(take.pk) == "failed"
    take.refresh_from_db()
    meeting = Meeting.objects.get(pk=take.meeting_id)
    assert "model crashed" in take.asr_error
    assert "model crashed" in recording_summary(meeting)["transcription_error"]
    assert meeting.recording_status == RecordingStatus.RECORDING
    assert meeting.audio_status == AudioStatus.RECEIVING
    assert take.asr_lock_until is None


def test_transcript_api(take, auth_api, make_user):
    finish(take)
    pipeline.transcribe_take(take)
    owner_client = auth_api(take.meeting.created_by)
    mid = take.meeting.meeting_id
    res = owner_client.get(f"/api/meetings/{mid}/transcript/")
    assert res.status_code == 200
    assert [s["original_language"] for s in res.data] == ["hi", "en", "hi", "en"]
    later = owner_client.get(f"/api/meetings/{mid}/transcript/?after=15")
    assert len(later.data) == 2
    assert auth_api(make_user("stranger")).get(f"/api/meetings/{mid}/transcript/").status_code == 404


def test_choose_cut_waits_mid_utterance(fake):
    # 8 s of audio where speech runs to the very end and there is no pause after 6 s.
    audio = np.zeros(8 * SAMPLE_RATE, dtype=np.float32)
    audio[int(0.5 * SAMPLE_RATE) :] = 0.5
    assert pipeline.choose_cut(audio, final=False, window_full=False) is None
    forced = pipeline.choose_cut(audio, final=False, window_full=True)
    assert forced.seconds == pytest.approx(8)


def test_task_does_not_requeue_while_waiting_for_a_pause(take, monkeypatch):
    from apps.transcription import tasks

    queued = []
    monkeypatch.setattr(tasks.transcribe_take_task, "delay", lambda *a: queued.append(a))
    monkeypatch.setattr(pipeline, "choose_cut", lambda *a, **k: None)  # speaker still talking
    arrive(take, 20)
    assert tasks.transcribe_take_task(take.pk) == "0 segment(s)"
    assert queued == []


def loudness_embed(clips):
    """Fake voices: the loud tone is one person, the quiet tone another."""
    vectors = [[1.0, 0.05] if np.abs(c).max() > 0.05 else [0.05, 1.0] for c in clips]
    v = np.array(vectors, dtype=np.float32)
    return v / np.linalg.norm(v, axis=1, keepdims=True)


def test_segments_get_consistent_speakers(take, settings, monkeypatch):
    from apps.speakers import embedding
    from apps.speakers.models import Speaker

    settings.DIARIZATION_ENABLED = True
    monkeypatch.setattr(embedding, "embed", loudness_embed)
    for until in (10, 20, 30):
        arrive(take, until)
        pipeline.transcribe_take(take)
    finish(take)
    pipeline.transcribe_take(take)
    segs = TranscriptSegment.objects.filter(meeting=take.meeting).order_by("start_timestamp")
    assert [s.speaker.speaker_code for s in segs] == [1, 2, 1, 2]
    speakers = Speaker.objects.filter(meeting=take.meeting).order_by("speaker_code")
    assert [s.segment_count for s in speakers] == [2, 2]
    assert speakers[0].total_speaking_duration == pytest.approx(11.6, abs=0.5)


def test_diarization_failure_keeps_transcribing(take, settings, monkeypatch):
    from apps.speakers import embedding

    def boom(clips):
        raise RuntimeError("embedding model missing")

    settings.DIARIZATION_ENABLED = True
    monkeypatch.setattr(embedding, "embed", boom)
    finish(take)
    pipeline.transcribe_take(take)
    segs = list(TranscriptSegment.objects.filter(meeting=take.meeting))
    assert len(segs) == 4 and all(s.speaker is None for s in segs)


def test_progress_reports_how_far_behind_the_transcript_is(take):
    from apps.recordings.services import recording_summary, transcription_progress

    arrive(take, 20)
    assert transcription_progress(take.meeting) == {
        "received_seconds": 20.0,
        "transcribed_seconds": 0.0,
        "behind_seconds": 20.0,
    }
    pipeline.transcribe_take(take)
    progress = recording_summary(take.meeting)["transcription"]
    assert progress["received_seconds"] == 20.0
    assert 0 < progress["transcribed_seconds"] <= 20.0
    assert progress["behind_seconds"] == pytest.approx(20.0 - progress["transcribed_seconds"])
    finish(take)
    pipeline.transcribe_take(take)
    assert transcription_progress(take.meeting)["behind_seconds"] == pytest.approx(0, abs=0.1)
