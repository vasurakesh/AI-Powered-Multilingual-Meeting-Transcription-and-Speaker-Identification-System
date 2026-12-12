import pytest

from apps.meetings.models import Meeting

pytestmark = pytest.mark.django_db

PAYLOAD = {
    "meeting_title": "Monthly Software Development Review",
    "description": "Phase review",
    "meeting_date": "2026-12-10T10:00:00+05:30",
    "expected_participants": 6,
    "recording_consent": True,
}


def create(client, **overrides):
    return client.post("/api/meetings/", {**PAYLOAD, **overrides}, format="json")


def test_create_meeting_assigns_owner_and_unique_id(auth_api, make_user):
    alice = make_user("alice")
    res = create(auth_api(alice))
    assert res.status_code == 201, res.data
    assert res.data["created_by"] == "alice"
    assert res.data["max_speakers"] == 10
    assert res.data["recording_status"] == "not_started"
    assert res.data["can_edit"] is True
    other = create(auth_api(alice))
    assert other.data["meeting_id"] != res.data["meeting_id"]


def test_max_speakers_limit(auth_api, make_user):
    assert create(auth_api(make_user("alice")), max_speakers=50).status_code == 400


def test_users_only_see_own_or_shared_meetings(auth_api, make_user):
    alice, bob, carol = make_user("alice"), make_user("bob"), make_user("carol")
    mid = create(auth_api(alice), shared_with=["bob"]).data["meeting_id"]

    assert auth_api(bob).get(f"/api/meetings/{mid}/").status_code == 200
    assert auth_api(carol).get(f"/api/meetings/{mid}/").status_code == 404
    assert auth_api(carol).get("/api/meetings/").data["count"] == 0
    assert auth_api(bob).get("/api/meetings/").data["count"] == 1


def test_shared_user_cannot_edit_or_delete(auth_api, make_user):
    alice, bob = make_user("alice"), make_user("bob")
    mid = create(auth_api(alice), shared_with=["bob"]).data["meeting_id"]
    bob_client = auth_api(bob)
    assert bob_client.get(f"/api/meetings/{mid}/").data["can_edit"] is False
    assert bob_client.patch(f"/api/meetings/{mid}/", {"meeting_title": "x"}, format="json").status_code == 403
    assert bob_client.delete(f"/api/meetings/{mid}/").status_code == 403


def test_admin_sees_and_edits_all(auth_api, make_user, admin_user):
    mid = create(auth_api(make_user("alice"))).data["meeting_id"]
    admin = auth_api(admin_user)
    assert admin.get("/api/meetings/").data["count"] == 1
    assert admin.patch(f"/api/meetings/{mid}/", {"meeting_title": "Renamed"}, format="json").status_code == 200
    assert Meeting.objects.get(meeting_id=mid).meeting_title == "Renamed"


def test_status_fields_are_read_only(auth_api, make_user):
    client = auth_api(make_user("alice"))
    mid = create(client).data["meeting_id"]
    client.patch(f"/api/meetings/{mid}/", {"recording_status": "recording"}, format="json")
    assert Meeting.objects.get(meeting_id=mid).recording_status == "not_started"


def test_search_and_date_filters(auth_api, make_user):
    client = auth_api(make_user("alice"))
    create(client, meeting_title="Budget planning", meeting_date="2026-11-01T10:00:00Z")
    create(client, meeting_title="Sprint review", meeting_date="2026-12-05T10:00:00Z")
    assert client.get("/api/meetings/?search=budget").data["count"] == 1
    assert client.get("/api/meetings/?date_from=2026-12-01").data["count"] == 1


def test_anonymous_rejected(api):
    assert api.get("/api/meetings/").status_code == 401


def test_search_inside_transcripts_and_by_speaker(auth_api, make_user):
    from apps.speakers.models import Speaker
    from apps.transcription.models import TranscriptSegment

    alice = make_user("alice")
    client = auth_api(alice)
    budget = Meeting.objects.get(meeting_id=create(client, meeting_title="Budget").data["meeting_id"])
    other = Meeting.objects.get(meeting_id=create(client, meeting_title="Other").data["meeting_id"])
    chair = Speaker.objects.create(meeting=budget, speaker_code=1, speaker_name="Chairman")
    Speaker.objects.create(meeting=other, speaker_code=2)
    TranscriptSegment.objects.create(
        meeting=budget,
        speaker=chair,
        start_timestamp=12.0,
        end_timestamp=15.0,
        original_language="hi",
        original_text="हमें इस महीने के अंत तक सॉफ्टवेयर का काम पूरा करना है।",
        english_text="We need to complete the software work by the end of this month.",
    )

    res = client.get("/api/meetings/", {"transcript": "SOFTWARE work"})
    assert [m["meeting_title"] for m in res.data["results"]] == ["Budget"]
    match = res.data["results"][0]["transcript_match"]
    assert match["start"] == 12.0 and match["speaker"] == "Chairman" and match["text"].startswith("We need")
    hindi = client.get("/api/meetings/", {"transcript": "सॉफ्टवेयर"}).data["results"]
    assert hindi[0]["transcript_match"]["text"].startswith("हमें")
    assert client.get("/api/meetings/", {"transcript": "budget"}).data["count"] == 0

    assert [m["meeting_title"] for m in client.get("/api/meetings/", {"speaker": "chair"}).data["results"]] == [
        "Budget"
    ]
    assert [m["meeting_title"] for m in client.get("/api/meetings/", {"speaker": "Person 2"}).data["results"]] == [
        "Other"
    ]
    assert client.get("/api/meetings/").data["results"][0]["transcript_match"] is None
    # Another user's meetings are never searched.
    assert auth_api(make_user("bob")).get("/api/meetings/", {"transcript": "software"}).data["count"] == 0
