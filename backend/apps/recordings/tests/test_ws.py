import pytest
from channels.db import database_sync_to_async
from channels.testing import WebsocketCommunicator
from rest_framework_simplejwt.tokens import AccessToken

from apps.meetings.models import Meeting
from apps.recordings.services import pause_recording, start_recording
from config.asgi import application

pytestmark = pytest.mark.django_db(transaction=True)
HEADERS = [(b"origin", b"http://localhost"), (b"host", b"localhost")]


@database_sync_to_async
def setup(make_user):
    owner = make_user("owner")
    stranger = make_user("stranger")
    meeting = Meeting.objects.create(
        meeting_title="WS", meeting_date="2026-12-10T10:00:00Z", created_by=owner, recording_consent=True
    )
    return meeting, str(AccessToken.for_user(owner)), str(AccessToken.for_user(stranger))


async def test_meeting_socket_receives_status_events(make_user):
    meeting, token, _ = await setup(make_user)
    comm = WebsocketCommunicator(application, f"/ws/meetings/{meeting.meeting_id}/?token={token}", headers=HEADERS)
    connected, _ = await comm.connect()
    assert connected
    first = await comm.receive_json_from()
    assert first["event"] == "recording.status" and first["recording_status"] == "not_started"

    await database_sync_to_async(start_recording)(meeting, consent=True)
    event = await comm.receive_json_from(timeout=2)
    assert event["recording_status"] == "recording"
    await database_sync_to_async(pause_recording)(meeting)
    assert (await comm.receive_json_from(timeout=2))["recording_status"] == "paused"
    await comm.disconnect()


async def test_meeting_socket_hides_other_users_meetings(make_user):
    meeting, _, stranger_token = await setup(make_user)
    comm = WebsocketCommunicator(
        application, f"/ws/meetings/{meeting.meeting_id}/?token={stranger_token}", headers=HEADERS
    )
    connected, code = await comm.connect()
    assert not connected and code == 4404
