"""
Trigram indexes so that "search within transcripts" stays fast with thousands of meetings.
PostgreSQL only (pg_trgm ships with PostgreSQL and is a trusted extension); other databases skip this.
"""

from django.db import migrations

CREATE = [
    "CREATE EXTENSION IF NOT EXISTS pg_trgm",
    "CREATE INDEX IF NOT EXISTS segment_original_trgm_idx ON transcription_transcriptsegment "
    "USING gin (UPPER(original_text::text) gin_trgm_ops)",
    "CREATE INDEX IF NOT EXISTS segment_english_trgm_idx ON transcription_transcriptsegment "
    "USING gin (UPPER(english_text::text) gin_trgm_ops)",
]
DROP = [
    "DROP INDEX IF EXISTS segment_original_trgm_idx",
    "DROP INDEX IF EXISTS segment_english_trgm_idx",
]


def _run(statements):
    def run(apps, schema_editor):
        if schema_editor.connection.vendor != "postgresql":
            return
        for sql in statements:
            schema_editor.execute(sql)

    return run


class Migration(migrations.Migration):
    dependencies = [("transcription", "0003_refinement")]

    operations = [migrations.RunPython(_run(CREATE), _run(DROP))]
