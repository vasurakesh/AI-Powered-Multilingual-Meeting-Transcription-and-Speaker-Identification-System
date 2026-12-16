import os
import subprocess
import sys

from channels_redis.core import RedisChannelLayer
from django.conf import settings


def test_channel_layer_read_timeout_outlasts_the_blocking_wait():
    # Channels blocks up to brpop_timeout seconds waiting for a message; a Redis read timeout
    # at or below that drops idle live-update connections ("Timeout reading from redis").
    assert settings.REDIS_SOCKET_TIMEOUT > RedisChannelLayer.brpop_timeout * 2


def test_redis_channel_layer_uses_the_timeout():
    env = {**os.environ, "REDIS_URL": "redis://redis:6379/0", "DJANGO_SETTINGS_MODULE": "config.settings"}
    env.setdefault("DJANGO_SECRET_KEY", "test-only")
    out = subprocess.run(
        [
            sys.executable,
            "-c",
            "import django; django.setup(); from django.conf import settings; "
            "print(settings.CHANNEL_LAYERS['default']['CONFIG']['hosts'][0]['socket_timeout'])",
        ],
        env=env,
        capture_output=True,
        text=True,
        check=True,
    )
    assert float(out.stdout.strip()) == settings.REDIS_SOCKET_TIMEOUT
