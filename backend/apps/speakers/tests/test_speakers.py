import pytest

from apps.meetings.models import Meeting
from apps.speakers import services
from apps.speakers.diarize import LocalVoice
from apps.speakers.models import Speaker
from apps.transcription.models import TranscriptSegment

from .fakes import voice_vector

pytestmark = pytest.mark.django_db


@pytest.fixture
def meeting(make_user):
    return Meeting.objects.create(
        meeting_title="Review", meeting_date="2026-12-10T10:00:00Z", created_by=make_user("owner")
    )


def assign(meeting, *voices, seconds=3.0):
    mapping, _ = services.assign_speakers(
        meeting, [LocalVoice(i, voice_vector(v), seconds) for i, v in enumerate(voices)]
    )
    return [mapping[i].speaker_code for i in range(len(voices))]


def segment(meeting, speaker, start, length=2.0, text="hello"):
    return TranscriptSegment.objects.create(
        meeting=meeting,
        speaker=speaker,
        start_timestamp=start,
        end_timestamp=start + length,
        original_language="en",
        original_text=text,
        english_text=text,
    )


def test_speaker_ids_stay_consistent_across_utterances(meeting):
    assert assign(meeting, 0) == [1]  # first voice: Person 1
    assert assign(meeting, 1) == [2]  # a new voice: Person 2
    assert assign(meeting, 0) == [1]  # Person 1 again, not a third speaker
    assert assign(meeting, 1, 2) == [2, 3]  # two voices in one utterance
    assert Speaker.objects.filter(meeting=meeting).count() == 3
    assert Speaker.objects.get(meeting=meeting, speaker_code=1).voice_profile_seconds == pytest.approx(6.0)


def test_max_speakers_from_meeting(meeting):
    meeting.max_speakers = 2
    meeting.save()
    assign(meeting, 0)
    assign(meeting, 1)
    assert assign(meeting, 2)[0] in (1, 2)
    assert Speaker.objects.filter(meeting=meeting).count() == 2


def test_stats_and_turns(meeting):
    assign(meeting, 0)
    assign(meeting, 1)
    p1, p2 = Speaker.objects.filter(meeting=meeting).order_by("speaker_code")
    segment(meeting, p1, 0)
    segment(meeting, p1, 2)  # same turn continues
    segment(meeting, p2, 5, 3.0)
    segment(meeting, p1, 9)
    services.refresh_stats(meeting)
    p1.refresh_from_db()
    assert p1.segment_count == 3 and p1.total_speaking_duration == pytest.approx(6.0)
    assert services.turn_counts(meeting) == {p1.pk: 2, p2.pk: 1}


def test_merge_moves_segments_and_keeps_names(meeting):
    assign(meeting, 0)
    assign(meeting, 1)
    p1, p2 = Speaker.objects.filter(meeting=meeting).order_by("speaker_code")
    p2.speaker_name = "Chairman"
    p2.save()
    segment(meeting, p1, 0)
    segment(meeting, p2, 3)
    target = services.merge_speakers(meeting, p2, p1)
    assert target.speaker_name == "Chairman"
    assert not Speaker.objects.filter(pk=p2.pk).exists()
    assert set(meeting.segments.values_list("speaker_id", flat=True)) == {p1.pk}
    assert target.segment_count == 2
    # The merged profile now matches both voices, so neither creates a new speaker.
    assert assign(meeting, 1) == [1]


def test_duplicates_are_merged_unless_both_named(meeting):
    assign(meeting, 0)
    assign(meeting, 1)
    p1, p2 = Speaker.objects.filter(meeting=meeting).order_by("speaker_code")
    p2.set_profile(p1.get_profile(), 3.0)  # same voice detected twice
    p2.save()
    p1.speaker_name, p2.speaker_name = "A", "B"
    p1.save()
    p2.save()
    assert services.merge_duplicates(meeting) == []
    Speaker.objects.filter(pk=p2.pk).update(speaker_name="")
    assert services.merge_duplicates(meeting) == [(p2.pk, p1.pk)]


@pytest.fixture
def two_speakers(meeting):
    assign(meeting, 0)
    assign(meeting, 1)
    p1, p2 = Speaker.objects.filter(meeting=meeting).order_by("speaker_code")
    segment(meeting, p1, 0)
    segment(meeting, p2, 3)
    segment(meeting, p1, 6)
    services.refresh_stats(meeting)
    return meeting, p1, p2


def test_list_and_rename_api(two_speakers, auth_api, make_user):
    meeting, p1, _ = two_speakers
    owner = auth_api(meeting.created_by)
    url = f"/api/meetings/{meeting.meeting_id}/speakers/"
    res = owner.get(url)
    assert res.status_code == 200
    assert [(s["label"], s["turn_count"], s["segment_count"]) for s in res.data] == [
        ("Person 1", 2, 2),
        ("Person 2", 1, 1),
    ]
    res = owner.patch(f"{url}{p1.pk}/", {"speaker_name": "  Chairman "}, format="json")
    assert res.status_code == 200 and res.data["display_name"] == "Chairman"
    assert res.data["label"] == "Person 1"

    viewer = make_user("viewer")
    meeting.shared_with.add(viewer)
    assert auth_api(viewer).get(url).status_code == 200
    assert auth_api(viewer).patch(f"{url}{p1.pk}/", {"speaker_name": "x"}, format="json").status_code == 403
    assert auth_api(make_user("stranger")).get(url).status_code == 404


def test_merge_api(two_speakers, auth_api):
    meeting, p1, p2 = two_speakers
    client = auth_api(meeting.created_by)
    url = f"/api/meetings/{meeting.meeting_id}/speakers/merge/"
    assert client.post(url, {"source": p1.pk, "target": p1.pk}, format="json").status_code == 400
    res = client.post(url, {"source": p2.pk, "target": p1.pk}, format="json")
    assert res.status_code == 200
    assert [s["segment_count"] for s in res.data] == [3]


def test_reassign_segment_api(two_speakers, auth_api):
    meeting, p1, p2 = two_speakers
    client = auth_api(meeting.created_by)
    seg = meeting.segments.order_by("start_timestamp").last()
    url = f"/api/meetings/{meeting.meeting_id}/transcript/{seg.pk}/speaker/"
    res = client.patch(url, {"speaker": p2.pk}, format="json")
    assert res.status_code == 200 and res.data["speaker_id"] == p2.pk and res.data["speaker_is_manual"]
    res = client.patch(url, {"new_speaker": True}, format="json")
    assert res.status_code == 200
    new = Speaker.objects.get(pk=res.data["speaker_id"])
    assert new.speaker_code == 3 and new.segment_count == 1
    assert client.patch(url, {}, format="json").status_code == 400
