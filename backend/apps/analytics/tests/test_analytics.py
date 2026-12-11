from datetime import UTC, datetime

import pytest

from apps.meetings.models import Meeting
from apps.speakers.models import Speaker
from apps.transcription.models import TranscriptSegment

pytestmark = pytest.mark.django_db


def meeting(owner, title, seconds, turns):
    """turns: [(speaker_code, start, end), ...] in time order."""
    m = Meeting.objects.create(
        meeting_title=title,
        meeting_date=datetime(2026, 12, 10, 5, 0, tzinfo=UTC),
        created_by=owner,
        recording_consent=True,
        audio_duration=seconds,
    )
    speakers = {}
    for code, start, end in turns:
        if code not in speakers:
            speakers[code] = Speaker.objects.create(meeting=m, speaker_code=code, segment_count=1)
        TranscriptSegment.objects.create(
            meeting=m, speaker=speakers[code], start_timestamp=start, end_timestamp=end, original_text="x"
        )
    return m


def test_overview_counts_only_visible_meetings(auth_api, make_user):
    alice, bob = make_user("alice"), make_user("bob")
    # Person 1 speaks twice in a row (one turn), then 2, then 1 again: 3 turns.
    meeting(alice, "Review", 100.0, [(1, 0, 10), (1, 11, 20), (2, 21, 41), (1, 42, 52)])
    meeting(bob, "Private", 3600.0, [(1, 0, 30)])

    data = auth_api(alice).get("/api/analytics/").data
    assert data["totals"]["meetings"] == 1
    assert data["totals"]["recording_hours"] == round(100 / 3600, 2)
    assert data["totals"]["speakers_detected"] == 2
    assert data["totals"]["speaking_turns"] == 3
    assert data["totals"]["average_turn_seconds"] == round(49 / 3, 1)
    assert data["meetings"][0]["turns"] == 3 and data["meetings"][0]["speakers"] == 2
    assert data["by_month"] == [{"month": "2026-12", "meetings": 1, "recording_hours": 0.03}]


def test_admin_sees_everything(auth_api, make_user, admin_user):
    meeting(make_user("alice"), "A", 60.0, [(1, 0, 5)])
    meeting(make_user("bob"), "B", 60.0, [(1, 0, 5), (2, 6, 9)])
    assert auth_api(admin_user).get("/api/analytics/").data["totals"]["speaking_turns"] == 3


def test_meeting_speaker_statistics(auth_api, make_user):
    alice = make_user("alice")
    m = meeting(alice, "Review", 100.0, [(1, 0, 10), (1, 11, 20), (2, 21, 41), (1, 42, 52)])
    Speaker.objects.filter(meeting=m, speaker_code=2).update(speaker_name="Chairman")
    data = auth_api(alice).get(f"/api/analytics/meetings/{m.meeting_id}/").data
    one, two = data["speakers"]
    assert one["label"] == "Person 1" and one["speaking_seconds"] == 29.0 and one["turns"] == 2
    assert one["share_of_meeting"] == 29.0 and one["average_turn_seconds"] == 14.5
    assert one["longest_turn_seconds"] == 20.0
    assert two["display_name"] == "Chairman" and two["share_of_speech"] == round(100 * 20 / 49, 1)
    assert data["silence_share"] == 51.0
    assert auth_api(make_user("bob")).get(f"/api/analytics/meetings/{m.meeting_id}/").status_code == 404
