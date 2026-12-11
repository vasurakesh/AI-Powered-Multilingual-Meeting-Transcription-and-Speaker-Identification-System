import json
from pathlib import Path

from django.core.management.base import BaseCommand

from apps.evaluation import replay
from apps.evaluation.metrics import score


class Command(BaseCommand):
    help = "Score a replay_meeting report again, against a (corrected) reference JSON."

    def add_arguments(self, parser):
        parser.add_argument("report", help="Report written by replay_meeting --output")
        parser.add_argument("reference", help="Reference JSON")
        parser.add_argument("--output", default=None, help="Write the updated report here (default: print)")

    def handle(self, *args, **opts):
        reports = json.loads(Path(opts["report"]).read_text(encoding="utf-8"))
        reference = replay.load_reference(Path(opts["reference"]))
        for rep in reports:
            for stage in ("live", "final"):
                segments = rep.get(f"transcript_{stage}")
                if segments:
                    rep[stage] = score(reference.segments, replay.hypothesis(segments))
        text = json.dumps(reports, indent=2, ensure_ascii=False)
        if opts["output"]:
            Path(opts["output"]).write_text(text, encoding="utf-8")
        else:
            self.stdout.write(text)
