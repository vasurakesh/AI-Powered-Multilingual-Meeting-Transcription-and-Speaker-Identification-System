import logging

from celery import shared_task

from apps.recordings.services import broadcast

from . import services
from .models import ExportStatus, MeetingExport

logger = logging.getLogger(__name__)


@shared_task(name="exports.build_export", acks_late=True)
def build_export_task(export_id: int) -> str:
    """Make a transcript document, MP3 or zip of original takes (runs on the default worker)."""
    export = MeetingExport.objects.select_related("meeting").filter(pk=export_id).first()
    if export is None or export.status == ExportStatus.READY:
        return "skipped"
    try:
        services.build(export)
    except Exception as exc:  # report, never crash the worker
        logger.exception("Export %s (%s) failed", export.pk, export.file_type)
        services.fail(export, exc)
    from .serializers import MeetingExportSerializer

    broadcast(export.meeting, "export.updated", MeetingExportSerializer(export).data)
    return export.status
