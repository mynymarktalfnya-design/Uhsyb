from datetime import datetime, timedelta, timezone

import mongomock

from database import C
from routes.day_close import _build_preview
from utils.time import day_range_utc


def test_day_close_uses_opening_cash_and_half_open_business_day():
    db = mongomock.MongoClient()["day_close_test"]
    target = datetime(2026, 12, 13, tzinfo=timezone.utc).date()
    start, end = day_range_utc(target)
    in_day = start + timedelta(hours=2)

    db[C.sales].insert_many([
        {"_id": "sale-in", "created_at": in_day, "status": "completed", "deleted_at": None,
         "payment_method": "cash", "total": 100},
        # Exactly at end belongs to the next business day and must not be included.
        {"_id": "sale-next", "created_at": end, "status": "completed", "deleted_at": None,
         "payment_method": "cash", "total": 999},
    ])
    db[C.expenses].insert_one({"_id": "expense-in", "created_at": in_day,
                               "deleted_at": None, "payment_method": "cash", "amount": 10})
    db[C.supplier_payments].insert_one({"_id": "supplier-in", "created_at": in_day,
                                        "payment_method": "cash", "amount": 5})
    db[C.customer_payments].insert_one({"_id": "customer-in", "created_at": in_day,
                                        "payment_method": "cash", "amount": 20})
    db[C.sale_returns].insert_one({"_id": "return-in", "created_at": in_day,
                                   "status": "approved", "deleted_at": None,
                                   "return_type": "cash", "total": 7})

    preview = _build_preview(db, target, opening_cash=20)

    assert preview["sales_cash"] == 100.0
    assert preview["customer_receipts"] == 20.0
    assert preview["expenses_paid"] == 10.0
    assert preview["supplier_paid"] == 5.0
    assert preview["cash_returns"] == 7.0
    assert preview["opening_cash"] == 20.0
    assert preview["expected_cash"] == 118.0
    assert preview["total_sales"] == 100.0
    assert preview["sales_count"] == 1
