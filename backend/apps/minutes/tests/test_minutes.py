import io
from datetime import UTC, date, datetime, time, timedelta

import pytest
from django.urls import reverse

from apps.meetings.models import Meeting, ProcessingStatus, RecordingStatus
from apps.minutes import dates, llm, rules, services
from apps.minutes.models import MeetingMinutes, MinutesItem, MinutesMethod, MinutesStatus
from apps.speakers.models import Speaker
from apps.transcription.models import TranscriptSegment

START = datetime(2026, 12, 17, 4, 30, 0, tzinfo=UTC)  # Thursday, 10:00 in India

LINES = [
    (1, 0.0, "Good morning everyone, thanks for joining."),
    (2, 5.0, "The billing module is complete and passed all test cases yesterday."),
    (1, 12.0, "Priya, can you prepare the release notes by Friday?"),
    (2, 18.0, "Sure, I will send them by Friday evening."),
    (3, 25.0, "I can do the server upgrade tomorrow at 5 pm."),
]


@pytest.fixture(autouse=True)
def india(settings):
    settings.TIME_ZONE = "Asia/Kolkata"


@pytest.fixture
def owner(make_user):
    return make_user("owner")


@pytest.fixture
def meeting(owner):
    m = Meeting.objects.create(
        meeting_title="Release review",
        meeting_date=START,
        created_by=owner,
        recording_consent=True,
        recording_status=RecordingStatus.STOPPED,
        processing_status=ProcessingStatus.COMPLETED,
        start_time=START,
        end_time=START + timedelta(minutes=1),
        audio_duration=30.0,
        refined_at=START + timedelta(minutes=2),
    )
    speakers = {
        1: Speaker.objects.create(meeting=m, speaker_code=1, speaker_name="Anil"),
        2: Speaker.objects.create(meeting=m, speaker_code=2, speaker_name="Priya"),
        3: Speaker.objects.create(meeting=m, speaker_code=3),
    }
    for code, start, text in LINES:
        TranscriptSegment.objects.create(
            meeting=m,
            speaker=speakers[code],
            start_timestamp=start,
            end_timestamp=start + 4,
            original_language="en",
            original_text=text,
            english_text=text,
            is_final=True,
        )
    return m


FAKE_ANSWER = (
    '[{"line": 3, "category": "action", "point": "Priya will prepare the release notes.", '
    '"person": "Priya", "due": "by Friday"},\n'
    '{"line": 4, "category": "action", "point": "Priya will prepare the release notes", '
    '"person": "Priya", "due": ""},\n'
    '{"line": 2, "category": "info", "point": "The billing module is complete.", "person": "", "due": ""},\n'
    '{"line": 5, "category": "action", "point": "Person 3 will upgrade the server.", "person": "Person 3", '
    '"due": "tomorrow 5 pm"}'  # cut off: no closing bracket
)


@pytest.fixture
def fake_model(monkeypatch, settings):
    """The model is 'installed' and answers FAKE_ANSWER; records the prompts it was given."""
    prompts = []
    monkeypatch.setattr(llm, "is_installed", lambda name=None: True)

    def generate(prompt, max_new_tokens):
        prompts.append(prompt)
        return FAKE_ANSWER[len(llm.ANSWER_START) :]

    monkeypatch.setattr(llm, "generate", generate)
    return prompts


# ---------------------------------------------------------------------------
# Pieces


@pytest.mark.parametrize(
    "text, expected",
    [
        ("by Friday", (date(2026, 12, 18), None)),
        ("tomorrow 5 pm", (date(2026, 12, 18), time(17, 0))),
        ("next Monday", (date(2026, 12, 21), None)),
        ("Thursday", (date(2026, 12, 24), None)),  # said on a Thursday: next week
        ("20th December", (date(2026, 12, 20), None)),
        ("by 15 Jan", (date(2027, 1, 15), None)),
        ("December 5", (date(2027, 12, 5), None)),  # already past: next year
        ("20/12/2026", (date(2026, 12, 20), None)),
        ("2026-12-31 at 10:30 am", (date(2026, 12, 31), time(10, 30))),
        ("end of the month", (date(2026, 12, 31), None)),
        ("in two weeks", (date(2026, 12, 31), None)),
        ("EOD", (date(2026, 12, 17), time(18, 0))),
        ("by 3:30 pm", (date(2026, 12, 17), time(15, 30))),
    ],
)
def test_parse_deadline(text, expected):
    deadline = dates.parse_deadline(text, date(2026, 12, 17))
    assert (deadline.day, deadline.at) == expected


@pytest.mark.parametrize("text", ["", "soon", "when possible", "we sat down"])
def test_parse_deadline_none(text):
    assert dates.parse_deadline(text, date(2026, 12, 17)) is None


def test_parse_answer_tolerates_broken_json():
    points = llm.parse_answer(FAKE_ANSWER)
    assert [p.line for p in points] == [3, 4, 2, 5]
    assert points[0].category == "action" and points[2].category == "info"
    assert llm.parse_answer("```json\n[]\n```") == []
    assert llm.parse_answer('{"points": [{"line": "L7", "type": "Action Point", "content": "x", "owner": null}]}')[
        0
    ] == llm.RawPoint(line=7, category="action", point="x", person="", due="")


def test_rules_find_actions_and_info():
    points = rules.extract(
        [
            (1, "Person 1 (Anil)", "Good morning everyone. Priya, can you prepare the release notes by Friday?"),
            (2, "Person 2 (Priya)", "The budget of 45 lakh was approved for next quarter. Okay."),
        ]
    )
    assert [(p.category, p.person, p.due) for p in points] == [
        ("action", "Priya", "by Friday"),
        ("info", "Person 2 (Priya)", ""),
    ]


def test_chunks_overlap_and_cover_everything():
    units = [services.Unit(i, "Person 1", "word " * 50, float(i), None) for i in range(1, 11)]
    parts = services.chunks(units, max_words=200, overlap=1)
    assert [u.number for u in parts[0]] == [1, 2, 3, 4]
    assert parts[1][0].number == 4  # last line of the previous part, as context
    assert parts[-1][-1].number == 10


# ---------------------------------------------------------------------------
# Generating


@pytest.mark.django_db
def test_generate_with_model(meeting, owner, fake_model):
    minutes = MeetingMinutes.objects.create(meeting=meeting, requested_by=owner)
    services.generate(minutes)
    minutes.refresh_from_db()
    assert minutes.status == MinutesStatus.READY and minutes.method == MinutesMethod.AI
    assert "[L3] Person 1 (Anil): Priya, can you prepare" in fake_model[0]
    items = list(minutes.items.all())
    # The repeated release-notes point is merged; rows follow the meeting order.
    assert [(i.position, i.category, i.person) for i in items] == [
        (1, "info", "Priya"),
        (2, "action", "Priya"),
        (3, "action", "Person 3"),
    ]
    info, notes, server = items
    assert info.raised_at == START + timedelta(seconds=5) and info.due_at is None
    assert notes.due_text == "by Friday" and not notes.due_has_time
    tz = services.document.zone("Asia/Kolkata")
    assert notes.due_at.astimezone(tz).isoformat() == "2026-12-18T00:00:00+05:30"
    assert server.due_at.astimezone(tz).isoformat() == "2026-12-18T17:00:00+05:30" and server.due_has_time
    assert services.when_text(server, tz) == "Due: 18 Dec 2026, 5:00 PM"
    assert services.when_text(info, tz) == "17 Dec 2026, 10:00 AM"


@pytest.mark.django_db
def test_generate_without_model_uses_rules(meeting, owner, settings):
    settings.MINUTES_AI_ENABLED = False
    minutes = MeetingMinutes.objects.create(meeting=meeting, requested_by=owner)
    services.generate(minutes)
    assert minutes.method == MinutesMethod.RULES
    assert ("action", "Priya") in [(i.category, i.person) for i in minutes.items.all()]


# ---------------------------------------------------------------------------
# API


def url(meeting, *parts):
    if not parts:
        return reverse("meeting-minutes", args=[meeting.meeting_id])
    if parts[0] == "items" and len(parts) == 1:
        return reverse("meeting-minutes-items", args=[meeting.meeting_id])
    return reverse("meeting-minutes-item", args=[meeting.meeting_id, parts[1]])


@pytest.mark.django_db(transaction=True)
def test_generate_edit_and_download(meeting, owner, auth_api, fake_model, settings, tmp_path):
    settings.EXPORTS_ROOT = tmp_path / "exports"
    client = auth_api(owner)
    assert client.get(url(meeting)).json()["status"] == "none"

    r = client.post(url(meeting))  # Celery runs eagerly in tests
    assert r.status_code == 202
    data = client.get(url(meeting)).json()
    assert data["status"] == "ready" and data["counts"] == {"action": 2, "info": 1}
    assert data["transcript_changed"] is False
    first, second = data["items"][0], data["items"][1]

    r = client.patch(url(meeting, "items", second["id"]), {"person": "Priya Sharma", "due_at": None}, format="json")
    assert r.status_code == 200
    assert r.json()["person"] == "Priya Sharma" and r.json()["due_text"] == "" and r.json()["is_manually_edited"]
    r = client.post(
        url(meeting, "items"),
        {
            "category": "action",
            "content": "Book the review room.",
            "person": "Anil",
            "due_at": "2026-12-19T11:00:00+05:30",
            "due_has_time": True,
        },
        format="json",
    )
    assert r.status_code == 201 and r.json()["position"] == 4
    assert client.delete(url(meeting, "items", first["id"])).status_code == 204
    data = client.get(url(meeting)).json()
    assert [i["position"] for i in data["items"]] == [1, 2, 3]

    # Excel
    r = client.post(reverse("meeting-exports", args=[meeting.meeting_id]), {"file_type": "mom_xlsx"}, format="json")
    assert r.status_code in (200, 202)
    export = client.get(reverse("meeting-export", args=[meeting.meeting_id, r.json()["id"]])).json()
    assert export["status"] == "ready" and export["file_name"] == "Release review - 2026-12-17 - MoM.xlsx"
    body = b"".join(client.get(export["download_url"]).streaming_content)
    from openpyxl import load_workbook

    ws = load_workbook(io.BytesIO(body)).active
    rows = list(ws.iter_rows(values_only=True))
    header = rows.index(("S.No", "Content", "Category", "Person", "Date & Time"))
    table = rows[header + 1 :]
    assert [r[0] for r in table] == [1, 2, 3]
    assert table[0][1:4] == ("Priya will prepare the release notes.", "Action Point", "Priya Sharma")
    assert table[0][4] == "17 Dec 2026, 10:00 AM"  # deadline removed: when it was raised
    assert table[2][2:] == ("Action Point", "Anil", "Due: 19 Dec 2026, 11:00 AM")

    # Word
    r = client.post(reverse("meeting-exports", args=[meeting.meeting_id]), {"file_type": "mom_docx"}, format="json")
    export = client.get(reverse("meeting-export", args=[meeting.meeting_id, r.json()["id"]])).json()
    body = b"".join(client.get(export["download_url"]).streaming_content)
    from docx import Document

    table = Document(io.BytesIO(body)).tables[0]
    assert [c.text for c in table.rows[0].cells] == ["S.No", "Content", "Category", "Person", "Date & Time"]
    assert [c.text for c in table.rows[3].cells] == [
        "3",
        "Book the review room.",
        "Action Point",
        "Anil",
        "Due: 19 Dec 2026, 11:00 AM",
    ]

    # The transcript changes afterwards: the page says the minutes are out of date.
    TranscriptSegment.objects.filter(meeting=meeting).first().save()
    assert client.get(url(meeting)).json()["transcript_changed"] is True


@pytest.mark.django_db
def test_generate_needs_completed_transcript(meeting, owner, auth_api):
    Meeting.objects.filter(pk=meeting.pk).update(processing_status=ProcessingStatus.POST_PROCESSING)
    client = auth_api(owner)
    data = client.get(url(meeting)).json()
    assert data["can_generate"] is False and "refined" in data["blocker"]
    r = client.post(url(meeting))
    assert r.status_code == 400 and "refined completely" in r.json()["detail"]
    r = client.post(reverse("meeting-exports", args=[meeting.meeting_id]), {"file_type": "mom_xlsx"}, format="json")
    assert r.status_code == 400 and "Generate the Minutes" in r.json()["detail"]


@pytest.mark.django_db
def test_viewers_can_read_but_not_change(meeting, make_user, auth_api):
    viewer = make_user("viewer")
    meeting.shared_with.add(viewer)
    minutes = MeetingMinutes.objects.create(meeting=meeting, status=MinutesStatus.READY)
    item = MinutesItem.objects.create(minutes=minutes, category="info", content="x", position=1)
    client = auth_api(viewer)
    assert client.get(url(meeting)).json()["items"][0]["content"] == "x"
    assert client.post(url(meeting)).status_code == 403
    assert client.patch(url(meeting, "items", item.pk), {"content": "y"}, format="json").status_code == 403
    assert client.delete(url(meeting, "items", item.pk)).status_code == 403
    assert auth_api(make_user("stranger")).get(url(meeting)).status_code == 404


@pytest.mark.django_db
def test_interrupted_run_can_be_restarted(meeting, owner, auth_api, monkeypatch):
    queued = []
    monkeypatch.setattr("apps.minutes.tasks.generate_minutes_task.delay", lambda pk: queued.append(pk))
    MeetingMinutes.objects.create(
        meeting=meeting,
        status=MinutesStatus.GENERATING,
        lock_until=START,  # long expired
    )
    client = auth_api(owner)
    data = client.get(url(meeting)).json()
    assert data["status"] == "failed" and "interrupted" in data["error"]
    with django_capture_on_commit():
        assert client.post(url(meeting)).status_code == 202
    assert len(queued) == 1


def django_capture_on_commit():
    from django.test import TestCase

    return TestCase.captureOnCommitCallbacks(execute=True)
