import os
import sys
import asyncio
from pathlib import Path

os.environ.pop("NEON_DATABASE_URL", None)
os.environ.pop("MONGO_URL", None)
os.environ["ALLOW_MONGOMOCK"] = "true"
sys.path.insert(0, str(Path(__file__).parents[1]))

from routes import telegram


def test_report_buttons_dispatch_pdf_documents_and_sales_text(monkeypatch):
    sent_documents = []
    sent_messages = []

    def fake_document(content, filename, caption, chat_id):
        sent_documents.append((content, filename, caption, chat_id))
        return {"ok": True}

    def fake_message(text, chat_id, with_menu=False):
        sent_messages.append((text, chat_id, with_menu))
        return {"ok": True}

    monkeypatch.setattr(telegram, "send_document", fake_document)
    monkeypatch.setattr(telegram, "send_message", fake_message)
    monkeypatch.setattr(telegram, "_text_report", lambda kind, period: f"Report {kind} {period}")
    monkeypatch.setattr(telegram, "_inventory_pdf", lambda: b"%PDF-1.4 inventory")

    for button in [
        telegram.BUTTONS["inventory"],
        telegram.BUTTONS["purchases_month"],
        telegram.BUTTONS["sales_month"],
        telegram.BUTTONS["expenses_month"],
    ]:
        telegram._handle_text("test-chat", button)

    assert len(sent_documents) == 3
    assert all(item[0].startswith(b"%PDF") for item in sent_documents)
    assert {item[3] for item in sent_documents} == {"test-chat"}
    assert any("inventory" in item[1] for item in sent_documents)
    assert any("purchases_month" in item[1] for item in sent_documents)
    assert any("expenses_month" in item[1] for item in sent_documents)
    assert any(item == ("Report sales month", "test-chat", True) for item in sent_messages)
    assert all(item[2] is True for item in sent_messages)


def test_menu_uses_inline_keyboard_not_reply_keyboard():
    keyboard = telegram._keyboard()
    assert "inline_keyboard" in keyboard
    assert "keyboard" not in keyboard
    assert all("callback_data" in button for row in keyboard["inline_keyboard"] for button in row)
    assert any(button.get("callback_data") == "/supplier_statements" for row in keyboard["inline_keyboard"] for button in row)


def test_invalid_pdf_is_rejected_before_telegram_upload():
    try:
        telegram.send_document(b"not-a-pdf", "bad.pdf", "اختبار", "test-chat")
    except RuntimeError as exc:
        assert "valid PDF" in str(exc)
    else:
        raise AssertionError("invalid PDF was not rejected")


def test_every_menu_button_dispatches_without_blocking(monkeypatch):
    messages = []
    documents = []

    monkeypatch.setattr(telegram, "send_message", lambda text, chat_id=None, with_menu=False: messages.append((text, chat_id, with_menu)) or {"ok": True})
    monkeypatch.setattr(telegram, "send_document", lambda content, filename, caption, chat_id: documents.append((filename, chat_id)) or {"ok": True})
    monkeypatch.setattr(telegram, "_text_report", lambda kind, period: f"{kind}:{period}")
    monkeypatch.setattr(telegram, "_inventory_pdf", lambda: b"%PDF-1.4 inventory")

    for key in ("sales_today", "sales_month", "purchases_today", "purchases_month",
                "expenses_today", "expenses_month", "low_stock", "inventory", "help", "home"):
        if key == "low_stock":
            monkeypatch.setattr(telegram, "_inventory_rows", lambda low_only=False: [])
        telegram._handle_text("test-chat", f"/{key}")

    assert len(messages) == 10
    assert all(with_menu is True for _, _, with_menu in messages)
    assert len(documents) == 5  # two purchase PDFs, two expense PDFs, and inventory


def test_menu_still_sends_when_legacy_keyboard_cleanup_fails(monkeypatch):
    calls = []

    def fake_api(method, **kwargs):
        calls.append(method)
        if method == "sendMessage" and kwargs.get("json", {}).get("reply_markup", {}).get("remove_keyboard"):
            raise RuntimeError("temporary Telegram cleanup failure")
        return {"ok": True}

    monkeypatch.setattr(telegram, "_api", fake_api)
    result = telegram.send_message("اختبار", "test-chat", with_menu=True)
    assert result == {"ok": True}
    assert calls == ["deleteMyCommands", "sendMessage", "sendMessage"]


def test_report_delivery_log_records_success_and_failure(monkeypatch):
    logs = telegram.db[telegram.C.telegram_report_logs]
    logs.delete_many({})
    monkeypatch.setattr(telegram, "_text_report", lambda kind, period: "تقرير اختبار")
    monkeypatch.setattr(telegram, "send_message", lambda *args, **kwargs: {"ok": True})
    telegram._handle_text("test-chat", "/sales_today")
    success = logs.find_one({"kind": "sales", "status": "success"})
    assert success and success["format"] == "text" and success["period"] == "today"

    def fail(*args, **kwargs):
        raise RuntimeError("Telegram unavailable")
    monkeypatch.setattr(telegram, "send_message", fail)
    try:
        telegram._handle_text("test-chat", "/sales_today")
    except RuntimeError:
        pass
    failed = logs.find_one({"kind": "sales", "status": "failed"})
    assert failed and "unavailable" in failed["error"]


def test_legacy_reply_keyboard_labels_with_trailing_emoji_are_supported(monkeypatch):
    sent = []
    monkeypatch.setattr(telegram, "send_message", lambda text, chat_id=None, with_menu=False: sent.append(text) or {"ok": True})
    monkeypatch.setattr(telegram, "send_document", lambda *args, **kwargs: {"ok": True})
    monkeypatch.setattr(telegram, "_text_report", lambda kind, period: f"{kind}:{period}")
    telegram._handle_text("test-chat", "مبيعات اليوم 📈")
    telegram._handle_text("test-chat", "جرد المخزون 📊")
    assert any("sales:today" in value for value in sent)
    assert any("تم إرسال ملف الجرد" in value for value in sent)


def test_supplier_menu_and_selected_report_are_dispatched(monkeypatch):
    supplier_id = "supplier-test-123"
    telegram.db[telegram.C.suppliers].delete_many({})
    telegram.db[telegram.C.suppliers].insert_one({"_id": supplier_id, "name": "تاجر الاختبار", "deleted_at": None})
    api_calls = []
    documents = []
    monkeypatch.setattr(telegram, "_api", lambda method, **kwargs: api_calls.append((method, kwargs)) or {"ok": True})
    monkeypatch.setattr(telegram, "send_document", lambda content, filename, caption, chat_id: documents.append((content, filename, caption, chat_id)) or {"ok": True})
    monkeypatch.setattr(telegram, "_supplier_report_pdf", lambda sid, kind: (b"%PDF-1.4 supplier", f"{kind}.pdf", kind))

    telegram._handle_text("test-chat", telegram.BUTTONS["supplier_statements"])
    assert api_calls and api_calls[-1][0] == "sendMessage"
    keyboard = api_calls[-1][1]["json"]["reply_markup"]
    callbacks = [button["callback_data"] for row in keyboard["inline_keyboard"] for button in row]
    assert f"supplier:{supplier_id}:detail" in callbacks
    assert f"supplier:{supplier_id}:summary" in callbacks

    telegram._handle_text("test-chat", f"supplier:{supplier_id}:detail")
    assert documents and documents[0][1] == "detail.pdf"


def test_inline_callback_data_is_used_instead_of_menu_caption(monkeypatch):
    seen = []
    monkeypatch.setattr(telegram, "_chat_id", lambda: "test-chat")
    monkeypatch.setattr(telegram, "_api", lambda *args, **kwargs: {"ok": True})
    monkeypatch.setattr(telegram, "_handle_text", lambda chat_id, text: seen.append((chat_id, text)))

    class FakeRequest:
        async def json(self):
            return {
                "callback_query": {
                    "id": "callback-test",
                    "data": "/sales_today",
                    "message": {"chat": {"id": "test-chat"}, "text": "مرحبًا بك في بوت إدارة ميني ماركت الفنية"},
                }
            }

        @property
        def headers(self):
            return {}

    result = asyncio.run(telegram.webhook(FakeRequest()))
    assert result["processed"] is True and result["delivery_ok"] is True
    assert seen == [("test-chat", "/sales_today")]


def test_offline_sync_notice_sends_reconnect_message(monkeypatch):
    sent = []
    monkeypatch.setattr(telegram, "_token", lambda: "configured")
    monkeypatch.setattr(telegram, "_chat_id", lambda: "test-chat")
    monkeypatch.setattr(telegram, "send_message", lambda text, chat_id=None, with_menu=False: sent.append((text, chat_id, with_menu)) or {"ok": True})

    result = telegram.offline_sync_notice(
        telegram.OfflineSyncNotice(success=3, failed=1, device="POS test"),
        _u={"id": "admin"},
    )

    assert result == {"ok": True, "sent": True, "success": 3, "failed": 1}
    assert sent and sent[0][1:] == ("test-chat", False)
    assert "عاد الاتصال بالإنترنت" in sent[0][0]
    assert "3 عملية" in sent[0][0]
