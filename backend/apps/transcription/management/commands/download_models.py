from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError


def _offline() -> bool:
    from huggingface_hub import constants

    return bool(constants.HF_HUB_OFFLINE)


class Command(BaseCommand):
    help = (
        "Download the configured Whisper and speaker-embedding models into the model cache, so workers "
        "run offline. With HF_HUB_OFFLINE=1 it only checks that the models are already there."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--model",
            action="append",
            default=None,
            help="Whisper model name (repeatable). Default: WHISPER_MODEL and REFINE_WHISPER_MODEL.",
        )

    def handle(self, *args, **options):
        from faster_whisper import download_model

        offline = _offline()
        names = options["model"] or [settings.WHISPER_MODEL, settings.REFINE_WHISPER_MODEL]
        names = [n for i, n in enumerate(names) if n and n not in names[:i]]
        missing = []
        for name in names:
            if Path(name).exists():
                self.stdout.write(f"Whisper model is a local path: {name}")
                continue
            self.stdout.write(f"{'Checking' if offline else 'Downloading'} Whisper model '{name}'…")
            try:
                path = download_model(name, cache_dir=settings.WHISPER_DOWNLOAD_ROOT or None, local_files_only=offline)
            except Exception as exc:  # noqa: BLE001 - report every missing model, then fail once
                missing.append(f"Whisper '{name}': {exc.__class__.__name__}")
                continue
            self.stdout.write(self.style.SUCCESS(f"Model ready at {path}"))

        if settings.DIARIZATION_ENABLED:
            repo = settings.DIARIZATION_EMBEDDING_MODEL
            if Path(repo).exists():
                self.stdout.write(f"Speaker embedding model is a local path: {repo}")
            else:
                from huggingface_hub import snapshot_download

                self.stdout.write(f"{'Checking' if offline else 'Downloading'} speaker embedding model '{repo}'…")
                try:
                    path = snapshot_download(repo, local_files_only=offline)
                    self.stdout.write(self.style.SUCCESS(f"Model ready at {path}"))
                except Exception as exc:  # noqa: BLE001
                    missing.append(f"speaker model '{repo}': {exc.__class__.__name__}")

        if missing:
            hint = (
                "This server is offline (HF_HUB_OFFLINE=1). Load the models from an offline bundle "
                "(see 'Offline installation' in the README), or allow internet access once and run "
                "this command with HF_HUB_OFFLINE=0."
                if offline
                else "Check the network connection and the model names."
            )
            raise CommandError("Missing models: " + "; ".join(missing) + ". " + hint)
