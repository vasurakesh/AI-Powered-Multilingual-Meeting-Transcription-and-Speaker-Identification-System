import os

from celery import Celery
from celery.signals import worker_ready

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")

app = Celery("meetscribe")
app.config_from_object("django.conf:settings", namespace="CELERY")
app.autodiscover_tasks()


@worker_ready.connect
def _report_models(sender=None, **kwargs):
    """The speech worker says at start-up which configured models are missing (offline servers cannot fetch them)."""
    try:
        queues = set((sender.app.amqp.queues.consume_from or {}).keys())
    except AttributeError:
        queues = set()
    if "asr" not in queues:
        return
    import logging

    from apps.transcription import model_check

    log = logging.getLogger("apps.transcription")
    for row in model_check.status():
        if row["installed"]:
            log.info("Model ready: %s (%s)", row["name"], row["use"])
        else:
            log.error("MODEL MISSING: %s (%s). %s", row["name"], row["use"], model_check.INSTALL_HINT)
