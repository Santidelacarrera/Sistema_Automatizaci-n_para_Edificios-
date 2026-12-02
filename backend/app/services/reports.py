"""Documentos de consulta contable; no son documentos tributarios electrónicos."""
from html import escape
from io import BytesIO

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle


def _calcular_anchos(cabecera, filas, usable_w: float) -> list[float] | None:
    n_cols = len(cabecera) if cabecera else (len(filas[0]) if filas else 0)
    if n_cols <= 0:
        return None
    pesos = [max(6, min(48, len(str(cabecera[i])) if i < len(cabecera) else 8)) for i in range(n_cols)]
    for fila in filas[:40]:
        for i in range(min(n_cols, len(fila))):
            pesos[i] = max(pesos[i], min(48, len(str(fila[i]))))
    total = sum(pesos) or n_cols
    min_w = min(48.0, usable_w / n_cols)
    sobrante = max(0.0, usable_w - min_w * n_cols)
    return [min_w + sobrante * (p / total) for p in pesos]


def pdf(titulo, subtitulo, cabecera, filas, notas=()):
    buffer = BytesIO()
    styles = getSampleStyleSheet()
    def p(texto):
        return Paragraph(escape("" if texto is None else str(texto)), styles["BodyText"])
    content = [Paragraph(escape("" if titulo is None else str(titulo)), styles["Title"]), p(subtitulo), Spacer(1, 18)]
    usable_w = A4[0] - 72
    col_widths = _calcular_anchos(cabecera, filas, usable_w)
    tabla = Table([[p(c) for c in cabecera]] + [[p(c) for c in fila] for fila in filas],
                  colWidths=col_widths, repeatRows=1, splitInRow=1, hAlign="LEFT")
    tabla.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#e7efe9")),
                              ("GRID", (0, 0), (-1, -1), .25, colors.HexColor("#a8b8ac")),
                              ("VALIGN", (0, 0), (-1, -1), "TOP"),
                              ("TOPPADDING", (0, 0), (-1, -1), 7), ("BOTTOMPADDING", (0, 0), (-1, -1), 7)]))
    content.append(tabla)
    for nota in notas:
        content.extend([Spacer(1, 12), p(nota)])
    SimpleDocTemplate(buffer, pagesize=A4, rightMargin=30, leftMargin=30, title=titulo).build(content)
    return buffer.getvalue()
