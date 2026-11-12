"""Shared inventory-audit data and PDF renderer for the API and Telegram bot."""
from datetime import datetime, timezone
from io import BytesIO
from pathlib import Path

from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_RIGHT
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
from reportlab.pdfgen import canvas as canvas_module
try:
    import arabic_reshaper
    from bidi.algorithm import get_display
except Exception:  # pragma: no cover - optional only for minimal installs
    arabic_reshaper = None
    get_display = None

from database import C

_FONT_DIR = Path(__file__).resolve().parent / "assets" / "fonts"
FONT_PATH = str(_FONT_DIR / "NotoSansArabic-Regular.ttf") if (_FONT_DIR / "NotoSansArabic-Regular.ttf").exists() else "/usr/share/fonts/truetype/noto/NotoSansArabic-Regular.ttf"
FONT_BOLD_PATH = str(_FONT_DIR / "NotoSansArabic-Bold.ttf") if (_FONT_DIR / "NotoSansArabic-Bold.ttf").exists() else "/usr/share/fonts/truetype/noto/NotoSansArabic-Bold.ttf"
try:
    pdfmetrics.registerFont(TTFont("InventoryArabic", FONT_PATH))
    pdfmetrics.registerFont(TTFont("InventoryArabicBold", FONT_BOLD_PATH))
except Exception:
    pass
FONT = "InventoryArabic"
FONT_BOLD = "InventoryArabicBold"

class _NumberedCanvas(canvas_module.Canvas):
    def __init__(self, *args, **kwargs):
        canvas_module.Canvas.__init__(self, *args, **kwargs)
        self._saved_page_states = []
    def showPage(self):
        self._saved_page_states.append(dict(self.__dict__))
        self._startPage()
    def save(self):
        total = len(self._saved_page_states)
        for state in self._saved_page_states:
            self.__dict__.update(state)
            self._draw_footer(total)
            canvas_module.Canvas.showPage(self)
        canvas_module.Canvas.save(self)
    def _draw_footer(self, total):
        self.saveState(); self.setFont(FONT, 8); self.setFillColor(colors.grey)
        page_width, _ = self._pagesize
        self.drawCentredString(page_width / 2, 4 * mm, _rtl(f"صفحة {self._pageNumber} من {total}"))
        self.restoreState()


def _barcodes(db, product_ids):
    """Load barcodes in one query; N+1 queries made large audits very slow."""
    rows = list(db[C.barcodes].find({"product_id": {"$in": list(product_ids)}}, {"product_id": 1, "barcode": 1, "is_primary": 1}))
    result = {}
    for row in rows:
        pid = row.get("product_id")
        if pid not in result or row.get("is_primary", False):
            result[pid] = row.get("barcode") or "—"
    return result


def build_inventory_snapshot(db, *, audit_no, actor_name, branch="ميني ماركت الفنية", actual_by_product=None, created_at=None):
    created_at = created_at or datetime.now(timezone.utc)
    actual_by_product = actual_by_product or {}
    rows = []
    products = list(db[C.products].find({"deleted_at": None, "is_active": True}).sort("name", 1))
    barcode_by_product = _barcodes(db, [product["_id"] for product in products])
    for index, product in enumerate(products, 1):
        pid = product["_id"]
        system_qty = float(product.get("current_stock", 0) or 0)
        actual = actual_by_product.get(pid, system_qty)
        rows.append({
            "line_no": index,
            "product_id": pid,
            "barcode": barcode_by_product.get(pid, "—"),
            "name": product.get("name", "—"),
            "unit": product.get("unit", "piece"),
            "pieces_per_carton": int(product.get("pieces_per_carton", 1) or 1),
            "actual_quantity": float(actual),
            "system_quantity": system_qty,
            "unit_cost": float(product.get("cost_price", 0) or 0),
            "system_cost_value": round(system_qty * float(product.get("cost_price", 0) or 0), 2),
        })
    return {
        "audit_no": audit_no, "created_at": created_at, "branch": branch,
        "actor_name": actor_name, "notes": "", "rows": rows,
        "total_items": len(rows),
        "total_actual": sum(r["actual_quantity"] for r in rows),
        "total_system": sum(r["system_quantity"] for r in rows),
        "total_cost_value": sum(r["system_cost_value"] for r in rows),
    }


def _p(text, style):
    value = str(text)
    if arabic_reshaper and get_display and any("\u0600" <= ch <= "\u06ff" for ch in value):
        value = get_display(arabic_reshaper.reshape(value))
    return Paragraph(value.replace("&", "&amp;"), style)


def _rtl(text):
    value = str(text)
    if arabic_reshaper and get_display and any("\u0600" <= ch <= "\u06ff" for ch in value):
        return get_display(arabic_reshaper.reshape(value))
    return value


def render_inventory_pdf(snapshot):
    out = BytesIO()
    page = landscape(A4)
    doc = SimpleDocTemplate(out, pagesize=page, rightMargin=8 * mm, leftMargin=8 * mm, topMargin=7 * mm, bottomMargin=10 * mm, title="جرد المخزون - ميني ماركت الفنية")
    styles = getSampleStyleSheet()
    normal = ParagraphStyle("InventoryNormal", parent=styles["Normal"], fontName=FONT, fontSize=8.2, leading=9.8, alignment=TA_RIGHT, spaceAfter=0, spaceBefore=0)
    bold = ParagraphStyle("InventoryBold", parent=normal, fontName=FONT_BOLD, fontSize=8.8, leading=10.5, spaceAfter=0, spaceBefore=0)
    title = ParagraphStyle("InventoryTitle", parent=bold, fontSize=16, leading=18, alignment=TA_RIGHT, textColor=colors.white)
    subtitle = ParagraphStyle("InventorySubtitle", parent=normal, fontSize=8.5, leading=10.5, alignment=TA_RIGHT, textColor=colors.HexColor("#334155"))
    label = ParagraphStyle("InventoryLabel", parent=normal, fontSize=8.2, leading=9.8, alignment=TA_CENTER, textColor=colors.HexColor("#1e293b"))
    value = ParagraphStyle("InventoryValue", parent=bold, fontSize=13, leading=15, alignment=TA_CENTER, textColor=colors.HexColor("#0f2948"))
    story = []

    brand = Table([[_p("M", ParagraphStyle("InventoryLogo", parent=bold, fontSize=18, alignment=TA_CENTER, textColor=colors.HexColor("#0f172a"))), _p("ميني ماركت الفنية\nنظام إدارة الميني ماركت", ParagraphStyle("InventoryBrand", parent=bold, fontSize=10, leading=12, textColor=colors.white))]], colWidths=[17 * mm, 72 * mm], rowHeights=[17 * mm])
    brand.setStyle(TableStyle([("BACKGROUND", (0, 0), (0, 0), colors.HexColor("#f59e0b")), ("BACKGROUND", (1, 0), (1, 0), colors.HexColor("#0f172a")), ("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("LEFTPADDING", (0, 0), (-1, -1), 7), ("RIGHTPADDING", (0, 0), (-1, -1), 7)]))
    title_box = Table([[brand, _p("كشف جرد المخزون", title)]], colWidths=[92 * mm, 177 * mm], rowHeights=[17 * mm])
    title_box.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#0f172a")), ("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("LEFTPADDING", (0, 0), (-1, -1), 9), ("RIGHTPADDING", (0, 0), (-1, -1), 9)]))
    story.extend([title_box, Table([[""]], colWidths=[269 * mm], rowHeights=[2 * mm], style=TableStyle([("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#f59e0b"))])), Spacer(1, 3 * mm)])

    dt = snapshot["created_at"].astimezone(timezone.utc)
    meta = [[_p("رقم الجرد", bold), _p(snapshot["audit_no"], normal), _p("التاريخ والوقت", bold), _p(dt.strftime("%Y-%m-%d %H:%M UTC"), normal)],
            [_p("المستودع / الفرع", bold), _p(snapshot["branch"], normal), _p("مسؤول الجرد", bold), _p(snapshot["actor_name"], normal)]]
    meta_table = Table(meta, colWidths=[27*mm, 76*mm, 27*mm, 76*mm], rowHeights=[7*mm, 7*mm])
    meta_table.setStyle(TableStyle([("GRID", (0,0), (-1,-1), .35, colors.HexColor("#cbd5e1")), ("BACKGROUND", (0,0), (-1,-1), colors.HexColor("#f8fafc")), ("VALIGN", (0,0), (-1,-1), "MIDDLE"), ("LEFTPADDING", (0,0), (-1,-1), 4), ("RIGHTPADDING", (0,0), (-1,-1), 4)]))
    story += [meta_table, Spacer(1, 3 * mm)]

    total_cost = float(snapshot.get("total_cost_value", sum(float(r.get("system_cost_value", float(r.get("system_quantity", 0) or 0) * float(r.get("unit_cost", 0) or 0))) for r in snapshot["rows"])))
    total_pieces = float(snapshot.get("total_system", 0) or 0)
    total_cartons = sum(float(r.get("system_quantity", 0) or 0) / max(int(r.get("pieces_per_carton", 1) or 1), 1) for r in snapshot["rows"])
    kpis = [[_p("عدد الأصناف", label), _p("إجمالي القطع", label), _p("الكراتين المكافئة", label), _p("قيمة المخزون بالتكلفة", label)], [_p(f"{snapshot['total_items']:,}", value), _p(f"{total_pieces:,.2f}", value), _p(f"{total_cartons:,.2f}", value), _p(f"{total_cost:,.2f} ر.ي", value)]]
    kpi_table = Table(kpis, colWidths=[67.25 * mm] * 4, rowHeights=[6 * mm, 10 * mm])
    kpi_table.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), colors.white), ("GRID", (0, 0), (-1, -1), .35, colors.HexColor("#cbd5e1")), ("BACKGROUND", (0, 1), (-1, 1), colors.HexColor("#fef3c7")), ("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("LEFTPADDING", (0, 0), (-1, -1), 3), ("RIGHTPADDING", (0, 0), (-1, -1), 3)]))
    story += [kpi_table, Spacer(1, 3 * mm)]

    headers = ["م", "كود المنتج / الباركود", "اسم المنتج", "الوحدة", "قطعة/كرتون", "عدد القطع", "عدد الكراتين المكافئة", "تكلفة الوحدة", "قيمة التكلفة"]
    data = [[_p(h, bold) for h in headers]]
    for row in snapshot["rows"]:
        ppc = max(int(row.get("pieces_per_carton", 1) or 1), 1)
        pieces = float(row.get("system_quantity", 0) or 0)
        cartons = pieces / ppc
        value = float(row.get("system_cost_value", pieces * float(row.get("unit_cost", 0) or 0)) or 0)
        data.append([_p(row["line_no"], normal), _p(row["barcode"], normal), _p(row["name"], bold), _p(row["unit"], normal), _p(ppc, normal), _p(f'{pieces:,.2f}', normal), _p(f'{cartons:,.2f}', normal), _p(f'{float(row.get("unit_cost", 0) or 0):,.2f}', normal), _p(f'{value:,.2f}', normal)])
    # A4 landscape printable width is about 285 mm after margins.
    table = Table(data, colWidths=[9*mm, 31*mm, 72*mm, 18*mm, 22*mm, 27*mm, 29*mm, 32*mm, 38*mm], repeatRows=1, splitByRow=1, rowSplitRange=(1, -1))
    table.setStyle(TableStyle([("BACKGROUND", (0,0), (-1,0), colors.HexColor("#0b2340")), ("TEXTCOLOR", (0,0), (-1,0), colors.white), ("GRID", (0,0), (-1,-1), .35, colors.HexColor("#94a3b8")), ("VALIGN", (0,0), (-1,-1), "MIDDLE"), ("ALIGN", (0,0), (-1,-1), "RIGHT"), ("ROWBACKGROUNDS", (0,1), (-1,-1), [colors.white, colors.HexColor("#eef4f8")]), ("FONTNAME", (0,0), (-1,-1), FONT), ("LEFTPADDING", (0,0), (-1,-1), 2.2), ("RIGHTPADDING", (0,0), (-1,-1), 2.2), ("TOPPADDING", (0,0), (-1,-1), 2.2), ("BOTTOMPADDING", (0,0), (-1,-1), 2.2)]))
    story += [table, Spacer(1, 2 * mm), _p("ملاحظات الجرد: " + (snapshot.get("notes") or "—"), normal)]
    signatures = [[_p("مسؤول الجرد", bold), _p("المراجع", bold), _p("مدير النظام", bold)], [_p("الاسم: __________  التوقيع: __________  التاريخ: ______", normal), _p("الاسم: __________  التوقيع: __________  التاريخ: ______", normal), _p("الاسم: __________  التوقيع: __________  التاريخ: ______", normal)]]
    story.append(Table(signatures, colWidths=[82*mm, 82*mm, 82*mm], rowHeights=[5*mm, 8*mm], style=[("GRID", (0,0), (-1,-1), .25, colors.grey), ("VALIGN", (0,0), (-1,-1), "MIDDLE"), ("LEFTPADDING", (0,0), (-1,-1), 2), ("RIGHTPADDING", (0,0), (-1,-1), 2)]))
    doc.build(story, canvasmaker=_NumberedCanvas)
    return out.getvalue()
