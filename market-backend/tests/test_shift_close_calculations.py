from datetime import datetime, timedelta, timezone

import mongomock

from database import C
from routes.sales import _shift_cash_summary, _shift_out


def test_shift_summary_covers_cash_wallets_returns_expenses_and_employee():
    db = mongomock.MongoClient()["shift_close_test"]
    opened = datetime(2026, 12, 14, 8, tzinfo=timezone.utc)
    closed = opened + timedelta(hours=8)
    shift = {"_id": "shift-1", "cashier_id": "user-1", "opened_at": opened,
             "opening_cash": 50, "closing_cash": 115}
    db[C.users].insert_one({"_id": "user-1", "full_name": "الكاشير التجريبي", "username": "cashier"})
    db[C.sales].insert_many([
        {"_id": "sale-cash", "shift_id": "shift-1", "status": "completed", "deleted_at": None,
         "payment_method": "cash", "total": 100},
        {"_id": "sale-jaib", "shift_id": "shift-1", "status": "completed", "deleted_at": None,
         "payment_method": "jaib", "total": 80},
        {"_id": "sale-outside", "shift_id": "other", "status": "completed", "deleted_at": None,
         "payment_method": "cash", "total": 999},
    ])
    db[C.expenses].insert_many([
        {"_id": "expense-in", "created_by": "user-1", "created_at": opened + timedelta(hours=2),
         "deleted_at": None, "payment_method": "cash", "amount": 20},
        {"_id": "expense-after", "created_by": "user-1", "created_at": closed + timedelta(minutes=1),
         "deleted_at": None, "payment_method": "cash", "amount": 500},
    ])
    db[C.sale_returns].insert_one({"_id": "return-jaib", "sale_id": "sale-jaib", "status": "approved",
                                   "deleted_at": None, "return_type": "cash", "payment_method": "jaib", "total": 10})

    summary = _shift_cash_summary(db, shift, now=closed)
    assert summary["sales_total"] == 180.0
    assert summary["cash_sales"] == 100.0
    assert summary["wallet_totals"]["jaib"] == 70.0
    assert summary["total_returns"] == 10.0
    assert summary["cash_returns"] == 0.0
    assert summary["cash_expenses"] == 20.0
    assert summary["expected_cash"] == 130.0
    assert summary["variance"] == -15.0
    assert _shift_out(shift, db)["cashier_name"] == "الكاشير التجريبي"
