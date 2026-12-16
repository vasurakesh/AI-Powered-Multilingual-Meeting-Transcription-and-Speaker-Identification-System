import pytest
from django.urls import reverse

from apps.accounts.models import Role
from apps.core.models import AuditLog
from apps.meetings.models import AudioStatus, Meeting, ProcessingStatus, RecordingStatus
from apps.transcription.models import TranscriptSegment

pytestmark = pytest.mark.django_db


@pytest.fixture
def owner(make_user):
    return make_user("owner")


@pytest.fixture
def meeting(owner):
    return Meeting.objects.create(meeting_title="Edit", meeting_date="2026-12-10T10:00:00Z", created_by=owner)


def make_segment(meeting, language="hi"):
    return TranscriptSegment.objects.create(
        meeting=meeting,
        start_timestamp=1.0,
        end_timestamp=3.0,
        original_language=language,
        original_text="नमस्ते" if language == "hi" else "helo",
        english_text="Hello" if language == "hi" else "helo",
    )


def edit_url(meeting, seg):
    return reverse("segment-edit", args=[meeting.meeting_id, seg.pk])


def test_edit_keeps_automatic_text_and_can_be_reverted(auth_api, owner, meeting):
    seg = make_segment(meeting)
    client = auth_api(owner)
    res = client.patch(edit_url(meeting, seg), {"english_text": "Hello, everyone"}, format="json")
    assert res.status_code == 200, res.content
    assert res.data["is_manually_edited"] and res.data["edited_by_name"] == "owner"
    seg.refresh_from_db()
    assert seg.english_text == "Hello, everyone" and seg.original_text == "नमस्ते"
    assert seg.auto_english_text == "Hello"

    # A second edit keeps the original automatic text, not the first edit.
    client.patch(edit_url(meeting, seg), {"original_text": "नमस्ते सभी"}, format="json")
    seg.refresh_from_db()
    assert seg.auto_english_text == "Hello" and seg.auto_original_text == "नमस्ते"

    listed = client.get(reverse("meeting-transcript", args=[meeting.meeting_id])).data[0]
    assert listed["is_manually_edited"] and listed["auto_english_text"] == "Hello"

    res = client.post(reverse("segment-revert", args=[meeting.meeting_id, seg.pk]))
    assert res.status_code == 200
    seg.refresh_from_db()
    assert (seg.original_text, seg.english_text, seg.is_manually_edited) == ("नमस्ते", "Hello", False)
    assert AuditLog.objects.filter(action="segment.edit").count() == 2
    assert AuditLog.objects.filter(action="segment.revert").count() == 1


def test_english_segment_edits_both_texts(auth_api, owner, meeting):
    seg = make_segment(meeting, "en")
    auth_api(owner).patch(edit_url(meeting, seg), {"english_text": "Hello"}, format="json")
    seg.refresh_from_db()
    assert seg.original_text == seg.english_text == "Hello"


def test_validation_and_permissions(auth_api, owner, meeting, make_user):
    seg = make_segment(meeting)
    assert auth_api(owner).patch(edit_url(meeting, seg), {}, format="json").status_code == 400
    assert auth_api(owner).patch(edit_url(meeting, seg), {"english_text": "  "}, format="json").status_code == 400
    viewer = make_user("viewer")
    meeting.shared_with.add(viewer)
    assert auth_api(viewer).patch(edit_url(meeting, seg), {"english_text": "x"}, format="json").status_code == 403
    stranger = make_user("stranger")
    assert auth_api(stranger).patch(edit_url(meeting, seg), {"english_text": "x"}, format="json").status_code == 404
    admin = make_user("boss", role=Role.ADMIN)
    assert auth_api(admin).patch(edit_url(meeting, seg), {"english_text": "x"}, format="json").status_code == 200


def test_refine_endpoint_checks_state(
    auth_api, owner, meeting, settings, monkeypatch, django_capture_on_commit_callbacks
):
    settings.ASR_ENABLED = True
    url = reverse("meeting-refine", args=[meeting.meeting_id])
    res = auth_api(owner).post(url)
    assert res.status_code == 400 and "not finalized" in str(res.data)

    Meeting.objects.filter(pk=meeting.pk).update(
        recording_status=RecordingStatus.STOPPED,
        audio_status=AudioStatus.READY,
        audio_file="m/meeting.wav",
        processing_status=ProcessingStatus.COMPLETED,
    )
    from apps.transcription import tasks

    queued = []
    monkeypatch.setattr(tasks.refine_meeting_task, "delay", lambda pk: queued.append(pk))
    with django_capture_on_commit_callbacks(execute=True):
        res = auth_api(owner).post(url)
    assert res.status_code == 202 and res.data["processing_status"] == "post_processing"
    assert queued == [meeting.pk]
    res = auth_api(owner).post(url)  # already running
    assert res.status_code == 400 and "already" in str(res.data)


@pytest.fixture
def installed(monkeypatch, settings):
    from apps.transcription import model_check

    settings.WHISPER_MODEL_CHOICES = ["small", "medium", "large-v3"]
    settings.WHISPER_MODEL = "small"
    settings.REFINE_WHISPER_MODEL = "medium"
    monkeypatch.setattr(model_check, "whisper_model_path", lambda name: None if name == "large-v3" else "/m")


def test_models_endpoint_lists_only_installed_models(auth_api, owner, installed):
    res = auth_api(owner).get(reverse("transcription-models"))
    assert res.status_code == 200
    assert [m["name"] for m in res.data["models"]] == ["small", "medium"]
    assert res.data["default"] == "medium"


def test_retranscribe_with_chosen_model(
    auth_api, owner, meeting, settings, installed, monkeypatch, django_capture_on_commit_callbacks, make_user
):
    settings.ASR_ENABLED = True
    settings.REFINE_TRANSCRIBE = False
    url = reverse("meeting-retranscribe", args=[meeting.meeting_id])
    client = auth_api(owner)
    assert client.post(url, {}, format="json").status_code == 400
    res = client.post(url, {"model": "large-v3"}, format="json")
    assert res.status_code == 400 and "not installed" in str(res.data)
    res = client.post(url, {"model": "huge"}, format="json")
    assert res.status_code == 400 and "not one of the models" in str(res.data)
    res = client.post(url, {"model": "small"}, format="json")
    assert res.status_code == 400 and "not finalized" in str(res.data)

    Meeting.objects.filter(pk=meeting.pk).update(
        recording_status=RecordingStatus.STOPPED,
        audio_status=AudioStatus.READY,
        audio_file="m/meeting.wav",
        processing_status=ProcessingStatus.COMPLETED,
    )
    viewer = make_user("viewer")
    meeting.shared_with.add(viewer)
    assert auth_api(viewer).post(url, {"model": "small"}, format="json").status_code == 403

    from apps.transcription import tasks

    queued = []
    monkeypatch.setattr(tasks.refine_meeting_task, "delay", lambda pk: queued.append(pk))
    with django_capture_on_commit_callbacks(execute=True):
        res = client.post(url, {"model": "small"}, format="json")
    assert res.status_code == 202 and res.data["processing_status"] == "post_processing"
    assert queued == [meeting.pk]
    meeting.refresh_from_db()
    assert meeting.refine_summary["model"] == "small" and meeting.refine_summary["mode"] == "full"
    assert AuditLog.objects.filter(action="transcript.retranscribe", metadata__model="small").exists()
    res = client.post(url, {"model": "medium"}, format="json")  # already running
    assert res.status_code == 400 and "already" in str(res.data)
