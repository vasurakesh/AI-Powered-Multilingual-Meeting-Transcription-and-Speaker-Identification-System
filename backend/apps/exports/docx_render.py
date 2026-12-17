"""Word (.docx) transcript with python-docx. Word shapes Hindi itself; the font is set for complex scripts."""

import io

from docx import Document
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.oxml.ns import qn
from docx.shared import Pt, RGBColor

from .document import TranscriptDocument, format_elapsed
from .text import FOOTER

# Same colours as the web dashboard (frontend/src/lib/speakers.ts).
PALETTE = ["1565C0", "C62828", "2E7D32", "6A1B9A", "E65100", "00838F", "AD1457", "4E342E", "283593", "827717"]
GREY = "757575"
LATIN_FONT = "Calibri"
COMPLEX_FONT = "Nirmala UI"  # Windows font with Devanagari and other Indian scripts; Word falls back if missing


def speaker_hex(code: int | None) -> str:
    return PALETTE[(code - 1) % len(PALETTE)] if code else GREY


def _font(run, size: float | None = None, bold=False, italic=False, color: str | None = None):
    run.font.name = LATIN_FONT
    r_fonts = run._element.get_or_add_rPr().get_or_add_rFonts()
    r_fonts.set(qn("w:cs"), COMPLEX_FONT)
    if size:
        run.font.size = Pt(size)
    run.bold = bold
    run.italic = italic
    if color:
        run.font.color.rgb = RGBColor.from_string(color)
    return run


def render_docx(doc: TranscriptDocument) -> bytes:
    d = Document()
    normal = d.styles["Normal"]
    normal.font.name = LATIN_FONT
    normal.font.size = Pt(11)
    normal.element.get_or_add_rPr().get_or_add_rFonts().set(qn("w:cs"), COMPLEX_FONT)
    section = d.sections[0]
    section.footer.paragraphs[0].text = doc.title if doc.is_dictation else FOOTER
    for run in section.footer.paragraphs[0].runs:
        _font(run, 8, color=GREY)

    p = d.add_paragraph()
    _font(p.add_run("DICTATION: " if doc.is_dictation else "MEETING TITLE: "), 14, bold=True)
    _font(p.add_run(doc.title), 14)
    details = [("DATE", doc.date_text)]
    if doc.time_text:
        details.append(("TIME", doc.time_text))
    details += [("DURATION", doc.duration_text), ("TRANSCRIPT", doc.stage_text)]
    if doc.languages:
        details.append(("LANGUAGES", ", ".join(doc.languages)))
    for label, value in details:
        p = d.add_paragraph()
        p.paragraph_format.space_after = Pt(0)
        _font(p.add_run(f"{label}: "), bold=True)
        _font(p.add_run(value))
    if doc.description:
        _font(d.add_paragraph().add_run(doc.description), italic=True, color=GREY)

    if doc.is_dictation:
        _dictation_body(d, doc)
    else:
        _meeting_body(d, doc)

    buffer = io.BytesIO()
    d.core_properties.title = doc.title
    d.core_properties.subject = doc.kind
    d.save(buffer)
    return buffer.getvalue()


def _dictation_body(d, doc: TranscriptDocument) -> None:
    heading = d.add_paragraph()
    heading.paragraph_format.space_before = Pt(18)
    _font(heading.add_run("TEXT"), 13, bold=True)
    for para in doc.paragraphs():
        p = d.add_paragraph()
        p.paragraph_format.space_after = Pt(8)
        if doc.bilingual and any(line.show_original for line in para):
            _font(p.add_run(doc.join(line.original_text for line in para)))
            p = d.add_paragraph()
            p.paragraph_format.space_after = Pt(8)
            _font(p.add_run(doc.join(line.english for line in para)), italic=True, color="424242")
        else:
            _font(p.add_run(doc.join(line.english for line in para)))


def _meeting_body(d, doc: TranscriptDocument) -> None:
    if doc.speakers:
        d.add_paragraph()
        table = d.add_table(rows=1, cols=4)
        table.style = "Light Grid Accent 1"
        table.alignment = WD_TABLE_ALIGNMENT.LEFT
        for cell, text in zip(table.rows[0].cells, ["Speaker", "Speaking time", "Share", "Turns"], strict=True):
            _font(cell.paragraphs[0].add_run(text), bold=True)
        for s in doc.speakers:
            row = table.add_row().cells
            _font(row[0].paragraphs[0].add_run(s.heading), bold=True, color=speaker_hex(s.code))
            _font(row[1].paragraphs[0].add_run(format_elapsed(s.seconds)))
            _font(row[2].paragraphs[0].add_run(f"{s.share * 100:.0f}%"))
            _font(row[3].paragraphs[0].add_run(str(s.turns)))

    heading = d.add_paragraph()
    heading.paragraph_format.space_before = Pt(18)
    _font(heading.add_run("TRANSCRIPT"), 13, bold=True)

    for turn in doc.turns:
        p = d.add_paragraph()
        p.paragraph_format.space_before = Pt(10)
        p.paragraph_format.space_after = Pt(2)
        p.paragraph_format.keep_with_next = True
        _font(p.add_run(turn.speaker.heading), 11.5, bold=True, color=speaker_hex(turn.speaker.code))
        for line in turn.lines:
            p = d.add_paragraph()
            p.paragraph_format.space_after = Pt(2)
            _font(p.add_run(f"[{doc.stamp(line)}]  "), 9, color=GREY)
            if doc.bilingual and line.show_original:
                _font(p.add_run(line.original_text))
                p.add_run().add_break()
                _font(p.add_run(line.english), italic=True, color="424242")
            else:
                _font(p.add_run(line.english))
            if line.is_manually_edited:
                _font(p.add_run("  (edited)"), 8, color=GREY)
