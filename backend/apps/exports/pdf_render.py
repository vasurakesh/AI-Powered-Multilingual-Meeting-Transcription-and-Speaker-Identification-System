"""
PDF transcript with fpdf2. Fonts are bundled (fonts/), so this works offline, and text
shaping (HarfBuzz) renders Hindi conjuncts and vowel signs correctly.
"""

import logging
from pathlib import Path

from fpdf import FPDF
from fpdf.enums import XPos, YPos

from .document import TranscriptDocument, format_elapsed
from .docx_render import GREY, speaker_hex
from .text import FOOTER

# fontTools logs every font subset at INFO level; that is noise in worker logs.
logging.getLogger("fontTools").setLevel(logging.WARNING)

FONTS = Path(__file__).parent / "fonts"
MAIN_FONT = "NotoSans"
# Used for characters the main font lacks. Add a Noto font per extra script (Tamil, Bengali, ...).
FALLBACK_FONTS = {"NotoSansDevanagari": ("NotoSansDevanagari-Regular.ttf", "NotoSansDevanagari-Bold.ttf")}


def _rgb(hex_colour: str) -> tuple[int, int, int]:
    return tuple(int(hex_colour[i : i + 2], 16) for i in (0, 2, 4))


class TranscriptPDF(FPDF):
    def __init__(self, title: str, subject: str = "Meeting transcript"):
        super().__init__(format="A4")
        self.doc_title = title
        self.set_margins(18, 16, 18)
        self.set_auto_page_break(True, margin=18)
        self.add_font(MAIN_FONT, "", FONTS / "NotoSans-Regular.ttf")
        self.add_font(MAIN_FONT, "B", FONTS / "NotoSans-Bold.ttf")
        self.add_font(MAIN_FONT, "I", FONTS / "NotoSans-Italic.ttf")
        for name, (regular, bold) in FALLBACK_FONTS.items():
            self.add_font(name, "", FONTS / regular)
            self.add_font(name, "B", FONTS / bold)
            self.add_font(name, "I", FONTS / regular)  # no italic Devanagari: upright is conventional
        self.set_fallback_fonts(list(FALLBACK_FONTS), exact_match=False)
        self.set_text_shaping(True)
        self.set_title(title)
        self.set_subject(subject)
        self.set_creator("MeetScribe")

    def footer(self):
        self.set_y(-13)
        self.set_font(MAIN_FONT, "", 7)
        self.set_text_color(*_rgb(GREY))
        self.cell(0, 4, f"{self.doc_title}  ·  page {self.page_no()}/{{nb}}", align="R")

    def text_line(self, text: str, size=10, style="", colour="212121", height=5.2, indent=0.0):
        self.set_font(MAIN_FONT, style, size)
        self.set_text_color(*_rgb(colour))
        self.set_x(self.l_margin + indent)
        self.multi_cell(0, height, text, new_x=XPos.LMARGIN, new_y=YPos.NEXT)


def render_pdf(doc: TranscriptDocument) -> bytes:
    pdf = TranscriptPDF(doc.title, doc.kind)
    pdf.add_page()

    label = "DICTATION" if doc.is_dictation else "MEETING TITLE"
    pdf.text_line(f"{label}: {doc.title}", 15, "B", height=8)
    details = [("DATE", doc.date_text)]
    if doc.time_text:
        details.append(("TIME", doc.time_text))
    details += [("DURATION", doc.duration_text), ("TRANSCRIPT", doc.stage_text)]
    if doc.languages:
        details.append(("LANGUAGES", ", ".join(doc.languages)))
    for label, value in details:
        pdf.text_line(f"{label}: {value}", 10, height=5.5)
    if doc.description:
        pdf.ln(1)
        pdf.text_line(doc.description, 9.5, "I", colour="616161")

    if doc.is_dictation:
        pdf.ln(5)
        pdf.text_line("TEXT", 12, "B", height=7)
        for para in doc.paragraphs():
            pdf.ln(2)
            if doc.bilingual and any(line.show_original for line in para):
                pdf.text_line(doc.join(line.original_text for line in para), 10.5, height=5.8)
                pdf.ln(1)
                pdf.text_line(doc.join(line.english for line in para), 10, "I", "424242", height=5.6)
            else:
                pdf.text_line(doc.join(line.english for line in para), 10.5, height=5.8)
        return bytes(pdf.output())

    if doc.speakers:
        pdf.ln(4)
        pdf.set_font(MAIN_FONT, "B", 9)
        widths = (80, 32, 20, 20)
        with pdf.table(
            col_widths=widths, width=sum(widths), align="LEFT", line_height=6, first_row_as_headings=True
        ) as table:
            row = table.row()
            for text in ("Speaker", "Speaking time", "Share", "Turns"):
                row.cell(text)
            pdf.set_font(MAIN_FONT, "", 9)
            for s in doc.speakers:
                row = table.row()
                pdf.set_text_color(*_rgb(speaker_hex(s.code)))
                row.cell(s.heading)
                pdf.set_text_color(33, 33, 33)
                row.cell(format_elapsed(s.seconds))
                row.cell(f"{s.share * 100:.0f}%")
                row.cell(str(s.turns))

    pdf.ln(5)
    pdf.text_line("TRANSCRIPT", 12, "B", height=7)
    stamp_width = 20
    for turn in doc.turns:
        if pdf.will_page_break(18):
            pdf.add_page()
        pdf.ln(2.5)
        pdf.text_line(turn.speaker.heading, 10.5, "B", speaker_hex(turn.speaker.code), height=6)
        for line in turn.lines:
            y = pdf.get_y()
            if pdf.will_page_break(6):
                pdf.add_page()
                y = pdf.get_y()
            pdf.set_font(MAIN_FONT, "", 8)
            pdf.set_text_color(*_rgb(GREY))
            pdf.set_xy(pdf.l_margin, y + 0.6)
            pdf.cell(stamp_width, 4.5, f"[{doc.stamp(line)}]")
            pdf.set_xy(pdf.l_margin, y)
            if doc.bilingual and line.show_original:
                pdf.text_line(line.original_text, 10, indent=stamp_width)
                pdf.text_line(line.english, 9.5, "I", "424242", indent=stamp_width)
            else:
                pdf.text_line(line.english, 10, indent=stamp_width)
            if line.is_manually_edited:
                pdf.text_line("edited", 7, "I", GREY, height=3.5, indent=stamp_width)
            pdf.ln(0.8)

    pdf.ln(6)
    pdf.text_line(FOOTER, 7.5, "I", GREY, height=4)
    return bytes(pdf.output())
