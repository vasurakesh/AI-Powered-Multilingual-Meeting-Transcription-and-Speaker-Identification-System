"""
Transcription of uploaded audio files, end to end with a fake speech engine and fake voices:
upload in parts -> FFmpeg conversion -> post-meeting pass with the chosen model -> PDF / Word.
"""

import shutil
import subprocess
from datetime import timedelta

import numpy as np
import pytest
from django.utils import timezone

from apps.meetings.models import AudioStatus, Meeting, MeetingSource, ProcessingStatus
from apps.recordings import storage
from apps.recordings.models import AudioUpload, UploadStatus
from apps.recordings.retention import apply_retention
from apps.speakers.tests.fakes import silence, tone
from apps.transcription import model_check
from apps.transcription.audio import SAMPLE_RATE
from apps.transcription.tests.test_refine import fake  # noqa: F401 - fixture

pytestmark = [
    pytest.mark.django_db(transaction=True),
    pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg not installed"),
]

INSTALLED = {"small", "medium"}


@pytest.fixture
def models(monkeypatch, settings):
    settings.WHISPER_MODEL = "small"
    settings.REFINE_WHISPER_MODEL = ""
    settings.WHISPER_MODEL_CHOICES = ["tiny", "small", "medium", "large-v3"]
    monkeypatch.setattr(model_check, "whisper_model_path", lambda name: f"/m/{name}" if name in INSTALLED else None)


def encode(audio: np.ndarray, fmt: str) -> bytes:
    """Encode float audio with FFmpeg into another format (MP3, ...), as a user's file would be."""
    return subprocess.run(
        ["ffmpeg", "-v", "error", "-f", "f32le", "-ar", str(SAMPLE_RATE), "-ac", "1", "-i", "-", "-f", fmt, "-"],
        input=audio.astype(np.float32).tobytes(),
        capture_output=True,
        check=True,
    ).stdout


def two_voices() -> np.ndarray:
    return np.concatenate([np.concatenate([tone(v, 5.0), silence(2.0)]) for v in (0, 1, 0, 1)])


def upload(client, data: bytes, *, name="board meeting.mp3", model="medium", part=1000):
    created = client.post(
        "/api/uploads/", {"file_name": name, "size_bytes": len(data), "whisper_model": model}, format="json"
    )
    assert created.status_code == 201, created.data
    meeting_id = created.data["meeting"]["meeting_id"]
    for offset in range(0, len(data), part):
        r = client.put(
            f"/api/uploads/{meeting_id}/?offset={offset}",
            data[offset : offset + part],
            content_type="application/octet-stream",
        )
        assert r.status_code == 200, r.data
    return meeting_id


def test_models_endpoint_lists_only_installed_models(models, make_user, auth_api):
    r = auth_api(make_user()).get("/api/transcription/models/")
    assert r.status_code == 200
    assert [m["name"] for m in r.data["models"]] == ["small", "medium"]
    assert r.data["default"] == "small"


def test_uploaded_mp3_is_transcribed_with_the_chosen_model(models, fake, make_user, auth_api, settings):  # noqa: F811
    settings.UPLOAD_PART_BYTES = 1000
    client = auth_api(make_user())
    data = encode(two_voices(), "mp3")
    meeting_id = upload(client, data)

    status = client.get(f"/api/uploads/{meeting_id}/").data
    assert status["received_bytes"] == len(data) and status["status"] == UploadStatus.UPLOADING

    r = client.post(f"/api/uploads/{meeting_id}/complete/")
    assert r.status_code == 202, r.data
    meeting = Meeting.objects.get(meeting_id=meeting_id)  # eager Celery: converted and transcribed
    assert meeting.source == MeetingSource.UPLOAD
    assert meeting.meeting_title == "board meeting"
    assert meeting.audio_status == AudioStatus.READY
    assert meeting.processing_status == ProcessingStatus.COMPLETED, meeting.refine_error
    assert abs(meeting.audio_duration - 28.0) < 0.3
    assert meeting.refine_summary["model"] == "medium"
    assert set(fake.models) == {"medium"}  # the model picked at upload, not the server default
    assert storage.absolute(meeting.audio_file).exists()

    segments = list(meeting.segments.select_related("speaker").order_by("start_timestamp"))
    assert len(segments) == 4
    assert [s.speaker.speaker_code for s in segments] == [1, 2, 1, 2]

    summary = client.get(f"/api/meetings/{meeting_id}/recording/").data
    assert summary["upload"]["file_name"] == "board meeting.mp3"
    assert summary["upload"]["status"] == UploadStatus.READY
    detail = client.get(f"/api/meetings/{meeting_id}/").data
    assert detail["source"] == "upload" and detail["upload"]["whisper_model"] == "medium"
    assert [m["meeting_id"] for m in client.get("/api/meetings/?source=upload").data["results"]] == [meeting_id]

    for kind in ("pdf", "docx", "original"):
        made = client.post(f"/api/meetings/{meeting_id}/exports/", {"file_type": kind}, format="json")
        assert made.status_code in (200, 201, 202), made.data
        export = client.get(f"/api/meetings/{meeting_id}/exports/{made.data['id']}/").data
        assert export["status"] == "ready", export


def test_completing_twice_and_resending_a_part_are_harmless(models, fake, make_user, auth_api, settings):  # noqa: F811
    settings.UPLOAD_PART_BYTES = 4000
    client = auth_api(make_user())
    data = encode(two_voices()[: 3 * SAMPLE_RATE], "wav")
    created = client.post(
        "/api/uploads/", {"file_name": "a.wav", "size_bytes": len(data), "whisper_model": "small"}, format="json"
    ).data
    mid = created["meeting"]["meeting_id"]
    url = f"/api/uploads/{mid}/"
    assert client.put(f"{url}?offset=0", data[:4000], content_type="application/octet-stream").status_code == 200
    # the response was lost: the browser sends the same part again
    assert client.put(f"{url}?offset=0", data[:4000], content_type="application/octet-stream").status_code == 200
    skipped = client.put(f"{url}?offset=8000", data[8000:12000], content_type="application/octet-stream")
    assert skipped.status_code == 409 and skipped.data["received_bytes"] == 4000
    too_big = client.put(f"{url}?offset=4000", data[4000:8001], content_type="application/octet-stream")
    assert too_big.status_code == 400
    early = client.post(f"{url}complete/")
    assert early.status_code == 400
    for offset in range(4000, len(data), 4000):
        r = client.put(f"{url}?offset={offset}", data[offset : offset + 4000], content_type="application/octet-stream")
        assert r.status_code == 200
    assert storage.absolute(AudioUpload.objects.get().file).read_bytes() == data
    assert client.post(f"{url}complete/").status_code == 202
    assert client.post(f"{url}complete/").status_code == 202
    assert Meeting.objects.get().processing_status == ProcessingStatus.COMPLETED


def test_upload_checks_size_and_model(models, make_user, auth_api, settings):
    settings.ASR_ENABLED = True
    settings.UPLOAD_MAX_BYTES = 2 * 1024**3
    client = auth_api(make_user())

    def create(**over):
        body = {"file_name": "x.mp3", "size_bytes": 100, "whisper_model": "small", **over}
        return client.post("/api/uploads/", body, format="json")

    assert create(size_bytes=2 * 1024**3 + 1).status_code == 400
    assert create(size_bytes=2 * 1024**3).status_code == 201
    assert "not installed" in str(create(whisper_model="large-v3").data)
    assert create(whisper_model="made-up").status_code == 400
    assert create(size_bytes=0).status_code == 400


def test_other_users_cannot_send_parts(models, make_user, auth_api, settings):
    settings.ASR_ENABLED = True
    owner = auth_api(make_user("owner"))
    mid = owner.post(
        "/api/uploads/", {"file_name": "x.mp3", "size_bytes": 10, "whisper_model": "small"}, format="json"
    ).data["meeting"]["meeting_id"]
    other = auth_api(make_user("other"))
    r = other.put(f"/api/uploads/{mid}/?offset=0", b"0123456789", content_type="application/octet-stream")
    assert r.status_code == 404


def test_a_file_without_audio_fails_with_a_clear_message(models, fake, make_user, auth_api):  # noqa: F811
    client = auth_api(make_user())
    data = b"this is not audio at all" * 100
    mid = upload(client, data, name="notes.txt", model="small", part=10_000)
    client.post(f"/api/uploads/{mid}/complete/")
    meeting = Meeting.objects.get()
    assert meeting.audio_status == AudioStatus.FAILED
    assert meeting.processing_status == ProcessingStatus.FAILED
    assert "could not be read as audio" in meeting.upload.error


def test_abandoned_uploads_are_removed(models, make_user, auth_api, settings):
    settings.ASR_ENABLED = True
    client = auth_api(make_user())
    mid = client.post(
        "/api/uploads/", {"file_name": "x.mp3", "size_bytes": 10, "whisper_model": "small"}, format="json"
    ).data["meeting"]["meeting_id"]
    AudioUpload.objects.update(updated_at=timezone.now() - timedelta(hours=settings.UPLOAD_ABANDON_HOURS + 1))
    assert apply_retention()["abandoned_uploads_deleted"] == 1
    assert not Meeting.objects.filter(meeting_id=mid).exists()
