from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError


def _offline() -> bool:
    from huggingface_hub import constants

    return bool(constants.HF_HUB_OFFLINE)


class Command(BaseCommand):
    help = (
        "Download the configured Whisper, speaker-embedding and Minutes of Meeting models into the models "
        "volume, so workers run offline. With HF_HUB_OFFLINE=1 it only checks that the models are already there."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--model",
            action="append",
            default=None,
            help="Whisper model name (repeatable). Default: WHISPER_MODEL and REFINE_WHISPER_MODEL.",
        )
        parser.add_argument(
            "--minutes-model",
            default=None,
            help="Language model for the Minutes of Meeting (default: MINUTES_MODEL).",
        )
        parser.add_argument("--skip-minutes", action="store_true", help="Do not download the Minutes of Meeting model.")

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

        if settings.MINUTES_AI_ENABLED and not options["skip_minutes"]:
            problem = self._minutes_model(options["minutes_model"] or settings.MINUTES_MODEL, offline)
            if problem:
                missing.append(problem)

        if missing:
            hint = (
                "This server is offline (HF_HUB_OFFLINE=1). Load the models from an offline bundle "
                "(see 'Offline installation' in the README), or allow internet access once and run "
                "this command with HF_HUB_OFFLINE=0."
                if offline
                else "Check the network connection and the model names."
            )
            raise CommandError("Missing models: " + "; ".join(missing) + ". " + hint)

    def _minutes_model(self, name: str, offline: bool) -> str | None:
        """
        Download the MoM language model and convert it for CTranslate2 (int8) into MODELS_ROOT/llm.
        The converted copy is all the server needs; the original download is deleted afterwards.
        """
        from apps.minutes import llm

        target = llm.model_path(name)
        if llm.is_installed(name):
            self.stdout.write(self.style.SUCCESS(f"Minutes model ready at {target}"))
            return None
        if offline or Path(name).is_absolute():
            return f"minutes model '{name}' (expected in {target})"
        import shutil
        import tempfile

        from huggingface_hub import snapshot_download

        self.stdout.write(f"Downloading minutes model '{name}' and converting it for CTranslate2 (int8)…")
        try:
            from ctranslate2.converters import TransformersConverter
        except ImportError as exc:
            return f"minutes model '{name}': {exc}"
        target.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=target.parent) as tmp:
            try:
                source = snapshot_download(
                    name,
                    local_dir=Path(tmp) / "source",
                    allow_patterns=["*.json", "*.safetensors", "*.txt", "*.model", "*.tiktoken"],
                )
                partial = Path(tmp) / "converted"
                TransformersConverter(
                    source,
                    copy_files=[
                        f
                        for f in ("tokenizer.json", "tokenizer_config.json", "generation_config.json")
                        if (Path(source) / f).exists()
                    ],
                    low_cpu_mem_usage=True,
                ).convert(str(partial), quantization="int8")
            except Exception as exc:  # noqa: BLE001
                return f"minutes model '{name}': {exc.__class__.__name__}: {exc}"
            if target.exists():
                shutil.rmtree(target)
            shutil.move(str(partial), target)
        self.stdout.write(self.style.SUCCESS(f"Minutes model ready at {target}"))
        return None
