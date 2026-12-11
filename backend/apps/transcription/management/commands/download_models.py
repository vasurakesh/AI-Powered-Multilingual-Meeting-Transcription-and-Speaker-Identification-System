from django.conf import settings
from django.core.management.base import BaseCommand


class Command(BaseCommand):
    help = "Download the configured Whisper model into the model cache, so workers can start offline."

    def add_arguments(self, parser):
        parser.add_argument("--model", default=None, help="Model name (default: WHISPER_MODEL).")

    def handle(self, *args, **options):
        from faster_whisper import download_model

        name = options["model"] or settings.WHISPER_MODEL
        self.stdout.write(f"Downloading Whisper model '{name}'…")
        path = download_model(name, cache_dir=settings.WHISPER_DOWNLOAD_ROOT or None)
        self.stdout.write(self.style.SUCCESS(f"Model ready at {path}"))
