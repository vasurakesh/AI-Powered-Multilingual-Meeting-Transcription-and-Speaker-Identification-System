"""
Post-meeting refinement with a fake speech engine, fake voice-activity detection and
fake voice embeddings (sine tones stand in for voices), so no models are needed.
"""

import shutil
import subprocess

import numpy as np
import pytest

from apps.meetings.models import AudioStatus, Meeting, ProcessingStatus, RecordingStatus
from apps.recordings import storage
from apps.recordings.models import RecordingTake
from apps.speakers import embedding
from apps.speakers.models import Speaker
from apps.speakers.tests.fakes import fake_embed, silence, tone, voice_vector
from apps.transcription import engine, refine, tasks
from apps.transcription.audio import SAMPLE_RATE
from apps.transcription.models import RefinedTurn, SegmentSource, TranscriptSegment

from .test_pipeline import fake_vad

pytestmark = [
    pytest.mark.django_db(transaction=True),
    pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg not installed"),
]

# Four 5 s turns, 2 s apart: voice 0, voice 1, voice 0, voice 1.
TURNS = [(0.0, 0), (7.0, 1), (14.0, 0), (21.0, 1)]
DURATION = 28.0


class FakeEngine:
    def __init__(self):
        self.models = []

    def detect(self, audio, allowed=None):
        return engine.LanguageGuess("en", 0.97, False, {"en": 0.97})

    def transcribe(self, audio, language, initial_prompt=None):
        self.models.append(engine.model_name())
        dur = len(audio) / SAMPLE_RATE
        return [engine.Recognized(0.1, dur - 0.1, "refined words here", [[0.1, 0.6, "refined", 0.9]], -0.1, 0.01)]

    def translate(self, audio, language):
        return "translated"


@pytest.fixture
def fake(monkeypatch, settings, tmp_path):
    settings.RECORDINGS_ROOT = tmp_path / "rec"
    settings.ASR_ENABLED = True
    settings.DIARIZATION_ENABLED = True
    settings.REFINE_ENABLED = True
    settings.REFINE_TRANSCRIBE = True
    settings.REFINE_WINDOW_SECONDS = 20
    settings.REFINE_SLICE_SECONDS = 15  # forces several task runs
    import faster_whisper.vad as vad

    monkeypatch.setattr(vad, "get_speech_timestamps", fake_vad)
    f = FakeEngine()
    monkeypatch.setattr(engine, "detect_language", f.detect)
    monkeypatch.setattr(engine, "transcribe", f.transcribe)
    monkeypatch.setattr(engine, "translate_to_english", f.translate)
    monkeypatch.setattr(embedding, "embed", fake_embed)
    return f


def write_wav(path, audio):
    path.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        ["ffmpeg", "-v", "error", "-y", "-f", "f32le", "-ar", str(SAMPLE_RATE), "-ac", "1", "-i", "-", str(path)],
        input=audio.astype(np.float32).tobytes(),
        check=True,
    )


@pytest.fixture
def meeting(make_user, fake):
    """A stopped meeting whose live pass split voice 0 into two speakers and missed the last turn."""
    m = Meeting.objects.create(
        meeting_title="Refine",
        meeting_date="2026-12-10T10:00:00Z",
        created_by=make_user("owner"),
        recording_consent=True,
        recording_status=RecordingStatus.STOPPED,
        audio_status=AudioStatus.READY,
        processing_status=ProcessingStatus.COMPLETED,
    )
    audio = np.concatenate([np.concatenate([tone(v, 5.0), silence(2.0)]) for _, v in TURNS])
    m.audio_file = storage.final_audio_path(m)
    write_wav(storage.absolute(m.audio_file), audio)
    m.audio_duration = DURATION
    m.save()
    take = RecordingTake.objects.create(
        meeting=m,
        index=1,
        mime_type="audio/webm",
        stream_file="x",
        start_offset=0.0,
        duration=DURATION,
        final_offset=0.0,
        asr_until=DURATION,
        next_sequence=1,
    )
    chairman = Speaker(meeting=m, speaker_code=1, speaker_name="Chairman")
    chairman.set_profile(voice_vector(0), 5.0)
    chairman.save()
    p2 = Speaker(meeting=m, speaker_code=2)
    p2.set_profile(voice_vector(1), 5.0)
    p2.save()
    duplicate = Speaker(meeting=m, speaker_code=3)  # voice 0 again, created by mistake
    duplicate.set_profile(voice_vector(0), 1.0)
    duplicate.save()
    for (start, _), speaker in zip(TURNS[:3], [chairman, p2, duplicate], strict=True):
        TranscriptSegment.objects.create(
            meeting=m,
            take=take,
            speaker=speaker,
            start_timestamp=start + 0.2,
            end_timestamp=start + 4.8,
            original_language="en",
            original_text="live words",
            english_text="live words",
        )
    return m


def final_transcript(meeting):
    return list(meeting.segments.select_related("speaker").order_by("start_timestamp"))


def test_refinement_retranscribes_and_reclusters_speakers(meeting, fake):
    assert refine.start_refinement(meeting)  # eager Celery: runs every slice to the end
    meeting.refresh_from_db()
    assert meeting.processing_status == ProcessingStatus.COMPLETED
    assert meeting.refined_at is not None and meeting.refine_progress == 1.0

    segs = final_transcript(meeting)
    assert [round(s.start_timestamp) for s in segs] == [0, 7, 14, 21]
    assert all(s.source == SegmentSource.FINAL and s.is_final for s in segs)
    assert segs[0].original_text == "Refined words here."  # tidied: capital letter and full stop
    # One person, one speaker: the duplicate is gone and the name given live is kept.
    assert [s.speaker.display_name for s in segs] == ["Chairman", "Person 2", "Chairman", "Person 2"]
    assert sorted(meeting.speakers.values_list("speaker_code", flat=True)) == [1, 2]
    summary = meeting.refine_summary
    assert summary["recovered_segments"] == 1  # the turn the live pass missed
    assert summary["speakers_before"] == 3 and summary["speakers_after"] == 2
    assert summary["live_segments"] == 3 and summary["final_segments"] == 4
    assert not RefinedTurn.objects.filter(meeting=meeting).exists()
    chairman = meeting.speakers.get(speaker_name="Chairman")
    assert chairman.segment_count == 2


def test_manual_edits_and_speaker_corrections_survive(meeting):
    live = final_transcript(meeting)
    edited = live[1]
    edited.original_text = edited.english_text = "Corrected by hand"
    edited.is_manually_edited = True
    edited.save()
    p2 = meeting.speakers.get(speaker_code=2)
    corrected = live[2]
    corrected.speaker = p2  # a person said this was Person 2, whatever the voice suggests
    corrected.speaker_is_manual = True
    corrected.save()

    refine.start_refinement(meeting)
    segs = final_transcript(meeting)
    assert len(segs) == 4  # no duplicate of the edited segment
    assert segs[1].pk == edited.pk and segs[1].original_text == "Corrected by hand" and segs[1].is_final
    assert segs[2].speaker == p2 and segs[2].speaker_is_manual


def test_speaker_only_mode_keeps_live_text(meeting, fake, settings):
    settings.REFINE_TRANSCRIBE = False
    refine.start_refinement(meeting)
    segs = final_transcript(meeting)
    assert [s.original_text for s in segs] == ["Live words."] * 3
    assert [s.speaker.display_name for s in segs] == ["Chairman", "Person 2", "Chairman"]
    assert fake.models == []  # no speech recognition at all


def test_refine_model_setting_is_used(meeting, fake, settings):
    settings.REFINE_WHISPER_MODEL = "large-v3"
    refine.start_refinement(meeting)
    assert set(fake.models) == {"large-v3"}
    assert engine.model_name() == settings.WHISPER_MODEL  # back to the live model afterwards


def test_chosen_model_is_used_even_in_speaker_only_mode(meeting, fake, settings):
    settings.REFINE_TRANSCRIBE = False  # plain refinement would keep the live text
    settings.REFINE_WHISPER_MODEL = "medium"
    assert refine.start_refinement(meeting, "small", force_transcribe=True)
    assert set(fake.models) == {"small"}
    meeting.refresh_from_db()
    assert meeting.refine_summary["model"] == "small" and meeting.refine_summary["mode"] == "full"
    assert meeting.refine_summary["retranscribe"] is True
    assert [s.original_text for s in final_transcript(meeting)][0] == "Refined words here."
    assert engine.model_name() == settings.WHISPER_MODEL


def test_failure_keeps_live_transcript(meeting, fake, monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("model crashed")

    monkeypatch.setattr(engine, "transcribe", boom)
    refine.start_refinement(meeting)
    meeting.refresh_from_db()
    assert meeting.processing_status == ProcessingStatus.FAILED
    assert "model crashed" in meeting.refine_error
    assert [s.source for s in final_transcript(meeting)] == [SegmentSource.LIVE] * 3


def test_resumes_after_interruption(meeting, settings):
    settings.CELERY_TASK_ALWAYS_EAGER = False  # queue nothing: drive the slices by hand
    from unittest import mock

    with mock.patch.object(tasks.refine_meeting_task, "delay") as delay:
        refine.start_refinement(meeting)
        assert delay.called
        assert tasks.refine_meeting_task(meeting.pk) == "continuing"
        first = RefinedTurn.objects.filter(meeting=meeting).count()
        assert 0 < first < 4
        # A worker restart loses the lock holder; the next run picks up where it stopped.
        Meeting.objects.filter(pk=meeting.pk).update(refine_lock_until=None)
        assert tasks.refine_meeting_task(meeting.pk) == "done"
    assert len(final_transcript(meeting)) == 4


def test_runs_automatically_when_live_transcript_completes(meeting):
    Meeting.objects.filter(pk=meeting.pk).update(processing_status=ProcessingStatus.LIVE)
    tasks._update_meeting_status(meeting.pk)
    meeting.refresh_from_db()
    assert meeting.refined_at is not None and meeting.processing_status == ProcessingStatus.COMPLETED
    tasks._update_meeting_status(meeting.pk)  # later live updates do not start it again
    meeting.refresh_from_db()
    assert meeting.processing_status == ProcessingStatus.COMPLETED


def test_tidy():
    assert refine.tidy("  hello   world ", "en") == "Hello world."
    assert refine.tidy("um, so we, uh, start now", "en", remove_fillers=True) == "So we, start now."
    assert refine.tidy("umbrella hum", "en", remove_fillers=True) == "Umbrella hum."
    assert refine.tidy("नमस्ते सभी", "hi") == "नमस्ते सभी।"
    assert refine.tidy("Done?", "en") == "Done?"
