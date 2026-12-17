"""Dictation: a one-person recording with no meeting to create first (POST /api/dictations/)."""

import io
from datetime import UTC, datetime

import pytest
from django.urls import reverse

from apps.exports import services
from apps.meetings.models import Meeting, MeetingSource, RecordingStatus
from apps.transcription.models import TranscriptSegment

pytestmark = pytest.mark.django_db

HINDI = "कृपया रिपोर्ट शुक्रवार तक भेज दें।"


@pytest.fixture
def owner(make_user):
    return make_user("owner")


def test_create_dictation_is_a_one_speaker_meeting_ready_to_record(auth_api, owner):
    client = auth_api(owner)
    res = client.post(reverse("dictation-create"), {}, format="json")
    assert res.status_code == 201, res.content
    assert res.data["source"] == "dictation"
    assert res.data["meeting_title"].startswith("Dictation ")
    meeting = Meeting.objects.get(meeting_id=res.data["meeting_id"])
    assert (meeting.max_speakers, meeting.expected_participants, meeting.recording_consent) == (1, 1, True)
    assert meeting.created_by == owner

    # Recorded with the meeting endpoints: no consent prompt is needed.
    res = client.post(reverse("recording-start", args=[meeting.meeting_id]), {"consent": False}, format="json")
    assert res.status_code == 200, res.content
    meeting.refresh_from_db()
    assert meeting.recording_status == RecordingStatus.RECORDING


def test_dictation_title_can_be_given(auth_api, owner):
    res = auth_api(owner).post(reverse("dictation-create"), {"title": "Letter to the vendor"}, format="json")
    assert res.data["meeting_title"] == "Letter to the vendor"


def test_dictations_are_not_listed_as_meetings(auth_api, owner):
    client = auth_api(owner)
    client.post(reverse("dictation-create"), {}, format="json")
    Meeting.objects.create(meeting_title="Board meeting", meeting_date="2026-12-17T10:00:00Z", created_by=owner)
    titles = lambda res: [m["meeting_title"] for m in res.data["results"]]  # noqa: E731
    assert titles(client.get("/api/meetings/")) == ["Board meeting"]
    assert len(client.get("/api/meetings/", {"source": "dictation"}).data["results"]) == 1
    assert len(client.get("/api/meetings/", {"source": "all"}).data["results"]) == 2
    # Still reachable by id.
    dictation = Meeting.objects.get(source=MeetingSource.DICTATION)
    assert client.get(f"/api/meetings/{dictation.meeting_id}/").status_code == 200


def test_dictation_needs_login(api):
    assert api.post(reverse("dictation-create"), {}, format="json").status_code == 401


@pytest.fixture
def dictation(owner):
    m = Meeting.objects.create(
        meeting_title="Dictation 17 Dec",
        meeting_date=datetime(2026, 12, 17, 10, 0, tzinfo=UTC),
        created_by=owner,
        source=MeetingSource.DICTATION,
        max_speakers=1,
        expected_participants=1,
    )
    rows = [
        (0.0, "en", "Dear team,", "Dear team,"),
        (2.0, "en", "the review is on Monday.", "the review is on Monday."),
        (9.0, "hi", HINDI, "Please send the report by Friday."),
    ]
    for start, lang, original, english in rows:
        TranscriptSegment.objects.create(
            meeting=m,
            start_timestamp=start,
            end_timestamp=start + 1.5,
            original_language=lang,
            original_text=original,
            english_text=english,
            is_final=True,
        )
    return m


def test_dictation_exports_are_plain_paragraphs(dictation):
    text = services.render_transcript(dictation, "txt", {"mode": "english"}).decode("utf-8-sig")
    assert text.startswith("DICTATION: Dictation 17 Dec\r\n")
    # A short pause joins sentences; a long one starts a new paragraph. No speaker headings or timestamps.
    assert "\r\nDear team, the review is on Monday.\r\n\r\nPlease send the report by Friday.\r\n" in text
    assert "PERSON" not in text and "UNKNOWN SPEAKER" not in text and "[" not in text

    both = services.render_transcript(dictation, "txt", {"mode": "original_and_english"}).decode("utf-8-sig")
    assert f"{HINDI}\r\n(English) Please send the report by Friday." in both


def test_dictation_docx_and_pdf(dictation):
    from docx import Document

    data = services.render_transcript(dictation, "docx", {"mode": "english"})
    paragraphs = [p.text for p in Document(io.BytesIO(data)).paragraphs]
    assert paragraphs[0] == "DICTATION: Dictation 17 Dec"
    assert "Dear team, the review is on Monday." in paragraphs
    assert "Please send the report by Friday." in paragraphs
    assert not any("PERSON" in p for p in paragraphs)

    pdf = services.render_transcript(dictation, "pdf", {"mode": "original_and_english"})
    assert pdf.startswith(b"%PDF") and b"NotoSansDevanagari" in pdf
