import pytest
from channels.testing import WebsocketCommunicator
from rest_framework_simplejwt.tokens import AccessToken

from apps.core.models import AuditLog
from apps.core.tasks import ping
from config.asgi import application

pytestmark = pytest.mark.django_db(transaction=True)


def test_liveness(api):
    res = api.get("/api/health/live/")
    assert res.status_code == 200
    assert res.data["status"] == "ok"


def test_readiness(api):
    res = api.get("/api/health/ready/")
    assert res.status_code == 200
    assert res.data["database"] == "ok"


def test_celery_ping_task():
    assert ping.delay().get(timeout=5) == "pong"


def test_audit_log_is_admin_only(auth_api, make_user, admin_user):
    AuditLog.objects.create(action="test.event", username="x")
    assert auth_api(make_user("alice")).get("/api/audit-logs/").status_code == 403
    res = auth_api(admin_user).get("/api/audit-logs/")
    assert res.status_code == 200
    assert res.data["count"] >= 1


HEADERS = [(b"origin", b"http://localhost"), (b"host", b"localhost")]


async def test_websocket_rejects_anonymous():
    comm = WebsocketCommunicator(application, "/ws/ping/", headers=HEADERS)
    connected, code = await comm.connect()
    assert not connected
    assert code == 4401
    await comm.disconnect()


async def test_websocket_ping_with_token(make_user):
    from channels.db import database_sync_to_async

    user = await database_sync_to_async(make_user)("alice")
    token = str(AccessToken.for_user(user))
    comm = WebsocketCommunicator(application, f"/ws/ping/?token={token}", headers=HEADERS)
    connected, _ = await comm.connect()
    assert connected
    assert (await comm.receive_json_from())["type"] == "welcome"
    await comm.send_json_to({"type": "ping"})
    assert (await comm.receive_json_from()) == {"type": "pong"}
    await comm.disconnect()
