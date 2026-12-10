import os
import sys
from pathlib import Path

os.environ.pop("NEON_DATABASE_URL", None)
os.environ.pop("MONGO_URL", None)
os.environ["ALLOW_MONGOMOCK"] = "true"
sys.path.insert(0, str(Path(__file__).parents[1]))

from database import C, db
from routes import telegram
from routes import sales_returns


def _return_data():
    return {
        "return_no": "RET-20261210-00001",
        "invoice_no": "INV-20261210-00001",
        "customer_name": "عميل الاختبار",
        "created_at": None,
        "payment_method": "jaib",
        "wallet_method": "jaib",
        "wallet_deducted": 100.0,
        "wallet_balance_after": 250.0,
        "total": 100.0,
        "reason": "اختبار المرتجع",
        "items": [{"product_name": "منتج اختبار", "quantity": 1, "refund_amount": 100.0}],
    }


def test_return_notification_contains_wallet_deduction_and_net(monkeypatch):
    sent = []
    logs = []
    monkeypatch.setattr(telegram, "_chat_id", lambda: "chat-test")
    monkeypatch.setattr(telegram, "send_message", lambda text, chat_id=None, with_menu=False: sent.append((text, chat_id, with_menu)) or {"result": {"message_id": 77}})
    monkeypatch.setattr(telegram, "_record_report_delivery", lambda **kwargs: logs.append(kwargs))

    result = telegram.send_return_notification(_return_data())

    assert result == {"sent": True, "message_id": 77}
    assert sent and sent[0][1:] == ("chat-test", False)
    assert "المبلغ المخصوم من محفظة جيب: 100.00 ر.ي" in sent[0][0]
    assert "صافي رصيد المحفظة بعد المرتجع: 250.00 ر.ي" in sent[0][0]
    assert "منتج اختبار" in sent[0][0]
    assert logs and logs[-1]["kind"] == "sale_return" and logs[-1]["status"] == "success"


def test_notification_failure_does_not_raise_from_return_helper(monkeypatch):
    rid = "return-test-1"
    db[C.sale_returns].delete_many({})
    db[C.sales].delete_many({})
    db[C.sale_return_items].delete_many({})
    db[C.sale_returns].insert_one({
        "_id": rid, "sale_id": "sale-test-1", "return_no": "RET-TEST-1",
        "total": 50.0, "payment_method": "jaib", "status": "approved",
        "created_at": __import__("datetime").datetime.now(__import__("datetime").timezone.utc),
        "reason": "test", "deleted_at": None,
    })
    db[C.sales].insert_one({
        "_id": "sale-test-1", "invoice_no": "INV-TEST-1", "customer_id": None,
        "payment_method": "jaib", "status": "completed", "deleted_at": None,
    })
    monkeypatch.setattr(telegram, "send_return_notification", lambda data: (_ for _ in ()).throw(RuntimeError("offline")))

    result = sales_returns._notify_completed_return(db, rid)

    assert result["sent"] is False
    assert "offline" in result["reason"]
