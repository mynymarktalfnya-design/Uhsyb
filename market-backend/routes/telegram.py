"""Telegram reporting bot for the Uhsyb mini-market.

The module intentionally uses Telegram's HTTPS Bot API directly so it does not
require a long-running polling worker. Telegram posts updates to the webhook.
"""
from __future__ import annotations

import io
import logging
import os
import unicodedata
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import requests
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field

from database import C, db, get_db
from inventory_audit_report import build_inventory_snapshot, render_inventory_pdf
from routes.supplier_accounts import supplier_statement, supplier_summary_statement
from utils.time import day_range_utc, month_range_utc
from utils.deps import get_current_user, require_admin

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/telegram", tags=["telegram"])
scheduled_router = APIRouter(prefix="/api/scheduled", tags=["scheduled"])

YEMEN_TZ = ZoneInfo("Asia/Aden")
TELEGRAM_API = "https://api.telegram.org/bot{}/{}"
_command_menu_cleared = False

BUTTONS = {
    "sales_today": "📈 مبيعات اليوم",
    "sales_month": "📈 مبيعات الشهر",
    "purchases_today": "💰 مشتريات اليوم",
    "purchases_month": "💰 مشتريات الشهر",
    "expenses_today": "💸 مصروفات اليوم",
    "expenses_month": "💸 مصروفات الشهر",
    "low_stock": "📦 المخزون المنخفض",
    "inventory": "📊 جرد المخزون",
    "supplier_statements": "📒 كشوف التجار",
    "help": "❓ مساعدة",
    "home": "🏠 القائمة الرئيسية",
}


def _token() -> str:
    return os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()


def _chat_id() -> str:
    # Support the canonical name and the legacy project setting name.
    return (
        os.environ.get("TELEGRAM_CHAT_ID", "").strip()
        or os.environ.get("TELEGRAMCHATID", "").strip()
    )


class OfflineSyncNotice(BaseModel):
    success: int = Field(ge=1, le=10000)
    failed: int = Field(default=0, ge=0, le=10000)
    device: str | None = Field(default=None, max_length=80)


def _api(method: str, **kwargs: Any) -> dict:
    token = _token()
    if not token:
        raise RuntimeError("TELEGRAM_BOT_TOKEN is not configured")
    response = requests.post(
        TELEGRAM_API.format(token, method),
        timeout=25,
        **kwargs,
    )
    response.raise_for_status()
    body = response.json()
    if not body.get("ok"):
        raise RuntimeError(body.get("description", "Telegram API error"))
    return body


def _keyboard() -> dict:
    """Use inline buttons so Telegram does not replace the message composer."""
    def button(key: str) -> dict:
        return {"text": BUTTONS[key], "callback_data": f"/{key}"}

    return {
        "inline_keyboard": [
            [button("sales_today"), button("sales_month")],
            [button("purchases_today"), button("purchases_month")],
            [button("expenses_today"), button("expenses_month")],
            [button("low_stock"), button("inventory")],
            [button("supplier_statements"), button("help")],
            [button("home")],
        ]
    }


def _supplier_keyboard() -> dict:
    suppliers = list(db[C.suppliers].find(
        {"deleted_at": None}, {"name": 1, "phone": 1}
    ).sort("name", 1).limit(100))
    rows = []
    for supplier in suppliers:
        supplier_id = str(supplier.get("_id") or "")
        if not supplier_id:
            continue
        name = str(supplier.get("name") or "تاجر بدون اسم")[:34]
        rows.append([
            {"text": f"{name} — تفصيلي", "callback_data": f"supplier:{supplier_id}:detail"},
            {"text": f"{name} — مختصر", "callback_data": f"supplier:{supplier_id}:summary"},
        ])
    return {"inline_keyboard": rows}


def _send_supplier_menu(chat_id: str) -> None:
    suppliers = list(db[C.suppliers].find({"deleted_at": None}, {"_id": 1}).limit(1))
    if not suppliers:
        send_message("لا يوجد تجار مسجلون في النظام.", chat_id, with_menu=True)
        return
    _api("sendMessage", json={
        "chat_id": str(chat_id),
        "text": "اختر التاجر ثم نوع الكشف المطلوب:",
        "reply_markup": _supplier_keyboard(),
    })


def _supplier_statement_pdf(supplier: dict, report_kind: str) -> bytes:
    """Render the same branded A4-landscape statement structure used by the UI."""
    from reportlab.lib import colors
    from reportlab.lib.enums import TA_CENTER, TA_RIGHT
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import mm
    from reportlab.platypus import (HRFlowable, Paragraph, SimpleDocTemplate, Spacer,
                                    Table, TableStyle)

    dark = colors.HexColor("#0f172a")
    amber = colors.HexColor("#f59e0b")
    green = colors.HexColor("#10b981")
    red = colors.HexColor("#dc2626")
    slate = colors.HexColor("#64748b")
    light = colors.HexColor("#f8fafc")
    border = colors.HexColor("#e2e8f0")
    font_path = os.environ.get("TELEGRAM_PDF_FONT", "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf")
    font = "Helvetica"
    if Path(font_path).exists():
        from reportlab.pdfbase import pdfmetrics
        from reportlab.pdfbase.ttfonts import TTFont
        pdfmetrics.registerFont(TTFont("UhsybFont", font_path))
        font = "UhsybFont"

    styles = getSampleStyleSheet()
    def p(value, size=8.5, color=dark, bold=False, align=TA_RIGHT, leading=None):
        text = _rtl(str(value if value not in (None, "") else "—"))
        return Paragraph(text, ParagraphStyle(
            "uhsyb", parent=styles["Normal"], fontName=font, fontSize=size,
            leading=leading or size * 1.35, textColor=color, alignment=align,
        ))

    def money_value(value):
        return f"{_money(value)} ر.ي"

    name = str(supplier.get("name") or "تاجر بدون اسم")
    phone = str(supplier.get("phone") or "—")
    address = str(supplier.get("address") or "صنعاء - شارع حدة - جوار معهد الفنية")
    story = []

    if report_kind == "detail":
        statement = supplier_statement(str(supplier["_id"]), None, None, db, None)
        summary = statement.get("summary", {})
        closing = statement.get("closing_balance", 0)
        title = "كشف حساب تاجر تفصيلي"
        meta = [
            [p("التاجر", 8, slate), p(name, 9.5, dark, True), p("الهاتف", 8, slate), p(phone, 9.5)],
            [p("العنوان", 8, slate), p(address, 8.5), p("الفترة", 8, slate), p("جميع المعاملات", 8.5)],
            [p("الرصيد الافتتاحي", 8, slate), p(money_value(statement.get("opening_balance", 0)), 8.5, dark, True), p("الحالة", 8, slate), p("مسدد بالكامل" if abs(float(closing)) < 0.01 else "متبقي على الحساب", 8.5, green if abs(float(closing)) < 0.01 else red, True)],
        ]
        kpis = [
            ("إجمالي المشتريات", summary.get("total_invoices", 0), red),
            ("إجمالي المدفوع", summary.get("total_paid", 0), green),
            ("مدفوع عند التوريد", summary.get("paid_on_invoices", 0), colors.HexColor("#0ea5e9")),
            ("آجل الفواتير", summary.get("invoice_credit_remaining", 0), colors.HexColor("#7c3aed")),
            ("إجمالي المرتجعات", summary.get("total_returns", 0), amber),
            ("الرصيد النهائي", closing, green if abs(float(closing)) < 0.01 else red),
        ]
        headers = ["الرصيد", "دائن", "مدين", "المسجل بواسطة", "البيان", "التاجر", "رقم العملية", "التاريخ"]
        rows = [[p("الرصيد الافتتاحي", 8, slate), "—", money_value(statement.get("opening_balance", 0)), "—", p("رصيد افتتاحي", 8.5, dark, True), p(name, 8.5), "—", "—"]]
        for entry in statement.get("entries", []):
            created = entry.get("date")
            when = created.astimezone(YEMEN_TZ).strftime("%Y-%m-%d %H:%M") if isinstance(created, datetime) else "—"
            desc = str(entry.get("description") or entry.get("type") or "—")
            extras = []
            if entry.get("payment_method"): extras.append(str(entry["payment_method"]))
            if entry.get("supplier_invoice_no"): extras.append(f"رقم فاتورة التاجر: {entry['supplier_invoice_no']}")
            if entry.get("remaining", 0) > 0: extras.append(f"متبقي الفاتورة: {money_value(entry['remaining'])}")
            if entry.get("reason"): extras.append(f"السبب: {entry['reason']}")
            item_lines = []
            for item in entry.get("items") or []:
                item_lines.append(f"{item.get('product_name') or '—'} — {item.get('quantity', 0):g} — {money_value(item.get('total', 0))}")
            if item_lines: extras.append("تفاصيل الأصناف: " + "؛ ".join(item_lines))
            if entry.get("notes"): extras.append(f"ملاحظة: {entry['notes']}")
            # Keep the reportlab paragraph plain text; shaping Arabic around
            # HTML break tags can produce malformed paragraph markup.
            desc_html = desc + (" — " + " — ".join(extras) if extras else "")
            rows.append([
                p(money_value(entry.get("balance", 0)), 8.5, dark, True),
                p(money_value(entry.get("credit", 0)) if entry.get("credit", 0) else "—", 8.5, green if entry.get("credit", 0) else slate, True, TA_CENTER),
                p(money_value(entry.get("debit", 0)) if entry.get("debit", 0) else "—", 8.5, red if entry.get("debit", 0) else slate, True, TA_CENTER),
                p(entry.get("created_by_name") or "—", 7.5, dark, True, TA_CENTER),
                p(desc_html, 7.5), p(name, 7.5), p(entry.get("op_no") or "—", 7.5, slate, False, TA_CENTER), p(when, 7.5, slate, False, TA_CENTER),
            ])
        rows.append([p(money_value(closing), 9, dark, True), "—", "—", "—", p("الرصيد الختامي", 9, dark, True), "—", "—", "—"])
        filename_suffix = "detail"
    else:
        statement = supplier_summary_statement(str(supplier["_id"]), None, None, db, None)
        summary = statement.get("summary", {})
        title = "ملخص كشف حساب تاجر"
        meta = [
            [p("اسم التاجر", 8, slate), p(name, 9.5, dark, True), p("العنوان", 8, slate), p(address, 8.5)],
            [p("رقم الجوال", 8, slate), p(phone, 8.5), p("رقم الكشف", 8, slate), p(statement.get("report_no") or "—", 8.5, dark, True)],
            [p("تاريخ الإصدار", 8, slate), p(statement.get("issued_at") or "—", 8.5), p("الفترة", 8, slate), p("كل المعاملات", 8.5)],
        ]
        kpis = [
            ("إجمالي فواتير الشراء", summary.get("total_invoices", 0), red),
            ("إجمالي الدفعات للتاجر", summary.get("total_payments", 0), green),
            ("المستحق للتاجر", summary.get("balance", 0), colors.HexColor("#7c3aed")),
        ]
        headers = ["الرصيد", "المبلغ", "رقم الدفعة", "رقم الفاتورة", "نوع الحركة", "تاريخ الحركة"]
        rows = []
        for movement in statement.get("movements", []):
            created = movement.get("date")
            when = created.astimezone(YEMEN_TZ).strftime("%Y-%m-%d %H:%M") if isinstance(created, datetime) else "—"
            is_payment = movement.get("movement_type") == "دفعة للتاجر"
            rows.append([
                p(money_value(movement.get("balance_after", 0)), 8.5, red if float(movement.get("balance_after", 0)) < 0 else dark, True, TA_CENTER),
                p(money_value(movement.get("amount", 0)), 8.5, green if is_payment else red, True, TA_CENTER),
                p(movement.get("payment_no") or "—", 7.5, slate, False, TA_CENTER),
                p(movement.get("invoice_no") or "—", 7.5, slate, False, TA_CENTER),
                p(movement.get("movement_type") or "—", 8, green if is_payment else red, True, TA_CENTER),
                p(when, 7.5, slate, False, TA_CENTER),
            ])
        if not rows:
            rows.append([p("لا توجد حركات في الفترة المحددة", 9, slate, False, TA_CENTER), "", "", "", "", ""])
        filename_suffix = "summary"

    # Branded header: same dark store banner, amber rule, metadata, KPI cards, then ledger.
    logo = Table([[p("M", 18, dark, True, TA_CENTER)]], colWidths=[16 * mm], rowHeights=[16 * mm])
    logo.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), amber), ("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("BOX", (0, 0), (-1, -1), 0, amber)]))
    brand = Table([[logo, p("ميني ماركت الفنية — نظام إدارة الميني ماركت", 10, colors.white, True)]], colWidths=[18 * mm, 70 * mm])
    brand.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), dark), ("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("LEFTPADDING", (0, 0), (-1, -1), 8), ("RIGHTPADDING", (0, 0), (-1, -1), 8)]))
    title_table = Table([[brand, p(f"{title} — هاتف: 779008092", 12, colors.white, True, TA_RIGHT)]], colWidths=[100 * mm, 160 * mm])
    title_table.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), dark), ("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("LEFTPADDING", (0, 0), (-1, -1), 10), ("RIGHTPADDING", (0, 0), (-1, -1), 10)]))
    story.extend([title_table, HRFlowable(width="100%", thickness=4, color=amber, spaceBefore=0, spaceAfter=10), Table(meta, colWidths=[28 * mm, 80 * mm, 28 * mm, 80 * mm], style=TableStyle([("GRID", (0, 0), (-1, -1), .3, border), ("BACKGROUND", (0, 0), (-1, -1), light), ("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("LEFTPADDING", (0, 0), (-1, -1), 6), ("RIGHTPADDING", (0, 0), (-1, -1), 6)])), Spacer(1, 8)])
    kpi_cells = []
    for label, value, color in kpis:
        cell = Table([[p(label, 7, colors.white, False, TA_CENTER)], [p(money_value(value), 11, colors.white, True, TA_CENTER)]], colWidths=[40 * mm], rowHeights=[8 * mm, 12 * mm])
        cell.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), color), ("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("LEFTPADDING", (0, 0), (-1, -1), 4), ("RIGHTPADDING", (0, 0), (-1, -1), 4)]))
        kpi_cells.append(cell)
    story.extend([Table([kpi_cells], colWidths=[40 * mm] * len(kpi_cells), style=TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 3), ("RIGHTPADDING", (0, 0), (-1, -1), 3)])), Spacer(1, 10)])

    table_data = [[p(h, 8, colors.white, True, TA_CENTER) for h in headers]] + rows
    column_widths = ([30, 28, 28, 37, 65, 32, 35, 40] if report_kind == "detail" else [35, 38, 35, 40, 45, 60])
    ledger = Table(table_data, repeatRows=1, colWidths=[width * mm for width in column_widths])
    ledger_style = [
        ("BACKGROUND", (0, 0), (-1, 0), dark), ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("GRID", (0, 0), (-1, -1), .3, border), ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("LEFTPADDING", (0, 0), (-1, -1), 4), ("RIGHTPADDING", (0, 0), (-1, -1), 4),
    ]
    for idx in range(1, len(table_data)):
        ledger_style.append(("BACKGROUND", (0, idx), (-1, idx), colors.white if idx % 2 else light))
    ledger.setStyle(TableStyle(ledger_style))
    story.append(ledger)
    if report_kind == "summary":
        story.append(Spacer(1, 8))
        story.append(Table([[p("المبالغ المدفوعة للتاجر مستقلة عن قيمة الفاتورة الأصلية ولا تُخصم منها داخل الجدول.", 8, slate, False, TA_RIGHT)]], colWidths=[260 * mm], style=TableStyle([("BACKGROUND", (0, 0), (-1, -1), light), ("BOX", (0, 0), (-1, -1), .5, border), ("PADDING", (0, 0), (-1, -1), 8)])))
    story.extend([Spacer(1, 8), p("ميني ماركت الفنية — هاتف: 779008092 — تم إنشاء الكشف آلياً من النظام", 7, slate, False, TA_CENTER)])
    stream = io.BytesIO()
    doc = SimpleDocTemplate(stream, pagesize=landscape(A4), rightMargin=12 * mm, leftMargin=12 * mm, topMargin=10 * mm, bottomMargin=10 * mm)
    doc.build(story)
    return stream.getvalue()


def _supplier_report_pdf(supplier_id: str, report_kind: str) -> tuple[bytes, str, str]:
    supplier = db[C.suppliers].find_one({"_id": supplier_id, "deleted_at": None})
    if not supplier:
        raise ValueError("التاجر غير موجود")
    content = _render_original_supplier_pdf(supplier, report_kind)
    name = str(supplier.get("name") or "supplier").replace(" ", "_")
    label = "كشف حساب تاجر تفصيلي" if report_kind == "detail" else "ملخص كشف حساب تاجر"
    return content, f"statement_{name}_{report_kind}.pdf", label


def _send_supplier_report(chat_id: str, supplier_id: str, report_kind: str) -> None:
    filename = None
    try:
        content, filename, caption = _supplier_report_pdf(supplier_id, report_kind)
        send_document(content, filename, f"✅ {caption}", chat_id)
        _record_report_delivery(
            kind=f"supplier_{report_kind}", period="all", report_format="pdf",
            chat_id=chat_id, status="success", filename=filename,
        )
    except Exception as exc:
        _record_report_delivery(
            kind=f"supplier_{report_kind}", period="all", report_format="pdf",
            chat_id=chat_id, status="failed", filename=filename, error=exc,
        )
        raise
    _send_supplier_menu(chat_id)


def _clear_command_menu() -> None:
    """Remove Telegram's slash-command suggestions; reports use inline buttons only."""
    global _command_menu_cleared
    if _command_menu_cleared:
        return
    try:
        _api("deleteMyCommands", json={})
        _command_menu_cleared = True
    except Exception:
        logger.warning("Unable to clear Telegram command menu", exc_info=True)


def send_message(text: str, chat_id: str | None = None, with_menu: bool = False) -> dict:
    target = str(chat_id or _chat_id())
    if not target:
        raise RuntimeError("TELEGRAM_CHAT_ID is not configured")
    if with_menu:
        _clear_command_menu()
        # Remove the legacy persistent Reply Keyboard left by older bot versions.
        # The visible menu is sent below as an Inline Keyboard inside the message.
        try:
            _api("sendMessage", json={
                "chat_id": target,
                "text": "\u2063",
                "disable_notification": True,
                "reply_markup": {"remove_keyboard": True},
            })
        except Exception:
            # Keyboard cleanup is best-effort; it must never block the real menu.
            logger.warning("Unable to remove Telegram legacy reply keyboard", exc_info=True)
    payload: dict[str, Any] = {"chat_id": target, "text": text}
    if with_menu:
        payload["reply_markup"] = _keyboard()
    return _api("sendMessage", json=payload)


def send_return_notification(return_data: dict) -> dict:
    """Send a detailed final-sale-return notice and persist its delivery result."""
    target = _chat_id()
    if not target:
        raise RuntimeError("TELEGRAM_CHAT_ID is not configured")

    wallet_labels = {
        "jaib": "جيب",
        "fluusak": "فلوسك",
        "hasib": "حاسب",
    }
    created_at = return_data.get("created_at")
    when = (
        created_at.astimezone(YEMEN_TZ).strftime("%Y-%m-%d %H:%M")
        if isinstance(created_at, datetime) else "—"
    )
    item_lines = []
    for item in return_data.get("items") or []:
        item_lines.append(
            f"• {item.get('product_name') or '—'} — "
            f"الكمية: {item.get('quantity', 0):g} — "
            f"القيمة: {_money(item.get('refund_amount', 0))} ر.ي"
        )
    items_text = "\n".join(item_lines) or "• لا توجد تفاصيل أصناف"
    payment_method = str(return_data.get("payment_method") or "cash")
    wallet_method = return_data.get("wallet_method")
    wallet_deducted = float(return_data.get("wallet_deducted", 0) or 0)
    if wallet_method:
        wallet_text = (
            f"المبلغ المخصوم من محفظة {wallet_labels.get(wallet_method, wallet_method)}: "
            f"{_money(wallet_deducted)} ر.ي\n"
            f"صافي رصيد المحفظة بعد المرتجع: "
            f"{_money(return_data.get('wallet_balance_after', 0))} ر.ي"
        )
    else:
        wallet_text = f"المبلغ المردود نقدًا: {_money(return_data.get('total', 0))} ر.ي"

    text = (
        "↩️ تم تسجيل مرتجع مبيعات\n\n"
        f"رقم المرتجع: {return_data.get('return_no') or '—'}\n"
        f"الفاتورة الأصلية: {return_data.get('invoice_no') or '—'}\n"
        f"العميل: {return_data.get('customer_name') or 'عميل نقدي'}\n"
        f"التاريخ: {when}\n"
        f"طريقة الدفع الأصلية: {payment_method}\n"
        f"إجمالي قيمة المرتجع: {_money(return_data.get('total', 0))} ر.ي\n"
        f"{wallet_text}\n"
        f"السبب: {return_data.get('reason') or 'غير محدد'}\n\n"
        f"الأصناف المُرجعة:\n{items_text}"
    )
    try:
        result = send_message(text, target, with_menu=False)
        message_id = ((result.get("result") or {}).get("message_id") if isinstance(result, dict) else None)
        _record_report_delivery(
            kind="sale_return", period=str(return_data.get("return_no") or "return"),
            report_format="text", chat_id=target, status="success",
        )
        logger.info("Telegram return notice sent: return_no=%s message_id=%s", return_data.get("return_no"), message_id or "—")
        return {"sent": True, "message_id": message_id}
    except Exception as exc:
        _record_report_delivery(
            kind="sale_return", period=str(return_data.get("return_no") or "return"),
            report_format="text", chat_id=target, status="failed", error=exc,
        )
        raise


def send_document(content: bytes, filename: str, caption: str, chat_id: str) -> dict:
    if not content or not content.startswith(b"%PDF"):
        raise RuntimeError(f"Generated report is not a valid PDF: {filename}")
    result = _api(
        "sendDocument",
        data={"chat_id": chat_id, "caption": caption},
        files={"document": (filename, io.BytesIO(content), "application/pdf")},
    )
    logger.info("Telegram PDF sent successfully: %s", filename)
    return result


def _record_report_delivery(*, kind: str, period: str, report_format: str, chat_id: str,
                            status: str, error: str | None = None, filename: str | None = None) -> None:
    """Persist delivery outcomes without allowing logging failures to block Telegram."""
    try:
        db[C.telegram_report_logs].insert_one({
            "created_at": datetime.now(timezone.utc),
            "kind": kind,
            "period": period,
            "format": report_format,
            "chat_id": str(chat_id),
            "status": status,
            "error": (str(error)[:500] if error else None),
            "filename": filename,
        })
    except Exception:
        logger.warning("Unable to persist Telegram delivery log", exc_info=True)


def _period(period: str) -> tuple[datetime, datetime, str]:
    now = datetime.now(YEMEN_TZ)
    if period == "month":
        start, end = month_range_utc(now.year, now.month)
        label = f"{now.year:04d}-{now.month:02d}"
    else:
        start, end = day_range_utc(now.date())
        label = now.strftime("%Y-%m-%d")
    return start, end, label


def _sum(rows: Any, field: str = "total") -> float:
    return round(sum(float(row.get(field, 0) or 0) for row in rows), 2)


def _sales_report(period: str) -> dict:
    start, end, label = _period(period)
    sales = list(db[C.sales].find({"created_at": {"$gte": start, "$lte": end}, "status": "completed", "deleted_at": None}))
    returns = list(db[C.sale_returns].find({"created_at": {"$gte": start, "$lte": end}, "status": "approved", "deleted_at": None}))
    gross = _sum(sales)
    returned = _sum(returns)
    by_method: dict[str, float] = {}
    for row in sales:
        method = str(row.get("payment_method") or "other")
        by_method[method] = by_method.get(method, 0.0) + float(row.get("total", 0) or 0)
    return {"label": label, "count": len(sales), "gross": gross, "returns": returned, "net": round(gross - returned, 2), "by_method": by_method}


def _purchase_report(period: str) -> dict:
    start, end, label = _period(period)
    rows = list(db[C.purchases].find({"created_at": {"$gte": start, "$lte": end}, "deleted_at": None}))
    return {"label": label, "count": len(rows), "total": _sum(rows)}


def _expense_report(period: str) -> dict:
    start, end, label = _period(period)
    rows = list(db[C.expenses].find({"created_at": {"$gte": start, "$lte": end}, "deleted_at": None}))
    return {"label": label, "count": len(rows), "total": _sum(rows)}


def _profit_report(period: str) -> dict:
    start, end, label = _period(period)
    sales = list(db[C.sales].find({"created_at": {"$gte": start, "$lte": end}, "status": "completed", "deleted_at": None}))
    sale_ids = [row.get("_id") for row in sales]
    items = list(db[C.sale_items].find({"sale_id": {"$in": sale_ids}})) if sale_ids else []
    product_ids = list({row.get("product_id") for row in items if row.get("product_id")})
    products = {row.get("_id"): row for row in db[C.products].find({"_id": {"$in": product_ids}})} if product_ids else {}
    cost = sum(float(products.get(item.get("product_id"), {}).get("cost_price", 0) or 0) * float(item.get("quantity", 0) or 0) for item in items)
    sales_data = _sales_report(period)
    expenses = _expense_report(period)["total"]
    return {"label": label, "net_sales": sales_data["net"], "cost": round(cost, 2), "expenses": expenses, "profit": round(sales_data["net"] - cost, 2), "net_profit": round(sales_data["net"] - cost - expenses, 2)}


def _inventory_rows(low_only: bool = False) -> list[dict]:
    products = list(db[C.products].find({"deleted_at": None}))
    rows = []
    for product in products:
        quantity = float(product.get("current_stock", product.get("stock", product.get("quantity", 0))) or 0)
        minimum = float(product.get("min_stock_level", product.get("min_stock", product.get("reorder_level", 0))) or 0)
        if low_only and quantity > minimum:
            continue
        rows.append({"name": str(product.get("name") or "-"), "quantity": quantity, "minimum": minimum})
    return sorted(rows, key=lambda row: row["quantity"])


def _money(value: float) -> str:
    return f"{value:,.2f}"


def _text_report(kind: str, period: str) -> str:
    if kind == "sales":
        data = _sales_report(period)
        methods = "، ".join(f"{key}: {_money(value)}" for key, value in data["by_method"].items()) or "لا توجد مبيعات"
        return (f"📈 تقرير مبيعات {data['label']}\n\nعدد العمليات: {data['count']}\n"
                f"إجمالي المبيعات: {_money(data['gross'])}\nالمرتجعات: {_money(data['returns'])}\n"
                f"صافي المبيعات: {_money(data['net'])}\nحسب الدفع: {methods}")
    if kind == "purchases":
        data = _purchase_report(period)
        return f"💰 تقرير مشتريات {data['label']}\n\nعدد الفواتير: {data['count']}\nإجمالي المشتريات: {_money(data['total'])}"
    if kind == "expenses":
        data = _expense_report(period)
        return f"💸 تقرير مصروفات {data['label']}\n\nعدد المصروفات: {data['count']}\nالإجمالي: {_money(data['total'])}"
    data = _profit_report(period)
    return (f"📊 ملخص الأرباح {data['label']}\n\nصافي المبيعات: {_money(data['net_sales'])}\n"
            f"تكلفة المنتجات: {_money(data['cost'])}\nالربح قبل المصروفات: {_money(data['profit'])}\n"
            f"المصروفات: {_money(data['expenses'])}\n✅ صافي الربح بعد المصروفات: {_money(data['net_profit'])}")


def _pdf(title: str, lines: list[str]) -> bytes:
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    from reportlab.pdfgen import canvas
    font_path = os.environ.get("TELEGRAM_PDF_FONT", "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf")
    if Path(font_path).exists():
        pdfmetrics.registerFont(TTFont("UhsybFont", font_path))
        font = "UhsybFont"
    else:
        font = "Helvetica"
    stream = io.BytesIO()
    page = canvas.Canvas(stream, pagesize=A4)
    width, height = A4
    page.setFont(font, 16)
    page.drawRightString(width - 48, height - 58, _rtl("ميني ماركت الفنية"))
    page.setFont(font, 13)
    page.drawRightString(width - 48, height - 84, _rtl(title))
    page.setFont(font, 10)
    y = height - 120
    for line in lines:
        if y < 48:
            page.showPage()
            page.setFont(font, 10)
            y = height - 48
        page.drawRightString(width - 48, y, _rtl(str(line)[:115]))
        y -= 18
    page.save()
    return stream.getvalue()


def _rtl(value: str) -> str:
    """Shape Arabic text for ReportLab's left-to-right drawing engine."""
    try:
        import arabic_reshaper
        from bidi.algorithm import get_display
        return get_display(arabic_reshaper.reshape(str(value)))
    except Exception:
        return str(value)


def _inventory_pdf() -> bytes:
    """Return the exact same professional, profit-free PDF used by the system."""
    snapshot = build_inventory_snapshot(
        db,
        audit_no=f"TG-{datetime.now(YEMEN_TZ):%Y%m%d-%H%M%S}",
        actor_name="Telegram",
        branch="ميني ماركت الفنية",
    )
    return render_inventory_pdf(snapshot)


def _send_requested_report(chat_id: str, kind: str, period: str, as_pdf: bool = False):
    text = _text_report(kind, period)
    if not as_pdf:
        try:
            send_message(text, chat_id, with_menu=True)
            _record_report_delivery(kind=kind, period=period, report_format="text", chat_id=chat_id, status="success")
        except Exception as exc:
            _record_report_delivery(kind=kind, period=period, report_format="text", chat_id=chat_id, status="failed", error=exc)
            raise
        return
    lines = [line.replace("📈 ", "").replace("💰 ", "").replace("💸 ", "").replace("📊 ", "") for line in text.splitlines()]
    filename = f"uhsyb_{kind}_{period}_{datetime.now(timezone.utc):%Y%m%d_%H%M}.pdf"
    try:
        send_document(_pdf(text.splitlines()[0], lines), filename, "✅ تم إنشاء التقرير بصيغة PDF", chat_id)
        _record_report_delivery(kind=kind, period=period, report_format="pdf", chat_id=chat_id, status="success", filename=filename)
    except Exception as exc:
        _record_report_delivery(kind=kind, period=period, report_format="pdf", chat_id=chat_id, status="failed", error=exc, filename=filename)
        raise
    try:
        send_message("اختر تقريرًا آخر:", chat_id, with_menu=True)
    except Exception:
        logger.warning("Telegram report menu follow-up failed", exc_info=True)


def _button_key(value: str) -> str:
    """Normalize legacy Reply Keyboard labels and current Inline labels."""
    return "".join(
        ch for ch in unicodedata.normalize("NFKC", str(value))
        if ch not in "📈💰💸📦📊📒❓🏠" and not ch.isspace() and unicodedata.category(ch) != "Cf"
    )


def _is_button(value: str, key: str) -> bool:
    return value.strip() in (BUTTONS[key], f"/{key}") or _button_key(value) == _button_key(BUTTONS[key])


def _handle_text(chat_id: str, text: str):
    normalized = text.strip()
    if normalized.startswith("supplier:"):
        parts = normalized.split(":")
        if len(parts) == 3 and parts[2] in {"detail", "summary"}:
            _send_supplier_report(chat_id, parts[1], parts[2])
        else:
            _send_supplier_menu(chat_id)
    elif normalized in ("/start", "/menu") or _is_button(normalized, "home"):
        send_message("مرحبًا بك في بوت إدارة ميني ماركت الفنية 🏪\nاختر التقرير المطلوب من القائمة:", chat_id, with_menu=True)
    elif _is_button(normalized, "sales_today"):
        _send_requested_report(chat_id, "sales", "today", as_pdf=False)
    elif _is_button(normalized, "sales_month"):
        _send_requested_report(chat_id, "sales", "month", as_pdf=False)
    elif _is_button(normalized, "purchases_today"):
        _send_requested_report(chat_id, "purchases", "today", as_pdf=True)
    elif _is_button(normalized, "purchases_month"):
        _send_requested_report(chat_id, "purchases", "month", as_pdf=True)
    elif _is_button(normalized, "expenses_today"):
        _send_requested_report(chat_id, "expenses", "today", as_pdf=True)
    elif _is_button(normalized, "expenses_month"):
        _send_requested_report(chat_id, "expenses", "month", as_pdf=True)
    elif _is_button(normalized, "inventory"):
        filename = f"uhsyb_inventory_{datetime.now(timezone.utc):%Y%m%d_%H%M}.pdf"
        try:
            send_document(_inventory_pdf(), filename, "📊 تقرير جرد المخزون التفصيلي", chat_id)
            _record_report_delivery(kind="inventory", period="current", report_format="pdf", chat_id=chat_id, status="success", filename=filename)
        except Exception as exc:
            _record_report_delivery(kind="inventory", period="current", report_format="pdf", chat_id=chat_id, status="failed", error=exc, filename=filename)
            raise
        try:
            send_message("تم إرسال ملف الجرد. اختر تقريرًا آخر:", chat_id, with_menu=True)
        except Exception:
            logger.warning("Telegram inventory menu follow-up failed", exc_info=True)
    elif _is_button(normalized, "supplier_statements"):
        _send_supplier_menu(chat_id)
    elif _is_button(normalized, "low_stock"):
        rows = _inventory_rows(low_only=True)
        text = "📦 المخزون المنخفض\n\n" + ("\n".join(f"{row['name']}: {row['quantity']:g} (الحد الأدنى {row['minimum']:g})" for row in rows) or "لا توجد منتجات منخفضة المخزون")
        send_message(text, chat_id, with_menu=True)
    elif _is_button(normalized, "help"):
        send_message("استخدم الأزرار لاختيار التقرير. المبيعات تُرسل كنص، والمشتريات والمصروفات والجرد وكشوف التجار تُرسل كملفات PDF. في كشوف التجار اختر التفصيلي أو المختصر.", chat_id, with_menu=True)
    else:
        send_message("لم أفهم الطلب. استخدم أزرار القائمة الرئيسية.", chat_id, with_menu=True)


def send_daily_report() -> dict:
    target = _chat_id()
    if not target:
        raise RuntimeError("TELEGRAM_CHAT_ID is not configured")
    try:
        send_message("🌙 التقرير اليومي الساعة 10 مساءً بتوقيت اليمن\n\n" + _text_report("profit", "today"), target, with_menu=True)
        _record_report_delivery(kind="profit", period="today", report_format="text", chat_id=target, status="success")
    except Exception as exc:
        _record_report_delivery(kind="profit", period="today", report_format="text", chat_id=target, status="failed", error=exc)
        raise
    return {"ok": True, "chat_id": target}


@router.get("/report-logs")
def report_logs(
    status: str | None = Query(None), kind: str | None = Query(None),
    date_from: str | None = Query(None), date_to: str | None = Query(None),
    limit: int = Query(50, ge=1, le=200), offset: int = Query(0, ge=0),
    db_conn=Depends(get_db), _u=Depends(require_admin),
):
    filt: dict[str, Any] = {}
    if status in {"success", "failed"}: filt["status"] = status
    if kind: filt["kind"] = kind
    if date_from or date_to:
        bounds: dict[str, Any] = {}
        try:
            if date_from: bounds["$gte"] = day_range_utc(datetime.fromisoformat(date_from).date())[0]
            if date_to: bounds["$lte"] = day_range_utc(datetime.fromisoformat(date_to).date())[1]
        except ValueError:
            raise HTTPException(400, "صيغة التاريخ غير صحيحة")
        filt["created_at"] = bounds
    collection = db_conn[C.telegram_report_logs]
    total = collection.count_documents(filt)
    rows = list(collection.find(filt).sort("created_at", -1).skip(offset).limit(limit))
    return {"total": total, "items": [{"id": row["_id"], **{key: row.get(key) for key in ("created_at", "kind", "period", "format", "chat_id", "status", "error", "filename")}} for row in rows]}


@router.post("/webhook")
async def webhook(request: Request):
    configured_secret = os.environ.get("TELEGRAM_WEBHOOK_SECRET", "").strip()
    if configured_secret and request.headers.get("x-telegram-bot-api-secret-token") != configured_secret:
        raise HTTPException(status_code=403, detail="invalid telegram secret")
    update = await request.json()
    callback = update.get("callback_query") or {}
    message = update.get("message") or update.get("edited_message") or callback.get("message") or {}
    chat = message.get("chat") or {}
    # Inline callbacks carry the actionable value in callback_query.data while
    # callback_query.message.text is only the old menu caption. Prefer data or
    # every Inline button is incorrectly treated as an unknown text command.
    text = callback.get("data") if callback else (message.get("text") or update.get("text"))
    if chat.get("id") is not None and text:
        if _chat_id() and str(chat["id"]) != _chat_id():
            return {"ok": True, "ignored": "unauthorized_chat"}
        try:
            if callback.get("id"):
                try:
                    _api("answerCallbackQuery", data={"callback_query_id": callback["id"]})
                except Exception:
                    # A stale callback id must not block the requested report.
                    logger.warning("Unable to acknowledge Telegram callback", exc_info=True)
            _handle_text(str(chat["id"]), str(text))
            return {"ok": True, "processed": True, "delivery_ok": True, "reports_version": "telegram_reports_v5"}
        except Exception as exc:
            logger.exception("Telegram update failed")
            return {"ok": True, "processed": True, "delivery_ok": False, "error": str(exc)[:160], "reports_version": "telegram_reports_v5"}
    return {"ok": True, "processed": False, "reports_version": "telegram_reports_v5"}


def _daily_report_endpoint():
    return send_daily_report()


@router.post("/daily-report")
def daily_report():
    return _daily_report_endpoint()


@scheduled_router.post("/telegram_daily_report")
def scheduled_daily_report():
    return _daily_report_endpoint()


@router.get("/status")
def status():
    return {"configured": bool(_token() and _chat_id()), "bot_token_configured": bool(_token()), "chat_id_configured": bool(_chat_id())}


@router.post("/offline-sync-notice")
def offline_sync_notice(payload: OfflineSyncNotice, _u=Depends(get_current_user)):
    """Notify the configured Telegram chat when queued offline mutations sync."""
    target = _chat_id()
    if not target or not _token():
        return {"ok": False, "sent": False, "reason": "telegram_not_configured"}
    device = f"\nالجهاز: {payload.device}" if payload.device else ""
    if payload.failed:
        text = (
            "⚠️ عاد الاتصال بالإنترنت، لكن المزامنة لم تكتمل بالكامل.\n\n"
            f"تمت المزامنة بنجاح: {payload.success} عملية\n"
            f"تعذر إرسال: {payload.failed} عملية{device}"
        )
    else:
        text = (
            "✅ عاد الاتصال بالإنترنت وتمت مزامنة العمليات بالكامل بدون أخطاء.\n\n"
            f"تمت المزامنة بنجاح: {payload.success} عملية{device}"
        )
    try:
        result = send_message(text, target, with_menu=False)
        message_id = ((result.get("result") or {}).get("message_id") if isinstance(result, dict) else None)
        logger.info(
            "Telegram offline sync notice sent successfully: success=%s failed=%s chat_id=%s message_id=%s",
            payload.success, payload.failed, target, message_id or "—",
        )
        _record_report_delivery(
            kind="offline_sync",
            period=payload.device or "reconnect",
            report_format="text",
            chat_id=target,
            status="success",
        )
        return {"ok": True, "sent": True, "success": payload.success, "failed": payload.failed}
    except Exception as exc:
        _record_report_delivery(
            kind="offline_sync",
            period=payload.device or "reconnect",
            report_format="text",
            chat_id=target,
            status="failed",
            error=str(exc),
        )
        logger.warning("Offline sync Telegram notice failed", exc_info=True)
        return {"ok": False, "sent": False, "reason": str(exc)[:160]}


# Original system statement renderer.  Telegram uses the same visual structure
# as the two browser exports attached by the user, rather than a separate bot
# report layout.
def _render_original_supplier_pdf(supplier: dict, report_kind: str) -> bytes:
    import html as html_lib
    import subprocess
    import tempfile

    def esc(value):
        return html_lib.escape(str(value if value not in (None, "") else "—"))

    def money(value):
        return f"{float(value or 0):,.0f}"

    def date_text(value):
        if isinstance(value, datetime):
            return value.astimezone(YEMEN_TZ).strftime("%Y-%m-%d")
        return str(value or "—")[:10]

    supplier_id = str(supplier.get("_id"))
    name = str(supplier.get("name") or "تاجر بدون اسم")
    phone = str(supplier.get("phone") or "—")
    address = str(supplier.get("address") or "شارع مجاهد")
    base_css = """
      @page { size: A4 landscape; margin: 9mm 10mm 8mm; }
      * { box-sizing: border-box; }
      body { margin:0; color:#0f172a; font-family:'DejaVu Sans',Arial,sans-serif; direction:rtl; font-size:10px; }
      .muted { color:#64748b; } .dark { color:#0f2948; }
      .brand { display:flex; align-items:center; gap:12px; direction:rtl; }
      .logo { width:44px; height:44px; border-radius:11px; background:#f59e0b; color:#fff; display:grid; place-items:center; font-weight:900; font-size:22px; }
      .brand-name { font-size:17px; font-weight:900; line-height:1.1; } .tagline { margin-top:4px; color:#64748b; font-size:8px; }
      .rule { height:5px; margin:10px -10mm 10px; background:linear-gradient(90deg,#0f2948 0 38%,#f59e0b 38% 61%,#0f2948 61% 100%); }
      .meta { display:grid; background:#f8fafc; border:1px solid #cbd5e1; border-radius:9px; padding:9px 14px; gap:15px; align-items:center; }
      .meta-item { display:grid; gap:3px; } .meta-label { color:#64748b; font-size:8px; } .meta-value { font-weight:800; font-size:10px; }
      table { width:100%; border-collapse:collapse; table-layout:fixed; } th { background:#0f2948; color:#fff; font-weight:800; } th,td { border:1px solid #cbd5e1; text-align:center; padding:6px 5px; vertical-align:middle; }
      tbody tr:nth-child(even) { background:#f8fafc; } .badge { display:inline-block; padding:3px 6px; border-radius:999px; border:1px solid #fecdd3; background:#fff1f2; color:#9f1239; font-weight:800; font-size:8px; }
      .note { color:#64748b; font-size:8px; padding:6px 0 8px; } .cards { display:grid; gap:0; border:1px solid #cbd5e1; border-radius:9px; overflow:hidden; }
      .card { display:flex; align-items:center; justify-content:center; gap:8px; min-height:50px; border-left:1px solid #cbd5e1; } .card:last-child { border-left:0; }
      .card-label { color:#334155; font-weight:800; font-size:9px; } .card-value { color:#0f2948; font-size:15px; font-weight:900; } .card-paid .card-value { color:#0f8b7d; } .card-balance .card-value { color:#d97706; }
      .final { margin-top:10px; border:1px solid #cbd5e1; border-radius:8px; overflow:hidden; } .final-title { background:#0f2948; color:#fff; padding:7px 12px; font-size:11px; font-weight:900; } .final-grid { display:grid; grid-template-columns:repeat(5,1fr); text-align:center; } .final-grid div { padding:8px 5px; border-left:1px solid #e2e8f0; } .final-grid div:last-child { border-left:0; } .final-grid span { display:block; color:#64748b; font-size:8px; margin-bottom:4px; } .final-grid strong { font-size:11px; }
      .footer { display:flex; justify-content:space-between; align-items:center; margin-top:8px; padding-top:6px; border-top:1px solid #e2e8f0; color:#64748b; font-size:8px; }
      .detail-head { display:flex; justify-content:space-between; align-items:flex-start; direction:ltr; } .detail-title { direction:rtl; text-align:left; font-size:19px; font-weight:900; } .detail-phone { color:#64748b; font-size:8px; margin-top:4px; }
      .detail-info { display:grid; grid-template-columns:1fr 1fr; gap:5px 30px; padding:0 0 10px; font-size:9px; } .detail-info div { display:flex; justify-content:flex-start; gap:5px; } .detail-info b { color:#64748b; }
      .opening td { background:#f8fafc; font-weight:800; text-align:right; } .closing td { background:#f8fafc; font-weight:900; } .closing td:last-child { color:#be123c; font-size:12px; }
      .items { background:#f8fafc; padding:5px 10px; } .items-title { color:#64748b; font-weight:800; font-size:8px; text-align:right; margin-bottom:3px; } .items table th { background:#f1f5f9; color:#334155; font-size:8px; } .items table td { font-size:8px; padding:4px; }
    """

    if report_kind == "summary":
        statement = supplier_summary_statement(supplier_id, None, None, db, None)
        summary = statement.get("summary", {})
        movements = statement.get("movements", [])
        report_no = statement.get("report_no") or f"TR-{datetime.now(YEMEN_TZ):%Y%m%d}-{supplier_id[:6].upper()}"
        issued = statement.get("issued_at") or datetime.now(YEMEN_TZ).strftime("%Y-%m-%d")
        rows = []
        for movement in movements:
            payment = movement.get("movement_type") == "دفعة للتاجر"
            rows.append(f"<tr><td>{esc(date_text(movement.get('date')))}</td><td><span class='badge' style='{'color:#047857;background:#ecfdf5;border-color:#a7f3d0' if payment else ''}'>{esc(movement.get('movement_type'))}</span></td><td>{esc(movement.get('invoice_no'))}</td><td>{esc(movement.get('payment_no'))}</td><td style='font-weight:800;color:{'#047857' if payment else '#0f2948'}'>{money(movement.get('amount'))}</td><td style='font-weight:800'>{money(movement.get('balance_after'))}</td></tr>")
        body_rows = ''.join(rows) or "<tr><td colspan='6' style='padding:20px;color:#94a3b8'>لا توجد حركات في الفترة المحددة</td></tr>"
        html = f"""<!doctype html><html lang='ar' dir='rtl'><head><meta charset='utf-8'><style>{base_css}
          .summary-head {{ display:flex; justify-content:space-between; align-items:flex-start; direction:ltr; padding:0 12px; }} .summary-head .brand {{ direction:ltr; flex-shrink:0; }} .summary-head .brand > div:last-child {{ direction:rtl; text-align:left; }} .summary-title {{ direction:rtl; text-align:right; font-size:19px; font-weight:900; }} .identity {{ display:grid; gap:3px; color:#334155; font-size:9px; margin-top:7px; }} .identity b {{ color:#475569; margin-left:5px; }}
          .summary-meta {{ grid-template-columns:1fr 1fr 1.5fr; margin:0 0 10px; }} .summary-table-wrap {{ border-radius:9px; overflow:hidden; }} .summary-table th {{ padding:8px 5px; font-size:9px; }} .summary-table td {{ padding:6px 5px; font-size:9px; }} .summary-cards {{ grid-template-columns:repeat(3,1fr); margin-top:9px; }}
        </style></head><body>
          <div class='summary-head'><div class='brand'><div class='logo'>M</div><div><div class='brand-name'>ميني ماركت الفنية</div><div class='tagline'>نظام إدارة الميني ماركت</div></div></div><div class='summary-title'>ملخص كشف حساب تاجر<div class='identity'><div><b>اسم التاجر:</b>{esc(name)}</div><div><b>العنوان:</b>{esc(address)}</div><div><b>رقم الجوال:</b>{esc(phone)}</div></div></div></div>
          <div class='rule'></div><div class='meta summary-meta'><div class='meta-item'><span class='meta-label'>رقم الكشف</span><span class='meta-value'>{esc(report_no)}</span></div><div class='meta-item'><span class='meta-label'>تاريخ الإصدار</span><span class='meta-value'>{esc(date_text(issued))}</span></div><div class='meta-item'><span class='meta-label'>الفترة</span><span class='meta-value'>من البداية إلى حتى الآن</span></div></div>
          <div class='summary-table-wrap'><table class='summary-table'><thead><tr><th>تاريخ الحركة</th><th>نوع الحركة</th><th>رقم الفاتورة</th><th>رقم الدفعة</th><th>المبلغ</th><th>الرصيد</th></tr></thead><tbody>{body_rows}</tbody></table></div>
          <div class='note'>المبالغ المدفوعة للتاجر مستقلة عن قيمة الفاتورة الأصلية ولا تُخصم منها داخل الجدول.</div>
          <div class='cards summary-cards'><div class='card'><div><div class='card-label'>إجمالي فواتير الشراء</div><div class='card-value'>{money(summary.get('total_invoices'))} <small>ريال</small></div></div><div class='logo' style='width:27px;height:27px;font-size:13px'>▣</div></div><div class='card card-paid'><div><div class='card-label'>إجمالي الدفعات للتاجر</div><div class='card-value'>{money(summary.get('total_payments'))} <small>ريال</small></div></div><div class='logo' style='width:27px;height:27px;font-size:13px;background:#0f8b7d'>▣</div></div><div class='card card-balance'><div><div class='card-label'>المستحق للتاجر</div><div class='card-value'>{money(summary.get('balance'))} <small>ريال</small></div></div><div class='logo' style='width:27px;height:27px;font-size:13px'>▤</div></div></div>
          <div class='final'><div class='final-title'>الملخص النهائي</div><div class='final-grid'><div><span>إجمالي عدد الفواتير</span><strong>{int(summary.get('invoice_count') or 0)}</strong></div><div><span>إجمالي قيمة فواتير الشراء</span><strong>{money(summary.get('total_invoices'))} ريال</strong></div><div><span>إجمالي عدد الدفعات</span><strong>{int(summary.get('payment_count') or 0)}</strong></div><div><span>إجمالي الدفعات للتاجر</span><strong>{money(summary.get('total_payments'))} ريال</strong></div><div><span>المستحق للتاجر</span><strong>{money(summary.get('balance'))} ريال</strong></div></div></div>
          <div class='footer'><span>☎ 779008092</span><span>⌖ صنعاء - شارع حدة - جوار معهد الفنية</span><span>هذا التقرير مختصر ولا يستبدل كشف الحساب التفصيلي</span></div>
        </body></html>"""
    else:
        statement = supplier_statement(supplier_id, None, None, db, None)
        summary = statement.get("summary", {})
        closing = statement.get("closing_balance", 0)
        rows = ["<tr class='opening'><td colspan='7'>رصيد افتتاحي</td><td>{} ر.ي</td></tr>".format(money(statement.get('opening_balance')))]
        for entry in statement.get("entries", []):
            extras = []
            if entry.get("payment_method"): extras.append(entry["payment_method"])
            if entry.get("supplier_invoice_no"): extras.append(f"رقم فاتورة التاجر: {entry['supplier_invoice_no']}")
            if entry.get("remaining", 0) > 0: extras.append(f"متبقي الفاتورة: {money(entry['remaining'])} ر.ي")
            if entry.get("reason"): extras.append(f"السبب: {entry['reason']}")
            desc = esc(entry.get("description") or entry.get("type")) + (" — " + " — ".join(esc(x) for x in extras) if extras else "")
            rows.append(f"<tr><td>{esc(date_text(entry.get('date')))}</td><td>{esc(entry.get('op_no'))}</td><td>{esc(name)}</td><td style='text-align:right'><b>{desc}</b></td><td>{esc(entry.get('created_by_name') or 'System Administrator')}</td><td style='color:#059669;font-weight:800'>{money(entry.get('debit')) if entry.get('debit') else '—'}</td><td style='color:#be123c;font-weight:800'>{money(entry.get('credit')) if entry.get('credit') else '—'}</td><td style='font-weight:900'>{money(entry.get('balance'))} ر.ي</td></tr>")
            if entry.get("items"):
                items=''.join(f"<tr><td>{i+1}</td><td>{esc(it.get('product_name'))}</td><td>{esc(it.get('quantity'))}</td><td>{money(it.get('unit_cost') or it.get('carton_cost'))} ر.ي</td><td>{money(it.get('total'))} ر.ي</td></tr>" for i,it in enumerate(entry['items']))
                rows.append(f"<tr><td colspan='8' class='items'><div class='items-title'>تفاصيل الأصناف</div><table><thead><tr><th>#</th><th>المنتج</th><th>الكمية</th><th>سعر الوحدة</th><th>الإجمالي</th></tr></thead><tbody>{items}</tbody></table></td></tr>")
        rows.append(f"<tr class='closing'><td colspan='7'>الرصيد الختامي</td><td>{money(closing)} ر.ي (مستحق للتاجر)</td></tr>")
        html = f"""<!doctype html><html lang='ar' dir='rtl'><head><meta charset='utf-8'><style>{base_css}
          .detail-table th {{ font-size:9px; padding:8px 4px; }} .detail-table td {{ font-size:8px; padding:5px 4px; }}
        </style></head><body><div class='detail-head'><div class='detail-title'>كشف حساب تاجر تفصيلي<div class='detail-phone'>هاتف: 779008092</div></div><div class='brand'><div class='logo'>M</div><div><div class='brand-name'>ميني ماركت الفنية</div><div class='tagline'>نظام إدارة الميني ماركت</div></div></div></div>
          <div class='detail-info'><div><b>التاجر:</b>{esc(name)}</div><div><b>الهاتف:</b>{esc(phone)}</div><div><b>الفترة:</b>جميع المعاملات</div><div><b>إجمالي الفواتير:</b>{money(summary.get('total_invoices'))} ر.ي</div><div><b>إجمالي المرتجعات:</b>{money(summary.get('total_returns'))} ر.ي</div><div><b>إجمالي المدفوع:</b>{money(summary.get('total_paid'))} ر.ي</div></div>
          <table class='detail-table'><thead><tr><th>التاريخ</th><th>رقم العملية</th><th>التاجر</th><th>البيان</th><th>المسجل بواسطة</th><th>مدين</th><th>دائن</th><th>الرصيد</th></tr></thead><tbody>{''.join(rows)}</tbody></table></body></html>"""

    with tempfile.TemporaryDirectory(prefix="uhsyb-original-pdf-") as temp:
        source = Path(temp) / "statement.html"
        target = Path(temp) / "statement.pdf"
        source.write_text(html, encoding="utf-8")
        command = ["/usr/bin/chromium", "--headless", "--no-sandbox", "--disable-gpu", "--no-pdf-header-footer", f"--print-to-pdf={target}", source.as_uri()]
        try:
            subprocess.run(command, check=True, timeout=30, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            content = target.read_bytes()
        except (FileNotFoundError, subprocess.CalledProcessError, subprocess.TimeoutExpired):
            logger.warning("Chromium original-statement renderer unavailable; using the RTL PDF fallback", exc_info=True)
            return _supplier_statement_pdf(supplier, report_kind)
    if not content.startswith(b"%PDF"):
        raise RuntimeError("فشل إنشاء ملف كشف النظام الأصلي")
    return content
