import io
import json
import shutil
import subprocess
import zipfile
from datetime import UTC, datetime, timedelta

import pytest
from django.urls import reverse

from apps.core.models import AuditLog
from apps.exports import document, services
from apps.exports.models import ExportStatus, MeetingExport
from apps.meetings.models import AudioStatus, Meeting, ProcessingStatus, RecordingStatus
from apps.recordings import storage
from apps.recordings.models import AudioChunk, RecordingTake
from apps.speakers.models import Speaker
from apps.transcription.models import TranscriptSegment

pytestmark = [
    pytest.mark.django_db(transaction=True),
    pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg not installed"),
]

START = datetime(2026, 12, 10, 4, 35, 0, tzinfo=UTC)  # 10:05:00 in India
HINDI = "हमें इस महीने के अंत तक सॉफ्टवेयर का काम पूरा करना है।"


def tone(path, seconds, fmt):
    path.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        ["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"sine=frequency=300:duration={seconds}", "-ac", "1"]
        + (["-c:a", "libopus", "-f", "webm"] if fmt == "webm" else [])
        + [str(path)],
        check=True,
    )


@pytest.fixture
def owner(make_user):
    return make_user("owner")


@pytest.fixture
def meeting(owner, settings, tmp_path):
    """Two takes: 0-20 s, then (after a 60 s pause) 20-30 s of the meeting timeline."""
    settings.RECORDINGS_ROOT = tmp_path / "rec"
    settings.EXPORTS_ROOT = tmp_path / "exports"
    settings.TIME_ZONE = "Asia/Kolkata"
    m = Meeting.objects.create(
        meeting_title="Monthly Software Review",
        description="Sprint planning",
        meeting_date=START,
        created_by=owner,
        recording_consent=True,
        recording_status=RecordingStatus.STOPPED,
        audio_status=AudioStatus.READY,
        processing_status=ProcessingStatus.COMPLETED,
        start_time=START,
        end_time=START + timedelta(seconds=90),
        audio_duration=30.0,
    )
    m.audio_file = storage.final_audio_path(m)
    tone(storage.absolute(m.audio_file), 30, "wav")
    takes = []
    for index, (start, duration, final) in enumerate([(0.0, 20.0, 0.0), (20.0, 10.0, 20.0)], start=1):
        take = RecordingTake.objects.create(
            meeting=m,
            index=index,
            mime_type="audio/webm",
            stream_file=storage.take_stream_path(m, index, "audio/webm"),
            start_offset=start,
            duration=duration,
            final_offset=final,
            next_sequence=1,
        )
        tone(storage.absolute(take.stream_file), duration, "webm")
        takes.append(take)
    # Chunk end times as the browser saw them: take 2 began after a 60 s pause.
    for take, ends, wall in [(takes[0], [10, 20], 0), (takes[1], [25, 30], 60)]:
        for seq, end in enumerate(ends):
            AudioChunk.objects.create(
                meeting=m,
                take=take,
                chunk_sequence=seq,
                audio_file="x",
                start_timestamp=end - 5,
                end_timestamp=end,
                recorded_at=START + timedelta(seconds=end + wall),
                size_bytes=1,
                sha256="x",
            )
    m.save()
    chairman = Speaker.objects.create(meeting=m, speaker_code=1, speaker_name="Chairman")
    p2 = Speaker.objects.create(meeting=m, speaker_code=2)
    rows = [
        (chairman, 1.0, "en", "Good morning everyone.", "Good morning everyone."),
        (chairman, 4.0, "en", "Let us begin.", "Let us begin."),
        (p2, 12.0, "hi", HINDI, "We need to complete the software work by the end of this month."),
        (chairman, 22.0, "en", "Agreed. Please finish testing by Friday.", "Agreed. Please finish testing by Friday."),
    ]
    for speaker, start, lang, original, english in rows:
        TranscriptSegment.objects.create(
            meeting=m,
            take=takes[0] if start < 20 else takes[1],
            speaker=speaker,
            start_timestamp=start,
            end_timestamp=start + 2.5,
            original_language=lang,
            original_text=original,
            english_text=english,
            is_final=True,
        )
    return m


# ---------------------------------------------------------------------------
# The document model


def test_document_turns_clock_times_and_audio_positions(meeting):
    doc = document.build(meeting, timestamps="clock", tz="Asia/Kolkata")
    assert [t.speaker.heading for t in doc.turns] == ["PERSON 1 (Chairman)", "PERSON 2", "PERSON 1 (Chairman)"]
    assert [len(t.lines) for t in doc.turns] == [2, 1, 1]  # chronological, not grouped by speaker
    lines = doc.lines
    assert doc.stamp(lines[0]) == "10:05:01"
    # The last line was spoken after the 60 s pause: wall clock 10:06:22, not 10:05:22.
    assert doc.stamp(lines[3]) == "10:06:22"
    assert lines[3].audio_start == pytest.approx(22.0)
    assert document.build(meeting, timestamps="elapsed").stamp(lines[3]) == "00:00:22"
    chairman = doc.speakers[0]
    assert (chairman.turns, chairman.segments, round(chairman.seconds, 1)) == (2, 3, 7.5)
    assert doc.date_text == "10 December 2026" and doc.duration_text == "00:00:30"


# ---------------------------------------------------------------------------
# Formats


def test_txt(meeting):
    text = services.render_transcript(meeting, "txt", {"mode": "original_and_english", "tz": "Asia/Kolkata"})
    text = text.decode("utf-8-sig")
    assert text.startswith("MEETING TITLE: Monthly Software Review\r\nDATE: 10 December 2026")
    assert "PERSON 1 (Chairman)\r\n[10:05:01]\r\nGood morning everyone." in text
    assert f"PERSON 2\r\n[10:05:12]\r\n{HINDI}\r\n(English) We need to complete" in text
    english_only = services.render_transcript(meeting, "txt", {"mode": "english"}).decode("utf-8-sig")
    assert HINDI not in english_only and "We need to complete" in english_only


def test_srt_is_timed_against_the_recording(meeting):
    srt = services.render_transcript(meeting, "srt", {"mode": "english"}).decode()
    cues = srt.strip().split("\n\n")
    assert len(cues) == 4
    assert cues[0].splitlines()[:3] == ["1", "00:00:01,000 --> 00:00:03,500", "Chairman: Good morning everyone."]
    assert cues[2].splitlines()[2].startswith("Person 2: We need to complete")


def test_json(meeting):
    data = json.loads(services.render_transcript(meeting, "json", {"mode": "english", "tz": "Asia/Kolkata"}))
    assert data["meeting"]["title"] == "Monthly Software Review"
    assert [s["label"] for s in data["speakers"]] == ["PERSON 1", "PERSON 2"]
    assert len(data["turns"]) == 3 and len(data["segments"]) == 4
    seg = data["segments"][2]
    assert seg["original_text"] == HINDI and seg["language"] == "hi"
    assert seg["clock_time"].startswith("2026-12-10T10:05:12+05:30")


def test_docx(meeting):
    from docx import Document

    data = services.render_transcript(meeting, "docx", {"mode": "original_and_english"})
    text = "\n".join(p.text for p in Document(io.BytesIO(data)).paragraphs)
    assert "MEETING TITLE: Monthly Software Review" in text
    assert "PERSON 2" in text and HINDI in text and "[10:05:12]" in text


def test_pdf_embeds_fonts_for_hindi(meeting):
    data = services.render_transcript(meeting, "pdf", {"mode": "original_and_english"})
    assert data.startswith(b"%PDF")
    assert b"NotoSansDevanagari" in data and b"NotoSans" in data


# ---------------------------------------------------------------------------
# API and downloads


def create(client, meeting, **body):
    return client.post(reverse("meeting-exports", args=[meeting.meeting_id]), body, format="json")


def test_export_and_download(auth_api, owner, meeting, api):
    client = auth_api(owner)
    res = create(client, meeting, file_type="pdf", mode="english", tz="Asia/Kolkata")
    assert res.status_code in (200, 202), res.content
    export = MeetingExport.objects.get(pk=res.data["id"])
    assert export.status == ExportStatus.READY  # eager Celery in tests
    res = client.get(reverse("meeting-export", args=[meeting.meeting_id, export.pk]))
    url = res.data["download_url"]
    assert res.data["file_name"] == "Monthly Software Review - 2026-12-10.pdf"

    download = api.get(url)  # no login header needed: the link is signed
    assert download.status_code == 200
    assert b"".join(download.streaming_content).startswith(b"%PDF")
    assert "attachment" in download["Content-Disposition"]
    assert download["Content-Type"] == "application/pdf"
    log = AuditLog.objects.get(action="export.download")
    assert log.user == owner and log.metadata["file_type"] == "pdf"

    # Unchanged meeting: the same file is reused.
    assert create(client, meeting, file_type="pdf", mode="english", tz="Asia/Kolkata").data["id"] == export.pk
    # A renamed speaker makes a new file and removes the out-of-date one.
    Speaker.objects.filter(meeting=meeting, speaker_code=2).update(speaker_name="Team lead")
    newer = create(client, meeting, file_type="pdf", mode="english", tz="Asia/Kolkata").data["id"]
    assert newer != export.pk
    assert not MeetingExport.objects.filter(pk=export.pk).exists()
    assert not services.export_absolute(export.file_path).exists()


def test_download_permissions_and_expiry(auth_api, owner, meeting, make_user, api, settings):
    viewer = make_user("viewer")
    meeting.shared_with.add(viewer)
    res = create(auth_api(viewer), meeting, file_type="txt")
    assert res.status_code in (200, 202)
    url = (
        auth_api(viewer).get(reverse("meeting-export", args=[meeting.meeting_id, res.data["id"]])).data["download_url"]
    )
    assert api.get(url).status_code == 200
    meeting.shared_with.remove(viewer)  # access withdrawn: the link stops working
    assert api.get(url).status_code == 404
    stranger = make_user("stranger")
    assert create(auth_api(stranger), meeting, file_type="txt").status_code == 404
    assert api.get(url.replace("/downloads/", "/downloads/x")).status_code == 404

    settings.EXPORT_LINK_SECONDS = -1
    owner_url = (
        auth_api(owner).get(reverse("meeting-export", args=[meeting.meeting_id, res.data["id"]])).data["download_url"]
    )
    assert api.get(owner_url).status_code == 404


def test_audio_exports(auth_api, owner, meeting, api):
    client = auth_api(owner)
    wav = create(client, meeting, file_type="wav")
    assert wav.status_code == 200 and wav.data["file_name"].endswith(".wav")
    export = MeetingExport.objects.get(pk=wav.data["id"])
    assert export.in_recordings and export.file_path == meeting.audio_file  # served in place, not copied

    mp3 = MeetingExport.objects.get(pk=create(client, meeting, file_type="mp3").data["id"])
    assert mp3.status == ExportStatus.READY and services.file_absolute(mp3).read_bytes()[:3] in (b"ID3", b"\xff\xfb")

    original = MeetingExport.objects.get(pk=create(client, meeting, file_type="original").data["id"])
    assert original.file_name.endswith("(original recording).zip")  # two takes
    with zipfile.ZipFile(services.file_absolute(original)) as archive:
        assert sorted(archive.namelist()) == ["README.txt", "take_001.webm", "take_002.webm"]


def test_single_take_original_is_served_as_recorded(auth_api, owner, meeting):
    RecordingTake.objects.filter(meeting=meeting, index=2).update(next_sequence=0)
    res = create(auth_api(owner), meeting, file_type="original")
    assert res.status_code == 200 and res.data["file_name"].endswith("(original recording).webm")


def test_refuses_what_does_not_exist_yet(auth_api, owner, meeting):
    Meeting.objects.filter(pk=meeting.pk).update(audio_status=AudioStatus.RECEIVING)
    res = create(auth_api(owner), meeting, file_type="mp3")
    assert res.status_code == 400 and "not available" in str(res.data)
    meeting.segments.all().delete()
    assert create(auth_api(owner), meeting, file_type="pdf").status_code == 400
    assert create(auth_api(owner), meeting, file_type="exe").status_code == 400


def test_build_failure_is_reported(auth_api, owner, meeting, monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("disk full")

    monkeypatch.setattr(services, "render_transcript", boom)
    res = create(auth_api(owner), meeting, file_type="docx")
    export = MeetingExport.objects.get(pk=res.data["id"])
    assert export.status == ExportStatus.FAILED and "disk full" in export.error


def test_long_srt_lines_become_two_line_cues(meeting):
    long_text = " ".join(["Please review the release notes carefully."] * 6)
    TranscriptSegment.objects.filter(meeting=meeting, start_timestamp=22.0).update(
        original_text=long_text, english_text=long_text
    )
    cues = services.render_transcript(meeting, "srt", {"mode": "english"}).decode().strip().split("\n\n")
    tail = [c.splitlines() for c in cues[3:]]
    assert len(tail) > 1 and all(len(c) <= 4 for c in tail)  # number, time, at most 2 text lines
    assert tail[0][2].startswith("Chairman: Please review")
    assert tail[0][1].startswith("00:00:22,000 --> ") and tail[-1][1].endswith(" --> 00:00:24,500")
