"""Report exports: PDF, Excel, CSV and JSON, all from the same stored content."""

from __future__ import annotations

import csv
import io
import json
from datetime import datetime

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from reportlab.graphics.charts.barcharts import VerticalBarChart
from reportlab.graphics.shapes import Drawing, Line, String
from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import (
    KeepTogether,
    ListFlowable,
    ListItem,
    PageBreak,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)
from xml.sax.saxutils import escape as _xml_escape

# The PDF uses the standard Helvetica font, which only covers Windows-1252. Swap the few
# characters outside it for plain equivalents.
_PDF_SUBS = {"−": "-", "α": "alpha", "→": "->", "≥": ">=", "≤": "<=", "≈": "~", "✓": "yes", "✗": "no"}


def escape(text: str) -> str:
    for a, b in _PDF_SUBS.items():
        text = text.replace(a, b)
    text = text.encode("cp1252", "replace").decode("cp1252")
    return _xml_escape(text)

INK = colors.HexColor("#0f172a")
MUTED = colors.HexColor("#64748b")
ACCENT = colors.HexColor("#4f46e5")
RULE = colors.HexColor("#e2e8f0")
HEAD_BG = colors.HexColor("#f1f5f9")


def to_json(content: dict) -> bytes:
    return json.dumps(content, indent=2, default=str).encode()


def source_label(content: dict) -> str:
    """Where a report's numbers come from: simulated, imported from another tool, or measured live."""
    src = content.get("data_source") or (content.get("experiment") or {}).get("data_source")
    if content.get("simulated") or src == "demo":
        return "simulated (demo)"
    if src == "imported":
        return "imported runs (subscription work, no metered cost)"
    return "live runs"


def to_csv(content: dict) -> bytes:
    """Every table in the report, one after another: section, table and the table's own columns."""
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["Report", content["title"]])
    w.writerow(["Generated", content["generated_at"]])
    w.writerow(["Data", source_label(content)])
    for sec in content["sections"]:
        for p in sec.get("paragraphs", []):
            w.writerow([])
            w.writerow([sec["title"], "text", p])
        for b in sec.get("bullets", []):
            w.writerow([sec["title"], "item", b])
        for t in sec.get("tables", []):
            w.writerow([])
            w.writerow([sec["title"], t["title"]] + t["columns"])
            for r in t["rows"]:
                w.writerow([sec["title"], t["title"]] + list(r))
            if t.get("note"):
                w.writerow([sec["title"], t["title"], "Note: " + t["note"]])
    return ("﻿" + buf.getvalue()).encode("utf-8")  # BOM so Excel reads UTF-8


def to_xlsx(content: dict) -> bytes:
    wb = Workbook()
    head = Font(bold=True, color="FFFFFF")
    fill = PatternFill("solid", fgColor="4F46E5")
    wrap = Alignment(wrap_text=True, vertical="top")
    ws = wb.active
    ws.title = "Summary"
    ws["A1"] = content["title"]
    ws["A1"].font = Font(bold=True, size=14)
    ws["A2"] = f"Generated {content['generated_at'][:19].replace('T', ' ')} UTC · " + (
        "SIMULATED DATA" if content.get("simulated") else source_label(content))
    row = 4
    for sec in content["sections"]:
        ws.cell(row, 1, sec["title"]).font = Font(bold=True, size=12)
        row += 1
        for p in sec.get("paragraphs", []) + [f"• {b}" for b in sec.get("bullets", [])]:
            c = ws.cell(row, 1, p)
            c.alignment = wrap
            ws.merge_cells(start_row=row, start_column=1, end_row=row, end_column=8)
            ws.row_dimensions[row].height = max(15, 15 * (len(p) // 110 + 1))
            row += 1
        row += 1
    ws.column_dimensions["A"].width = 30
    for i in range(2, 9):
        ws.column_dimensions[get_column_letter(i)].width = 18

    used = set()
    for sec in content["sections"]:
        tables = sec.get("tables", [])
        if not tables:
            continue
        name = sec["title"][:28].replace("/", "-")
        while name in used:
            name = name[:26] + "_"
        used.add(name)
        sh = wb.create_sheet(name)
        r = 1
        widths: dict[int, int] = {}
        for t in tables:
            sh.cell(r, 1, t["title"]).font = Font(bold=True, size=12)
            r += 1
            for j, col in enumerate(t["columns"], 1):
                c = sh.cell(r, j, col)
                c.font, c.fill = head, fill
                widths[j] = max(widths.get(j, 10), len(str(col)) + 2)
            r += 1
            for vals in t["rows"]:
                for j, v in enumerate(vals, 1):
                    c = sh.cell(r, j, v)
                    c.alignment = wrap
                    widths[j] = min(60, max(widths.get(j, 10), len(str(v)) + 2))
                r += 1
            if t.get("note"):
                sh.cell(r, 1, t["note"]).font = Font(italic=True, color="64748B")
                r += 1
            r += 1
        for j, wdt in widths.items():
            sh.column_dimensions[get_column_letter(j)].width = wdt
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def _styles():
    ss = getSampleStyleSheet()
    return {
        "title": ParagraphStyle("t", parent=ss["Title"], fontName="Helvetica-Bold", fontSize=22, leading=27,
                                textColor=INK, alignment=TA_LEFT, spaceAfter=4),
        "sub": ParagraphStyle("s", parent=ss["Normal"], fontSize=9.5, textColor=MUTED, spaceAfter=14),
        "h1": ParagraphStyle("h1", parent=ss["Heading1"], fontName="Helvetica-Bold", fontSize=14, leading=18,
                             textColor=INK, spaceBefore=12, spaceAfter=6),
        "h2": ParagraphStyle("h2", parent=ss["Heading3"], fontName="Helvetica-Bold", fontSize=10, leading=13,
                             textColor=INK, spaceBefore=8, spaceAfter=4),
        "body": ParagraphStyle("b", parent=ss["Normal"], fontSize=9.5, leading=13.5, textColor=INK, spaceAfter=6),
        "cell": ParagraphStyle("c", parent=ss["Normal"], fontSize=7.5, leading=9.5, textColor=INK),
        "cellh": ParagraphStyle("ch", parent=ss["Normal"], fontName="Helvetica-Bold", fontSize=7.5, leading=9.5,
                                textColor=INK),
        "note": ParagraphStyle("n", parent=ss["Normal"], fontSize=7.5, leading=10, textColor=MUTED, spaceAfter=6),
        "warn": ParagraphStyle("w", parent=ss["Normal"], fontName="Helvetica-Bold", fontSize=10, leading=13,
                               textColor=colors.HexColor("#b45309"), spaceAfter=8),
    }


def _pdf_table(t: dict, st: dict, width: float):
    data = [[Paragraph(escape(str(c)), st["cellh"]) for c in t["columns"]]]
    for r in t["rows"]:
        data.append([Paragraph(escape(str(c)), st["cell"]) for c in r])
    n = len(t["columns"])
    # Give long-text columns more room.
    lens = [max(len(str(row[i])) for row in [t["columns"]] + t["rows"]) for i in range(n)]
    longest_word = [max((len(w) for w in str(c).split()), default=4) for c in t["columns"]]
    weights = [min(max(x, longest_word[i] + 2, 6), 60) for i, x in enumerate(lens)]
    col_w = [width * w / sum(weights) for w in weights]
    tbl = Table(data, colWidths=col_w, repeatRows=1)
    tbl.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), HEAD_BG),
        ("LINEBELOW", (0, 0), (-1, 0), 0.6, INK),
        ("LINEBELOW", (0, 1), (-1, -1), 0.25, RULE),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("TOPPADDING", (0, 0), (-1, -1), 3),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
        ("LEFTPADDING", (0, 0), (-1, -1), 4),
        ("RIGHTPADDING", (0, 0), (-1, -1), 4),
    ]))
    return tbl


def _success_chart(arms: list[dict], width: float) -> Drawing | None:
    arms = [a for a in arms if a.get("success_rate") is not None]
    if not arms:
        return None
    h = 170
    d = Drawing(width, h)
    ch = VerticalBarChart()
    ch.x, ch.y, ch.width, ch.height = 40, 38, width - 60, h - 60
    ch.data = [[a["success_rate"] * 100 for a in arms]]
    ch.valueAxis.valueMin, ch.valueAxis.valueMax, ch.valueAxis.valueStep = 0, 100, 25
    ch.valueAxis.labels.fontSize = 7
    ch.categoryAxis.categoryNames = [a["label"][:44] for a in arms]
    ch.categoryAxis.labels.fontSize = 6.5
    ch.categoryAxis.labels.angle = 0
    ch.bars[0].fillColor = ACCENT
    ch.bars[0].strokeColor = None
    ch.barWidth = 6
    d.add(ch)
    n = len(arms)
    step = ch.width / n
    for i, a in enumerate(arms):
        if a.get("ci"):
            x = ch.x + step * (i + 0.5)
            y0 = ch.y + a["ci"][0] * ch.height
            y1 = ch.y + a["ci"][1] * ch.height
            d.add(Line(x, y0, x, y1, strokeColor=INK, strokeWidth=0.8))
            d.add(Line(x - 4, y0, x + 4, y0, strokeColor=INK, strokeWidth=0.8))
            d.add(Line(x - 4, y1, x + 4, y1, strokeColor=INK, strokeWidth=0.8))
    d.add(String(0, h - 12, "Success rate (%) with 95% bootstrap confidence intervals", fontSize=8, fillColor=MUTED))
    return d


def _mc_chart(hist: dict | None, width: float) -> Drawing | None:
    if not hist or not hist.get("histogram"):
        return None
    bins = hist["histogram"]
    h = 150
    d = Drawing(width, h)
    ch = VerticalBarChart()
    ch.x, ch.y, ch.width, ch.height = 40, 30, width - 60, h - 52
    ch.data = [[b["count"] for b in bins]]
    ch.categoryAxis.categoryNames = [(f"${b['from']:,.0f}" if i % 6 == 0 else "") for i, b in enumerate(bins)]
    ch.categoryAxis.labels.fontSize = 6.5
    ch.valueAxis.labels.fontSize = 7
    ch.bars[0].fillColor = colors.HexColor("#0ea5e9")
    ch.bars[0].strokeColor = None
    ch.groupSpacing = 1
    d.add(ch)
    d.add(String(0, h - 12, "Monte Carlo distribution of monthly savings (count of draws)", fontSize=8, fillColor=MUTED))
    return d


def to_pdf(content: dict) -> bytes:
    buf = io.BytesIO()
    page = landscape(A4)
    doc = SimpleDocTemplate(buf, pagesize=page, leftMargin=16 * mm, rightMargin=16 * mm, topMargin=14 * mm,
                            bottomMargin=14 * mm, title=content["title"], author="Yardstick")
    st = _styles()
    width = page[0] - 32 * mm
    gen = datetime.fromisoformat(content["generated_at"]).strftime("%d %B %Y, %H:%M UTC")

    def footer(canvas, _doc):
        canvas.saveState()
        canvas.setFont("Helvetica", 7.5)
        canvas.setFillColor(MUTED)
        canvas.drawString(16 * mm, 8 * mm, f"Yardstick · {content['title']}"[:120])
        canvas.drawRightString(page[0] - 16 * mm, 8 * mm, f"Page {canvas.getPageNumber()}")
        if content.get("simulated"):
            canvas.setFillColor(colors.HexColor("#b45309"))
            canvas.drawCentredString(page[0] / 2, 8 * mm, "SIMULATED DATA")
        canvas.restoreState()

    story = [Paragraph(escape(content["title"]), st["title"]),
             Paragraph(f"Generated {gen} · experiment {content['experiment']['id']} · "
                       + ("simulated demo data" if content.get("simulated") else source_label(content)), st["sub"])]
    for i, sec in enumerate(content["sections"]):
        if i in (3, 7):  # methodology and financial analysis start on a new page
            story.append(PageBreak())
        story.append(Paragraph(escape(sec["title"]), st["h1"]))
        for p in sec.get("paragraphs", []):
            story.append(Paragraph(escape(p), st["body"]))
        if sec.get("bullets"):
            story.append(ListFlowable([ListItem(Paragraph(escape(b), st["body"]), leftIndent=10)
                                       for b in sec["bullets"]], bulletType="bullet", start="•", leftIndent=10))
        if sec["key"] == "architecture_comparison":
            chart = _success_chart(content.get("chart", {}).get("arms", []), width * 0.7)
            if chart:
                story.append(chart)
        if sec["key"] == "annual_savings":
            chart = _mc_chart(content.get("chart", {}).get("monte_carlo"), width * 0.7)
            if chart:
                story.append(chart)
        for t in sec.get("tables", []):
            block = [Paragraph(escape(t["title"]), st["h2"]), _pdf_table(t, st, width)]
            if t.get("note"):
                block.append(Paragraph(escape(t["note"]), st["note"]))
            story.append(KeepTogether(block) if len(t["rows"]) < 14 else block[0])
            if len(t["rows"]) >= 14:
                story.extend(block[1:])
            story.append(Spacer(1, 4))
    doc.build(story, onFirstPage=footer, onLaterPages=footer)
    return buf.getvalue()


EXPORTERS = {
    "pdf": (to_pdf, "application/pdf"),
    "xlsx": (to_xlsx, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"),
    "csv": (to_csv, "text/csv; charset=utf-8"),
    "json": (to_json, "application/json"),
}
