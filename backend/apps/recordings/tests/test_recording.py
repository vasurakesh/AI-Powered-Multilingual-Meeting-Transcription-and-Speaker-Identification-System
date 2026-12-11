import shutil
import subprocess
import wave
from datetime import timedelta
from pathlib import Path

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.utils import timezone

from apps.meetings.models import AudioStatus, Meeting, RecordingStatus
from apps.recordings import services, storage
from apps.recordings.models import AudioChunk, RecordingTake
from apps.recordings.tasks import finalize_recording

pytestmark = [
    pytest.mark.django_db(transaction=True),
    pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg not installed"),
]

MEETING = {
    "meeting_title": "Recording test",
    "meeting_date": "2026-12-10T10:00:00Z",
    "expected_participants": 3,
}


@pytest.fixture(autouse=True)
def recordings_root(settings, tmp_path):
    settings.RECORDINGS_ROOT = tmp_path / "recordings"
    settings.RECORDING_FINALIZE_GRACE_SECONDS = 0
    return settings.RECORDINGS_ROOT


@pytest.fixture(scope="session")
def webm_bytes(tmp_path_factory) -> bytes:
    """6 seconds of Opus in WebM, like a MediaRecorder stream."""
    out = tmp_path_factory.mktemp("audio") / "tone.webm"
    subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=440:duration=6",
            "-ac",
            "1",
            "-c:a",
            "libopus",
            "-b:a",
            "32k",
            "-f",
            "webm",
            str(out),
        ],
        check=True,
    )
    return out.read_bytes()


def split(data: bytes, parts: int) -> list[bytes]:
    size = len(data) // parts + 1
    return [data[i : i + size] for i in range(0, len(data), size)]


@pytest.fixture
def owner(make_user):
    return make_user("owner")


@pytest.fixture
def client(auth_api, owner):
    return auth_api(owner)


@pytest.fixture
def meeting_id(client):
    return client.post("/api/meetings/", MEETING, format="json").data["meeting_id"]


def upload(client, mid, take, seq, data, start=0.0, end=2.0, mime="audio/webm;codecs=opus"):
    return client.post(
        f"/api/meetings/{mid}/chunks/",
        {
            "take": take,
            "sequence": seq,
            "start_offset": start,
            "end_offset": end,
            "mime_type": mime,
            "file": SimpleUploadedFile(f"{seq}.webm", data, content_type="audio/webm"),
        },
        format="multipart",
    )


def start(client, mid, consent=True):
    return client.post(f"/api/meetings/{mid}/recording/start/", {"consent": consent}, format="json")


# --- lifecycle --------------------------------------------------------------


def test_start_requires_consent(client, meeting_id):
    assert start(client, meeting_id, consent=False).status_code == 400
    res = start(client, meeting_id)
    assert res.status_code == 200
    assert res.data["meeting"]["recording_status"] == "recording"
    assert res.data["meeting"]["recording_consent"] is True
    assert res.data["meeting"]["audio_status"] == "receiving"


def test_state_machine(client, meeting_id):
    base = f"/api/meetings/{meeting_id}/recording"
    assert client.post(f"{base}/pause/").status_code == 409
    start(client, meeting_id)
    assert start(client, meeting_id).status_code == 409
    assert client.post(f"{base}/resume/").status_code == 409
    assert client.post(f"{base}/pause/").data["meeting"]["recording_status"] == "paused"
    assert client.post(f"{base}/resume/").data["meeting"]["recording_status"] == "recording"
    res = client.post(f"{base}/stop/", {"final_sequences": {}}, format="json")
    assert res.data["meeting"]["recording_status"] == "stopped"
    assert res.data["meeting"]["audio_status"] == "none"  # nothing was uploaded
    assert client.post(f"{base}/stop/", {}, format="json").status_code == 409


def test_shared_viewer_cannot_control_or_upload(auth_api, make_user, client, meeting_id, webm_bytes):
    viewer = make_user("viewer")
    client.patch(f"/api/meetings/{meeting_id}/", {"shared_with": ["viewer"]}, format="json")
    start(client, meeting_id)
    v = auth_api(viewer)
    assert v.get(f"/api/meetings/{meeting_id}/recording/").status_code == 200
    assert v.post(f"/api/meetings/{meeting_id}/recording/pause/").status_code == 403
    assert upload(v, meeting_id, 1, 0, webm_bytes[:100]).status_code == 403
    assert auth_api(make_user("stranger")).get(f"/api/meetings/{meeting_id}/recording/").status_code == 404


# --- chunks -----------------------------------------------------------------


def test_upload_rejected_before_start(client, meeting_id, webm_bytes):
    assert upload(client, meeting_id, 1, 0, webm_bytes[:500]).status_code == 409


def test_rejects_wrong_type_and_bad_magic(client, meeting_id, webm_bytes):
    start(client, meeting_id)
    assert upload(client, meeting_id, 1, 0, webm_bytes[:500], mime="video/x-msvideo").status_code == 400
    assert upload(client, meeting_id, 1, 0, b"not audio at all").status_code == 400
    assert upload(client, meeting_id, 1, 0, webm_bytes[:500], start=3, end=1).status_code == 400


def test_rejects_oversized_chunk(settings, client, meeting_id, webm_bytes):
    settings.AUDIO_CHUNK_MAX_BYTES = 100
    start(client, meeting_id)
    assert upload(client, meeting_id, 1, 0, webm_bytes[:500]).status_code == 400


def test_out_of_order_and_duplicate_chunks_assemble_exactly(client, meeting_id, webm_bytes, recordings_root):
    start(client, meeting_id)
    parts = split(webm_bytes, 3)
    assert upload(client, meeting_id, 1, 2, parts[2], 4, 6).data["assembled_through"] == -1
    assert upload(client, meeting_id, 1, 0, parts[0], 0, 2).data["assembled_through"] == 0
    dup = upload(client, meeting_id, 1, 0, parts[0], 0, 2)
    assert dup.status_code == 200 and dup.data["duplicate"] is True
    assert upload(client, meeting_id, 1, 0, parts[0][:-1] + b"x", 0, 2).status_code == 409  # same slot, other bytes
    assert upload(client, meeting_id, 1, 1, parts[1], 2, 4).data["assembled_through"] == 2

    take = RecordingTake.objects.get(meeting__meeting_id=meeting_id, index=1)
    assert storage.absolute(take.stream_file).read_bytes() == webm_bytes
    assert AudioChunk.objects.filter(take=take).count() == 3

    status = client.get(f"/api/meetings/{meeting_id}/recording/").data
    assert status["chunks_received"] == 3
    assert status["recorded_seconds"] == 6
    assert status["takes"][0]["assembled_through"] == 2


def test_recording_continues_while_paused_chunks_arrive(client, meeting_id, webm_bytes):
    start(client, meeting_id)
    parts = split(webm_bytes, 2)
    upload(client, meeting_id, 1, 0, parts[0], 0, 3)
    client.post(f"/api/meetings/{meeting_id}/recording/pause/")
    # A chunk flushed by pausing still arrives after the pause request.
    assert upload(client, meeting_id, 1, 1, parts[1], 3, 6).status_code == 201


# --- finalization -------------------------------------------------------------


def wav_seconds(path: Path) -> float:
    with wave.open(str(path)) as w:
        return w.getnframes() / w.getframerate()


def test_stop_finalizes_to_wav(client, meeting_id, webm_bytes):
    start(client, meeting_id)
    for i, part in enumerate(split(webm_bytes, 3)):
        upload(client, meeting_id, 1, i, part, i * 2, i * 2 + 2)
    res = client.post(f"/api/meetings/{meeting_id}/recording/stop/", {"final_sequences": {"1": 2}}, format="json")
    assert res.status_code == 200
    meeting = Meeting.objects.get(meeting_id=meeting_id)  # eager Celery already ran
    assert meeting.audio_status == AudioStatus.READY, meeting.audio_notes
    final = storage.absolute(meeting.audio_file)
    assert final.name == "meeting.wav"
    assert wav_seconds(final) == pytest.approx(6.0, abs=0.1)
    assert meeting.audio_duration == pytest.approx(6.0, abs=0.1)
    assert meeting.duration.total_seconds() == pytest.approx(6.0, abs=0.1)
    with wave.open(str(final)) as w:
        assert w.getnchannels() == 1 and w.getframerate() == 48000
    # The take stream (the original recording) stays; the separate chunk files are cleaned up.
    take = meeting.takes.get()
    assert storage.absolute(take.stream_file).read_bytes() == webm_bytes
    assert not any(storage.absolute(c.audio_file).exists() for c in meeting.audio_chunks.all())


def test_multiple_takes_are_joined_in_order(client, meeting_id, webm_bytes):
    start(client, meeting_id)
    upload(client, meeting_id, 1, 0, webm_bytes, 0, 6)
    upload(client, meeting_id, 2, 0, webm_bytes, 6, 12)  # e.g. page reloaded mid-meeting
    client.post(f"/api/meetings/{meeting_id}/recording/stop/", {"final_sequences": {"2": 0}}, format="json")
    meeting = Meeting.objects.get(meeting_id=meeting_id)
    assert meeting.audio_status == AudioStatus.READY
    assert meeting.audio_duration == pytest.approx(12.0, abs=0.2)
    takes = list(meeting.takes.order_by("index"))
    assert takes[1].final_offset == pytest.approx(takes[0].duration, abs=0.01)


def test_finalize_waits_for_missing_chunks_then_marks_gaps(settings, client, meeting_id, webm_bytes):
    start(client, meeting_id)
    parts = split(webm_bytes, 3)
    upload(client, meeting_id, 1, 0, parts[0], 0, 2)
    client.post(f"/api/meetings/{meeting_id}/recording/stop/", {"final_sequences": {"1": 2}}, format="json")
    meeting = Meeting.objects.get(meeting_id=meeting_id)
    assert meeting.audio_status == AudioStatus.FINALIZING  # still waiting for chunks 1-2

    # A late chunk is still accepted after Stop.
    assert upload(client, meeting_id, 1, 1, parts[1], 2, 4).status_code == 201
    assert finalize_recording(meeting.pk) == "waiting"

    # Past the maximum wait, finalize with what arrived and record the gap.
    Meeting.objects.filter(pk=meeting.pk).update(stop_requested_at=timezone.now() - timedelta(hours=1))
    finalize_recording(meeting.pk)
    meeting.refresh_from_db()
    assert meeting.audio_status == AudioStatus.INCOMPLETE
    assert "chunks 2 never arrived" in meeting.audio_notes
    assert meeting.audio_file
    # No more uploads once finalized.
    assert upload(client, meeting_id, 1, 2, parts[2], 4, 6).status_code == 409


def test_readiness_ranges():
    assert services._ranges([1, 2, 3, 5, 7, 8]) == "1-3, 5, 7-8"


def test_meeting_status_fields_still_read_only(client, meeting_id):
    client.patch(f"/api/meetings/{meeting_id}/", {"audio_status": "ready", "audio_file": "x"}, format="json")
    meeting = Meeting.objects.get(meeting_id=meeting_id)
    assert meeting.audio_status == AudioStatus.NONE
    assert meeting.recording_status == RecordingStatus.NOT_STARTED


def test_meeting_started_without_any_audio_can_be_stopped(client, meeting_id):
    # E.g. the browser could not open the microphone after the meeting was marked as recording.
    start(client, meeting_id)
    res = client.post(f"/api/meetings/{meeting_id}/recording/stop/", {"final_sequences": {}}, format="json")
    assert res.status_code == 200
    meeting = Meeting.objects.get(meeting_id=meeting_id)
    assert meeting.recording_status == RecordingStatus.STOPPED
    assert meeting.audio_status == AudioStatus.NONE


# --- retention and clean-up ---------------------------------------------------


def recorded_meeting(client, meeting_id, webm_bytes) -> Meeting:
    start(client, meeting_id)
    upload(client, meeting_id, 1, 0, webm_bytes, 0, 6)
    client.post(f"/api/meetings/{meeting_id}/recording/stop/", {"final_sequences": {"1": 0}}, format="json")
    return Meeting.objects.get(meeting_id=meeting_id)


def test_keep_chunk_files_setting(settings, client, meeting_id, webm_bytes):
    settings.KEEP_CHUNK_FILES = True
    meeting = recorded_meeting(client, meeting_id, webm_bytes)
    assert all(storage.absolute(c.audio_file).exists() for c in meeting.audio_chunks.all())


def test_deleting_a_meeting_removes_its_files(settings, tmp_path, client, meeting_id, webm_bytes, recordings_root):
    settings.EXPORTS_ROOT = tmp_path / "exports"
    meeting = recorded_meeting(client, meeting_id, webm_bytes)
    (settings.EXPORTS_ROOT / meeting_id).mkdir(parents=True)
    (settings.EXPORTS_ROOT / meeting_id / "export_1.pdf").write_bytes(b"%PDF")
    assert (recordings_root / meeting_id / "meeting.wav").exists()
    assert client.delete(f"/api/meetings/{meeting.meeting_id}/").status_code == 204
    assert not (recordings_root / meeting_id).exists()
    assert not (settings.EXPORTS_ROOT / meeting_id).exists()


def test_retention_deletes_old_recordings_but_keeps_transcripts(settings, client, meeting_id, webm_bytes):
    from apps.core.models import AuditLog
    from apps.recordings.retention import apply_retention
    from apps.transcription.models import TranscriptSegment

    meeting = recorded_meeting(client, meeting_id, webm_bytes)
    TranscriptSegment.objects.create(meeting=meeting, start_timestamp=0, end_timestamp=2, original_text="hello")
    settings.RETENTION_AUDIO_DAYS = 30
    assert apply_retention()["recordings_deleted"] == 0  # too recent
    old = timezone.now() - timedelta(days=31)
    Meeting.objects.filter(pk=meeting.pk).update(start_time=old, end_time=old)
    assert apply_retention()["recordings_deleted"] == 1
    meeting.refresh_from_db()
    assert meeting.audio_status == AudioStatus.DELETED and meeting.audio_file == ""
    assert not (Path(settings.RECORDINGS_ROOT) / meeting_id).exists()
    assert meeting.segments.count() == 1
    assert AuditLog.objects.filter(action="retention.recording_deleted").count() == 1
    assert client.post(f"/api/meetings/{meeting_id}/exports/", {"file_type": "wav"}, format="json").status_code == 400
    assert apply_retention()["recordings_deleted"] == 0  # already done


def test_retention_deletes_old_meetings(settings, client, meeting_id, webm_bytes):
    from apps.recordings.retention import apply_retention

    meeting = recorded_meeting(client, meeting_id, webm_bytes)
    live = client.post("/api/meetings/", MEETING, format="json").data["meeting_id"]
    start(client, live)  # still recording: never deleted, however old
    old = timezone.now() - timedelta(days=400)
    Meeting.objects.update(start_time=old, end_time=old, meeting_date=old)
    settings.RETENTION_MEETING_DAYS = 365
    assert apply_retention()["meetings_deleted"] == 1
    assert not Meeting.objects.filter(pk=meeting.pk).exists()
    assert not (Path(settings.RECORDINGS_ROOT) / meeting_id).exists()
    assert Meeting.objects.filter(meeting_id=live).exists()
