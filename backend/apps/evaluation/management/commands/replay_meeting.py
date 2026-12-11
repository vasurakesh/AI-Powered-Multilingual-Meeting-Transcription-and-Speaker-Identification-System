import json
from pathlib import Path

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from rest_framework_simplejwt.tokens import AccessToken

from apps.evaluation import replay


class Command(BaseCommand):
    help = (
        "Replay recorded meetings through the running application, as a browser would, and "
        "measure speed and (with a reference transcript) accuracy. Run it inside the backend "
        "container: docker compose exec backend python manage.py replay_meeting meeting.json"
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "inputs",
            nargs="+",
            help="Reference JSON files (see apps/evaluation/replay.py) or plain audio files (speed test only).",
        )
        parser.add_argument("--url", default="http://127.0.0.1:8000", help="Backend address (default: this container).")
        parser.add_argument("--user", default=None, help="Account that owns the test meetings (default: first admin).")
        parser.add_argument("--speed", type=float, default=1.0, help="Upload speed; 1 = real time like a live meeting.")
        parser.add_argument("--parallel", type=int, default=1, help="Replay each input this many times at once.")
        parser.add_argument("--speakers", type=int, default=2, help="Expected participants for plain audio files.")
        parser.add_argument("--no-wait", action="store_true", help="Stop after uploading; do not wait for processing.")
        parser.add_argument("--timeout", type=float, default=12 * 3600, help="Longest wait after Stop, in seconds.")
        parser.add_argument("--output", default=None, help="Write the full report (JSON) to this file.")

    def handle(self, *args, **opts):
        User = get_user_model()
        if opts["user"]:
            user = User.objects.filter(username=opts["user"], is_active=True).first()
        else:
            user = User.objects.filter(role="admin", is_active=True).order_by("pk").first()
        if user is None:
            raise CommandError("No such active user.")
        api = replay.Api(opts["url"], lambda: str(AccessToken.for_user(user)))

        jobs, references = [], []
        for name in opts["inputs"]:
            path = Path(name)
            if not path.exists():
                raise CommandError(f"{path} does not exist")
            if path.suffix.lower() == ".json":
                reference = replay.load_reference(path)
                audio, title, speakers = reference.audio, reference.title, reference.speakers
            else:
                reference, audio, title, speakers = None, path, path.stem, opts["speakers"]
            for copy in range(opts["parallel"]):
                suffix = f" #{copy + 1}" if opts["parallel"] > 1 else ""
                jobs.append({"api": api, "audio": audio, "title": f"[test] {title}{suffix}", "speakers": speakers})
                references.append(reference)

        def log(message):
            self.stdout.write(message)
            self.stdout.flush()

        common = {"speed": opts["speed"], "timeout": opts["timeout"], "wait": not opts["no_wait"], "log": log}
        if len(jobs) == 1 or opts["parallel"] == 1:
            results = [replay.replay(**job, **common) for job in jobs]
        else:
            results = replay.run_parallel(jobs, **common)

        reports = [replay.report(r, ref) for r, ref in zip(results, references, strict=True)]
        for rep in reports:
            self.stdout.write(self._summary(rep))
        if opts["output"]:
            Path(opts["output"]).write_text(json.dumps(reports, indent=2, ensure_ascii=False), encoding="utf-8")
            self.stdout.write(f"Report written to {opts['output']}")

    @staticmethod
    def _summary(rep: dict) -> str:
        lines = [
            "",
            f"== {rep['title']} ({rep['meeting_id']})",
            f"audio {rep['audio_seconds']} s in {rep['chunks']} chunks at {rep['speed']}x; "
            f"upload latency median {rep['upload_latency_median']} s, max {rep['upload_latency_max']} s",
            f"live transcript at most {rep['live_behind_max_seconds']} s behind; "
            f"complete {rep['live_done_after_stop_seconds']} s after Stop; "
            f"final transcript {rep['final_after_stop_seconds']} s after Stop ({rep['processing_status']})",
        ]
        for stage in ("live", "final"):
            m = rep.get(stage)
            if not m:
                continue
            lines.append(
                f"{stage:>5}: WER {m['wer']} CER {m['cer']} | English transcript WER {m['english_transcript_wer']} | "
                f"translation chrF {m['translation_chrf']} | language {m['language_accuracy']}% | "
                f"speakers {m['speakers_found']}/{m['speakers_reference']} DER {m['der']}% "
                f"(collar {m['der_collar_0_25']}%) attribution {m['speaker_attribution_accuracy']}% | "
                f"start error median {m['timestamp_start_error_median']} s"
            )
        for error in rep["errors"]:
            lines.append(f"ERROR: {error}")
        return "\n".join(lines)
