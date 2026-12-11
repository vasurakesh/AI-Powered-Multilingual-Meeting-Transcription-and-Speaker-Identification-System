from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand


class Command(BaseCommand):
    help = (
        "Download the configured Whisper and speaker-embedding models into the model cache, "
        "so workers can start offline."
    )

    def add_arguments(self, parser):
        parser.add_argument("--model", default=None, help="Whisper model name (default: WHISPER_MODEL).")

    def handle(self, *args, **options):
        from faster_whisper import download_model

        name = options["model"] or settings.WHISPER_MODEL
        self.stdout.write(f"Downloading Whisper model '{name}'…")
        path = download_model(name, cache_dir=settings.WHISPER_DOWNLOAD_ROOT or None)
        self.stdout.write(self.style.SUCCESS(f"Model ready at {path}"))

        if settings.DIARIZATION_ENABLED:
            repo = settings.DIARIZATION_EMBEDDING_MODEL
            if Path(repo).exists():
                self.stdout.write(f"Speaker embedding model is a local path: {repo}")
                return
            from huggingface_hub import snapshot_download

            self.stdout.write(f"Downloading speaker embedding model '{repo}'…")
            path = snapshot_download(repo)
            self.stdout.write(self.style.SUCCESS(f"Model ready at {path}"))
