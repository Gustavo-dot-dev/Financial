"""Exportação de tabelas de relatório respeitando os filtros já aplicados na interface."""
from __future__ import annotations

from html import escape
from io import BytesIO

import pandas as pd
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER
from reportlab.lib.pagesizes import landscape, A4
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle


def _spreadsheet_safe(frame: pd.DataFrame) -> pd.DataFrame:
    """Evita que texto controlado pelo usuário seja interpretado como fórmula ao abrir a planilha."""
    safe = frame.copy()
    dangerous = ("=", "+", "-", "@", "\t", "\r")
    for column in safe.columns:
        safe[column] = safe[column].map(
            lambda value: "'" + value if isinstance(value, str) and value.startswith(dangerous) else value
        )
    safe.columns = ["'" + name if str(name).startswith(dangerous) else name for name in safe.columns]
    return safe


def csv_bytes(frame: pd.DataFrame) -> bytes:
    return _spreadsheet_safe(frame).to_csv(index=False).encode("utf-8-sig")


def excel_bytes(frame: pd.DataFrame, sheet_name: str = "Relatório") -> bytes:
    output = BytesIO()
    safe_name = sheet_name[:31] or "Relatório"
    with pd.ExcelWriter(output, engine="openpyxl") as writer:
        _spreadsheet_safe(frame).to_excel(writer, index=False, sheet_name=safe_name)
        sheet = writer.sheets[safe_name]
        sheet.freeze_panes = "A2"
        sheet.auto_filter.ref = sheet.dimensions
        for cells in sheet.columns:
            width = min(max(max(len(str(cell.value or "")) for cell in cells) + 2, 12), 42)
            sheet.column_dimensions[cells[0].column_letter].width = width
    return output.getvalue()


def pdf_bytes(frame: pd.DataFrame, title: str, subtitle: str = "",
              empty_message: str = "Sem registros para os filtros selecionados.") -> bytes:
    output = BytesIO()
    doc = SimpleDocTemplate(output, pagesize=landscape(A4), rightMargin=12*mm, leftMargin=12*mm,
                            topMargin=13*mm, bottomMargin=13*mm, title=title)
    styles = getSampleStyleSheet()
    title_style = ParagraphStyle("ReportTitle", parent=styles["Title"], alignment=TA_CENTER, textColor=colors.HexColor("#066344"))
    cell_style = ParagraphStyle("Cell", parent=styles["BodyText"], fontName="Helvetica", fontSize=7.5, leading=9)
    story = [Paragraph(escape(title), title_style)]
    if subtitle:
        story.extend([Spacer(1, 3*mm), Paragraph(escape(subtitle), styles["Normal"])])
    story.append(Spacer(1, 5*mm))
    rows = [[Paragraph(f"<b>{escape(str(column))}</b>", cell_style) for column in frame.columns]]
    for row in frame.itertuples(index=False, name=None):
        rows.append([Paragraph(escape("" if pd.isna(value) else str(value)), cell_style) for value in row])
    if len(rows) == 1:
        rows.append([Paragraph(escape(empty_message), cell_style)] + [""] * max(0, len(frame.columns)-1))
    widths = [doc.width / max(len(frame.columns), 1)] * max(len(frame.columns), 1)
    table = Table(rows, colWidths=widths, repeatRows=1, hAlign="LEFT")
    table.setStyle(TableStyle([
        ("BACKGROUND", (0,0), (-1,0), colors.HexColor("#e7f1eb")),
        ("TEXTCOLOR", (0,0), (-1,0), colors.HexColor("#14231c")),
        ("GRID", (0,0), (-1,-1), .35, colors.HexColor("#cbd5ce")),
        ("VALIGN", (0,0), (-1,-1), "TOP"),
        ("LEFTPADDING", (0,0), (-1,-1), 5),
        ("RIGHTPADDING", (0,0), (-1,-1), 5),
        ("TOPPADDING", (0,0), (-1,-1), 4),
        ("BOTTOMPADDING", (0,0), (-1,-1), 4),
        ("ROWBACKGROUNDS", (0,1), (-1,-1), [colors.white, colors.HexColor("#f5f8f6")]),
    ]))
    story.append(table)
    doc.build(story)
    return output.getvalue()
