"""Minutes of Meeting as an Excel workbook (openpyxl) and a Word document (python-docx)."""

from __future__ import annotations

import io

from apps.exports import document
from apps.exports.text import FOOTER

from .models import ItemCategory, MeetingMinutes, MinutesMethod
from .services import when_text

COLUMNS = ["S.No", "Content", "Category", "Person", "Date & Time"]
ACTION_FILL = "FFF3E0"  # light orange
INFO_FILL = "E3F2FD"  # light blue
HEADER_FILL = "1565C0"


def _rows(minutes: MeetingMinutes, tz) -> list[list[str | int]]:
    return [
        [n, item.content, item.get_category_display(), item.person, when_text(item, tz)]
        for n, item in enumerate(minutes.items.all(), start=1)
    ]


def _details(minutes: MeetingMinutes, tz) -> list[tuple[str, str]]:
    meeting = minutes.meeting
    when = (meeting.start_time or meeting.meeting_date).astimezone(tz)
    items = list(minutes.items.all())
    actions = sum(1 for i in items if i.category == ItemCategory.ACTION)
    details = [
        ("Meeting", meeting.meeting_title),
        ("Date", f"{when.day} {when.strftime('%B %Y, %I:%M %p').replace(' 0', ' ')} ({when.tzname()})"),
    ]
    speakers = list(meeting.speakers.order_by("speaker_code").values_list("speaker_code", "speaker_name"))
    if speakers:
        details.append(("Participants", ", ".join(f"Person {c} ({n})" if n else f"Person {c}" for c, n in speakers)))
    details.append(("Points", f"{actions} action point(s), {len(items) - actions} info point(s)"))
    method = "local AI model" if minutes.method == MinutesMethod.AI else "keyword rules"
    if minutes.generated_at:
        made = minutes.generated_at.astimezone(tz)
        stamp = f"{made.day} {made.strftime('%b %Y, %I:%M %p')}"
        details.append(("Prepared", f"{stamp} from the final transcript ({method})"))
    return details


def render_xlsx(minutes: MeetingMinutes, tz_name: str | None = None) -> bytes:
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    from openpyxl.utils import get_column_letter

    tz = document.zone(tz_name)
    wb = Workbook()
    ws = wb.active
    ws.title = "Minutes of Meeting"
    ws["A1"] = "MINUTES OF MEETING"
    ws["A1"].font = Font(bold=True, size=14)
    ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=len(COLUMNS))
    row = 2
    for label, value in _details(minutes, tz):
        ws.cell(row=row, column=1, value=label).font = Font(bold=True)
        ws.cell(row=row, column=2, value=value)
        ws.merge_cells(start_row=row, start_column=2, end_row=row, end_column=len(COLUMNS))
        row += 1
    row += 1
    header_row = row
    thin = Side(style="thin", color="BDBDBD")
    border = Border(left=thin, right=thin, top=thin, bottom=thin)
    for col, title in enumerate(COLUMNS, start=1):
        cell = ws.cell(row=row, column=col, value=title)
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor=HEADER_FILL)
        cell.alignment = Alignment(horizontal="center", vertical="center")
        cell.border = border
    for values in _rows(minutes, tz):
        row += 1
        fill = PatternFill("solid", fgColor=ACTION_FILL if values[2] == ItemCategory.ACTION.label else INFO_FILL)
        for col, value in enumerate(values, start=1):
            cell = ws.cell(row=row, column=col, value=value)
            cell.alignment = Alignment(wrap_text=True, vertical="top", horizontal="center" if col == 1 else "left")
            cell.border = border
            if col == 3:
                cell.fill = fill
    for col, width in enumerate([7, 70, 14, 24, 26], start=1):
        ws.column_dimensions[get_column_letter(col)].width = width
    ws.freeze_panes = ws.cell(row=header_row + 1, column=1)
    if row > header_row:
        ws.auto_filter.ref = f"A{header_row}:{get_column_letter(len(COLUMNS))}{row}"
    ws.page_setup.orientation = "landscape"
    ws.page_setup.fitToWidth = 1
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.page_setup.fitToHeight = 0
    ws.print_title_rows = f"{header_row}:{header_row}"
    ws.oddFooter.center.text = FOOTER
    wb.properties.title = f"Minutes of Meeting - {minutes.meeting.meeting_title}"
    buffer = io.BytesIO()
    wb.save(buffer)
    return buffer.getvalue()


def render_docx(minutes: MeetingMinutes, tz_name: str | None = None) -> bytes:
    from docx import Document
    from docx.enum.section import WD_ORIENT
    from docx.enum.table import WD_TABLE_ALIGNMENT
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    from docx.shared import Cm, Pt

    from apps.exports.docx_render import COMPLEX_FONT, GREY, LATIN_FONT, _font

    tz = document.zone(tz_name)
    d = Document()
    normal = d.styles["Normal"]
    normal.font.name = LATIN_FONT
    normal.font.size = Pt(10.5)
    normal.element.get_or_add_rPr().get_or_add_rFonts().set(qn("w:cs"), COMPLEX_FONT)
    section = d.sections[0]
    section.orientation = WD_ORIENT.LANDSCAPE
    section.page_width, section.page_height = section.page_height, section.page_width
    for side in ("left_margin", "right_margin", "top_margin", "bottom_margin"):
        setattr(section, side, Cm(1.8))
    section.footer.paragraphs[0].text = FOOTER
    for run in section.footer.paragraphs[0].runs:
        _font(run, 8, color=GREY)

    _font(d.add_paragraph().add_run("MINUTES OF MEETING"), 15, bold=True)
    for label, value in _details(minutes, tz):
        p = d.add_paragraph()
        p.paragraph_format.space_after = Pt(0)
        _font(p.add_run(f"{label}: "), bold=True)
        _font(p.add_run(value))
    d.add_paragraph()

    rows = _rows(minutes, tz)
    table = d.add_table(rows=1, cols=len(COLUMNS))
    table.style = "Table Grid"
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    widths = [Cm(1.4), Cm(12.5), Cm(3.0), Cm(4.2), Cm(4.4)]

    def shade(cell, color: str) -> None:
        shading = OxmlElement("w:shd")
        shading.set(qn("w:val"), "clear")
        shading.set(qn("w:color"), "auto")
        shading.set(qn("w:fill"), color)
        cell._tc.get_or_add_tcPr().append(shading)

    header = table.rows[0]
    tr_pr = header._tr.get_or_add_trPr()
    repeat = OxmlElement("w:tblHeader")  # repeat the header row on every page
    repeat.set(qn("w:val"), "true")
    tr_pr.append(repeat)
    for cell, title, width in zip(header.cells, COLUMNS, widths, strict=True):
        cell.width = width
        shade(cell, HEADER_FILL)
        _font(cell.paragraphs[0].add_run(title), bold=True, color="FFFFFF")
    for values in rows:
        cells = table.add_row().cells
        for col, (cell, value, width) in enumerate(zip(cells, values, widths, strict=True)):
            cell.width = width
            _font(cell.paragraphs[0].add_run(str(value)), bold=col == 2)
            if col == 2:
                shade(cell, ACTION_FILL if value == ItemCategory.ACTION.label else INFO_FILL)
    if not rows:
        _font(d.add_paragraph().add_run("No action points or info points were found."), italic=True, color=GREY)

    d.core_properties.title = f"Minutes of Meeting - {minutes.meeting.meeting_title}"
    d.core_properties.subject = "Minutes of Meeting"
    buffer = io.BytesIO()
    d.save(buffer)
    return buffer.getvalue()
