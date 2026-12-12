from django.apps import AppConfig


class RecordingsConfig(AppConfig):
    name = "apps.recordings"
    label = "recordings"
    verbose_name = "Recordings"

    def ready(self):
        from django.db.models.signals import post_delete

        from apps.meetings.models import Meeting

        from .retention import on_meeting_deleted

        post_delete.connect(on_meeting_deleted, sender=Meeting, dispatch_uid="recordings.meeting_files")
