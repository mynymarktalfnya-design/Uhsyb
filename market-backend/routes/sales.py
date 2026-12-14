"""POS Sales + Shifts — MongoDB. Note: MongoDB transactions need replica set;
we use atomic per-doc updates + best-effort consistency for the in-store flow."""
from datetime import datetime, timezone, date as _date
from decimal import Decimal
from fastapi import APIRouter, Depends, HTTPException, Request, Query
from typing import List, Optional

from database import get_db, C
from models import new_id, MovementType, SaleStatus, ShiftStatus
from schemas.sales import (
    SaleCreate, SaleOut, SaleItemOut, ShiftOpen, ShiftClose, ShiftOut,
)
from utils.deps import get_current_user, require_cashier, require_manager, require_admin
from utils.audit import log_action
from utils.time import business_now, business_today, day_range_utc
from utils.accounting import customer_account_totals
from utils.return_policy import RETURN_WINDOW_HOURS, is_return_window_open
from utils.units import conversion_factor, stock_quantity

router = APIRouter(prefix="/api", tags=["sales"])

VALID_PAYMENT_METHODS = {"cash", "jaib", "fluusak", "hasib", "banki",
                          "bank_transfer", "credit", "card"}
WALLET_PAYMENT_METHODS = {"jaib", "fluusak", "hasib"}


def _stock_quantity(item, product) -> float:
    """Convert an entered sale quantity to the product's stock base unit."""
    try:
        return float(stock_quantity(item.quantity, item.sale_unit, product))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


def _generate_invoice_no(db) -> str:
    today = business_now().strftime("%Y%m%d")
    prefix = f"INV-{today}-"
    count = db[C.sales].count_documents({"invoice_no": {"$regex": f"^{prefix}"}})
    return f"{prefix}{count + 1:05d}"


def _wallet_balances_today(db):
    """Net completed sales per wallet for the current business day."""
    start, end = day_range_utc(business_today())
    sales_rows = db[C.sales].find({
        "status": SaleStatus.completed.value,
        "deleted_at": None,
        "payment_method": {"$in": list(WALLET_PAYMENT_METHODS)},
        "created_at": {"$gte": start, "$lte": end},
    }, {"total": 1, "payment_method": 1})
    balances = {method: 0.0 for method in WALLET_PAYMENT_METHODS}
    for row in sales_rows:
        method = row.get("payment_method")
        balances[method] += float(row.get("total", 0) or 0)

    return_rows = db[C.sale_returns].find({
        "status": "approved",
        "deleted_at": None,
        "created_at": {"$gte": start, "$lte": end},
    }, {"total": 1, "return_type": 1, "payment_method": 1, "sale_id": 1})
    for row in return_rows:
        method = row.get("payment_method")
        if not method and row.get("sale_id"):
            original = db[C.sales].find_one({"_id": row["sale_id"]}, {"payment_method": 1}) or {}
            method = original.get("payment_method") or row.get("return_type")
        if method in balances:
            balances[method] -= float(row.get("total", 0) or 0)

    return {method: round(max(0.0, amount), 2) for method, amount in balances.items()}


def _wallet_balance_today(db, payment_method: str):
    if payment_method not in WALLET_PAYMENT_METHODS:
        return None
    return _wallet_balances_today(db).get(payment_method, 0.0)


def _sale_to_out(s, db, include_payment_balance=False) -> dict:
    wallet_balances = _wallet_balances_today(db) if include_payment_balance else None
    items_docs = list(db[C.sale_items].find({"sale_id": s["_id"]}))
    items = []
    for it in items_docs:
        p = db[C.products].find_one({"_id": it["product_id"]}, {"name": 1})
        items.append({
            "id": it["_id"], "product_id": it["product_id"],
            "product_name": p["name"] if p else None,
            "quantity": it["quantity"], "unit_price": it["unit_price"],
            "discount": it.get("discount", 0), "tax": it.get("tax", 0),
            "total": it["total"],
            "sale_unit": it.get("sale_unit", "piece"),
            "pieces_per_carton": it.get("pieces_per_carton"),
        })
    return SaleOut.model_validate({
        "id": s["_id"], "invoice_no": s["invoice_no"],
        "cashier_id": s["cashier_id"], "customer_id": s.get("customer_id"),
        "subtotal": s.get("subtotal", 0), "discount_amount": s.get("discount_amount", 0),
        "tax_amount": s.get("tax_amount", 0), "total": s["total"],
        "paid_amount": s.get("paid_amount", 0), "change_amount": s.get("change_amount", 0),
        "payment_method": s.get("payment_method"), "status": s.get("status", "completed"),
        "items": [SaleItemOut.model_validate(i) for i in items],
        "created_at": s["created_at"],
        "payment_balance": wallet_balances.get(s.get("payment_method")) if wallet_balances else None,
        "wallet_balances": wallet_balances,
    })


@router.post("/sales", response_model=SaleOut, status_code=201)
def create_sale(payload: SaleCreate, request: Request,
                db = Depends(get_db), current = Depends(require_cashier)):
    idempotency_key = request.headers.get("Idempotency-Key")
    if idempotency_key:
        previous = db[C.sales].find_one({
            "idempotency_key": idempotency_key,
            "cashier_id": current["_id"],
            "deleted_at": None,
        })
        if previous:
            return _sale_to_out(previous, db, include_payment_balance=True)
    if payload.payment_method not in VALID_PAYMENT_METHODS:
        raise HTTPException(status_code=400, detail="Invalid payment method")
    if payload.payment_method == "credit" and not payload.customer_id:
        raise HTTPException(status_code=400, detail="آجل يتطلب اختيار عميل")
    if payload.shift_id:
        shift = db[C.shifts].find_one({
            "_id": payload.shift_id,
            "cashier_id": current["_id"],
            "status": ShiftStatus.open.value,
        })
        if not shift:
            raise HTTPException(status_code=400, detail="الوردية المحددة غير مفتوحة لهذا المستخدم")

    # Fetch all products
    product_ids = [it.product_id for it in payload.items]
    products = list(db[C.products].find({
        "_id": {"$in": product_ids}, "deleted_at": None,
    }))
    prod_map = {p["_id"]: p for p in products}
    if len(prod_map) != len(set(product_ids)):
        raise HTTPException(status_code=400, detail="One or more products not found")

    today = business_today()
    requested_stock = {}
    for it in payload.items:
        p = prod_map[it.product_id]
        requested_stock[it.product_id] = requested_stock.get(it.product_id, 0.0) + _stock_quantity(it, p)
        stock_qty = requested_stock[it.product_id]
        if float(p.get("current_stock", 0)) < stock_qty:
            raise HTTPException(status_code=400,
                detail=f"المخزون غير كافٍ لـ '{p['name']}' (المتوفر: {p.get('current_stock')}, المطلوب: {stock_qty})")
        ed = p.get("expiry_date")
        if ed:
            ed_d = ed.date() if hasattr(ed, "date") else ed
            if ed_d < today:
                raise HTTPException(status_code=400,
                                    detail=f"المنتج '{p['name']}' منتهي الصلاحية ({ed_d.isoformat()}) — لا يمكن بيعه")
        if p.get("has_expiry") and not p.get("expiry_date"):
            raise HTTPException(status_code=400,
                                detail=f"المنتج '{p['name']}' يفتقر إلى تاريخ صلاحية — لا يمكن بيعه")

    now = datetime.now(timezone.utc)
    invoice_no = _generate_invoice_no(db)
    sale_id = new_id()

    subtotal = Decimal("0")
    item_docs = []
    for it in payload.items:
        p = prod_map[it.product_id]
        try:
            unit_factor = conversion_factor(it.sale_unit, p)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        ppc = int(p.get("pieces_per_carton", 1) or 1) if it.sale_unit == "carton" else 1
        effective_unit_price = Decimal(str(p.get("sale_price", it.unit_price))) * unit_factor
        line_total = Decimal(str(it.quantity)) * effective_unit_price
        stock_quantity = Decimal(str(it.quantity)) * unit_factor
        cost_price = Decimal(str(p.get("cost_price", 0) or 0))
        subtotal += line_total
        item_docs.append({
            "_id": new_id(), "sale_id": sale_id,
            "product_id": it.product_id,
            "quantity": float(it.quantity), "unit_price": float(effective_unit_price),
            "stock_quantity": float(stock_quantity),
            "discount": 0.0, "tax": 0.0, "total": float(line_total),
            # Keep accounting inputs on the immutable sale line. Product prices
            # can change later and deleted products must not erase historical COGS.
            "cost_price": float(cost_price),
            "cost_total": float(cost_price * stock_quantity),
            "sale_unit": it.sale_unit, "pieces_per_carton": ppc if it.sale_unit == "carton" else None,
            "created_at": now,
        })

    carton_settings = db[C.settings].find_one({"key": "carton_sales"})
    carton_discount_percent = Decimal(str(
        (carton_settings or {}).get("value", {}).get("discount_percent", 0)
        if isinstance((carton_settings or {}).get("value", {}), dict) else 0
    ))
    carton_subtotal = sum(
        Decimal(str(item["total"])) for item in item_docs if item.get("sale_unit") == "carton"
    )
    discount_amount = (carton_subtotal * carton_discount_percent / Decimal("100")).quantize(Decimal("0.01"))
    total = max(Decimal("0"), subtotal - discount_amount)
    # Carton discounts apply only to carton lines. Store each line's realized
    # revenue so profit reports do not accidentally use pre-discount totals.
    for item in item_docs:
        gross_line = Decimal(str(item["total"]))
        line_discount = (
            (discount_amount * gross_line / carton_subtotal).quantize(Decimal("0.01"))
            if item.get("sale_unit") == "carton" and carton_subtotal > 0 else Decimal("0")
        )
        item["net_total"] = float(gross_line - line_discount)
    customer = None
    if payload.payment_method == "credit":
        customer = db[C.customers].find_one({
            "_id": payload.customer_id,
            "deleted_at": None,
            "$or": [{"is_active": True}, {"is_active": {"$exists": False}}],
        })
        if not customer:
            raise HTTPException(status_code=404, detail="العميل غير موجود أو غير نشط")
        credit_limit = Decimal(str(customer.get("credit_limit", 0) or 0))
        current_balance = Decimal(str(customer_account_totals(db, payload.customer_id)["balance"]))
        if credit_limit > 0 and current_balance + total > credit_limit:
            raise HTTPException(
                status_code=400,
                detail=f"تجاوز حد الائتمان. المتاح للعميل: {credit_limit - current_balance:.2f}",
            )
        paid_amount = Decimal("0")
        change_amount = Decimal("0")
    else:
        paid_amount = total
        change_amount = Decimal("0")

    sale_doc = {
        "_id": sale_id, "invoice_no": invoice_no,
        "shift_id": payload.shift_id, "cashier_id": current["_id"],
        "customer_id": payload.customer_id,
        "subtotal": float(subtotal), "discount_amount": float(discount_amount), "tax_amount": 0.0,
        "total": float(total), "paid_amount": float(paid_amount),
        "change_amount": float(change_amount),
        "payment_method": payload.payment_method,
        "status": SaleStatus.completed.value,
        "notes": payload.notes,
        "idempotency_key": idempotency_key,
        "created_at": now, "updated_at": now, "deleted_at": None,
    }
    db[C.sales].insert_one(sale_doc)
    db[C.sale_items].insert_many(item_docs)

    # Decrement product stock + inventory movements
    decremented = []
    for product_id, stock_qty in requested_stock.items():
        result = db[C.products].update_one(
            {"_id": product_id, "current_stock": {"$gte": stock_qty}},
            {"$inc": {"current_stock": -stock_qty}, "$set": {"updated_at": now}},
        )
        if result.matched_count == 0:
            # A concurrent sale may have consumed the stock after validation.
            for rollback_id, rollback_qty in decremented:
                db[C.products].update_one(
                    {"_id": rollback_id},
                    {"$inc": {"current_stock": rollback_qty}, "$set": {"updated_at": now}},
                )
            db[C.sale_items].delete_many({"sale_id": sale_id})
            db[C.sales].delete_one({"_id": sale_id})
            raise HTTPException(status_code=409, detail="تغيّر المخزون أثناء البيع، أعد المحاولة")
        decremented.append((product_id, stock_qty))

    for product_id, stock_qty in requested_stock.items():
        db[C.inventory_movements].insert_one({
            "_id": new_id(), "product_id": product_id,
            "movement_type": MovementType.sale.value,
            "quantity": -stock_qty,
            "reference_table": "sales", "reference_id": sale_id,
            "user_id": current["_id"], "notes": f"Sale {invoice_no}",
            "created_at": now,
        })

    if payload.payment_method == "credit":
        computed_balance = customer_account_totals(db, payload.customer_id)["balance"]
        db[C.customers].update_one(
            {"_id": payload.customer_id},
            {"$set": {"balance": computed_balance, "updated_at": now}},
        )

    if payload.payment_method != "credit":
        db[C.sale_payments].insert_one({
            "_id": new_id(), "sale_id": sale_id,
            "method": payload.payment_method,
            "amount": float(total), "created_at": now,
        })

    log_action(db, current["_id"], "sale_created", "sales", sale_id,
               after={"invoice_no": invoice_no, "total": str(total),
                      "payment_method": payload.payment_method,
                      "customer_id": payload.customer_id}, request=request)

    s = db[C.sales].find_one({"_id": sale_id})
    return _sale_to_out(s, db, include_payment_balance=True)


@router.get("/sales", response_model=List[SaleOut])
def list_sales(date_from: Optional[str] = None, date_to: Optional[str] = None,
               cashier_id: Optional[str] = None, limit: int = Query(100, le=2000),
               db = Depends(get_db), current = Depends(get_current_user)):
    filt = {"deleted_at": None}
    if current.role == "cashier":
        filt["cashier_id"] = current["_id"]
    elif cashier_id:
        filt["cashier_id"] = cashier_id
    if date_from or date_to:
        rng = {}
        if date_from:
            rng["$gte"] = (
                datetime.fromisoformat(date_from.replace("Z", "+00:00"))
                if "T" in date_from else day_range_utc(_date.fromisoformat(date_from))[0]
            )
        if date_to:
            rng["$lte"] = (
                datetime.fromisoformat(date_to.replace("Z", "+00:00"))
                if "T" in date_to else day_range_utc(_date.fromisoformat(date_to))[1]
            )
        filt["created_at"] = rng
    rows = list(db[C.sales].find(filt).sort("created_at", -1).limit(limit))
    return [_sale_to_out(s, db) for s in rows]


@router.get("/sales/{sale_id}", response_model=SaleOut)
def get_sale(sale_id: str, db = Depends(get_db), current = Depends(get_current_user)):
    s = db[C.sales].find_one({"_id": sale_id, "deleted_at": None})
    if not s:
        raise HTTPException(status_code=404, detail="Sale not found")
    if current.role == "cashier" and s["cashier_id"] != current["_id"]:
        raise HTTPException(status_code=403, detail="لا تملك صلاحية مشاهدة هذه الفاتورة")
    return _sale_to_out(s, db)


@router.post("/sales/{sale_id}/void", status_code=200)
def void_sale(sale_id: str, request: Request, db = Depends(get_db),
              current = Depends(require_admin)):
    s = db[C.sales].find_one({"_id": sale_id, "deleted_at": None})
    if not s:
        raise HTTPException(status_code=404, detail="Sale not found")
    if s["status"] == SaleStatus.voided.value:
        raise HTTPException(status_code=400, detail="Sale already voided")

    now = datetime.now(timezone.utc)
    items = list(db[C.sale_items].find({"sale_id": sale_id}))
    for it in items:
        restore_qty = float(it["quantity"]) * (
            int(it.get("pieces_per_carton", 1) or 1)
            if it.get("sale_unit") == "carton" else 1
        )
        db[C.products].update_one({"_id": it["product_id"]},
                                  {"$inc": {"current_stock": restore_qty},
                                   "$set": {"updated_at": now}})
        db[C.inventory_movements].insert_one({
            "_id": new_id(), "product_id": it["product_id"],
            "movement_type": MovementType.return_in.value,
            "quantity": restore_qty,
            "reference_table": "sales", "reference_id": sale_id,
            "user_id": current["_id"], "notes": f"Void {s['invoice_no']}",
            "created_at": now,
        })

    if s.get("payment_method") == "credit" and s.get("customer_id"):
        db[C.customers].update_one({"_id": s["customer_id"]},
                                   {"$inc": {"balance": -float(s["total"])}})

    db[C.sales].update_one({"_id": sale_id},
                           {"$set": {"status": SaleStatus.voided.value, "updated_at": now}})
    log_action(db, current["_id"], "sale_voided", "sales", sale_id, request=request)
    return {"detail": "Sale voided", "invoice_no": s["invoice_no"]}


# ─── Shifts ───
def _money(value) -> float:
    return round(float(value or 0), 2)


def _shift_cash_summary(db, shift: dict, now=None) -> dict:
    """Calculate one shift from immutable sale/return/expense records."""
    opened_at = shift.get("opened_at")
    until = now or shift.get("closed_at") or datetime.now(timezone.utc)
    sales = list(db[C.sales].find({
        "shift_id": shift["_id"], "status": SaleStatus.completed.value,
        "deleted_at": None,
    }))
    by_payment = {}
    for sale in sales:
        method = sale.get("payment_method") or "cash"
        row = by_payment.setdefault(method, {"total": 0.0, "count": 0})
        row["total"] += float(sale.get("total", 0) or 0)
        row["count"] += 1
    sale_ids = [s["_id"] for s in sales]
    returns = list(db[C.sale_returns].find({
        "sale_id": {"$in": sale_ids}, "status": "approved", "deleted_at": None,
    })) if sale_ids else []
    total_returns = sum(float(r.get("total", 0) or 0) for r in returns)
    cash_returns = sum(
        float(r.get("total", 0) or 0) for r in returns
        if (r.get("return_type") or "cash") == "cash"
        and (r.get("payment_method") or "cash") == "cash"
    )
    expenses = list(db[C.expenses].find({
        "created_by": shift.get("cashier_id"), "deleted_at": None,
        "created_at": {"$gte": opened_at, "$lt": until},
        "$or": [{"payment_method": "cash"}, {"payment_method": {"$exists": False}}],
    })) if opened_at else []
    cash_expenses = sum(float(e.get("amount", 0) or 0) for e in expenses)
    wallet_methods = {"jaib", "fluusak", "hasib"}
    wallet_totals = {
        method: _money(by_payment.get(method, {}).get("total", 0))
        - _money(sum(float(r.get("total", 0) or 0) for r in returns
                     if r.get("payment_method") == method))
        for method in wallet_methods
    }
    cash_sales = float(by_payment.get("cash", {}).get("total", 0) or 0)
    expected_cash = float(shift.get("opening_cash", 0) or 0) + cash_sales - cash_expenses - cash_returns
    actual_cash = shift.get("closing_cash")
    return {
        "sales_total": _money(sum(float(s.get("total", 0) or 0) for s in sales)),
        "sales_count": len(sales), "cash_sales": _money(cash_sales),
        "by_payment": by_payment, "wallet_totals": wallet_totals,
        "total_returns": _money(total_returns), "cash_returns": _money(cash_returns),
        "total_expenses": _money(cash_expenses), "cash_expenses": _money(cash_expenses),
        "expected_cash": _money(expected_cash), "actual_cash": _money(actual_cash),
        "variance": _money(float(actual_cash) - expected_cash) if actual_cash is not None else None,
    }


def _shift_out(s, db=None) -> dict:
    summary = _shift_cash_summary(db, s) if db is not None else {}
    user = db[C.users].find_one({"_id": s.get("cashier_id")}, {"full_name": 1, "username": 1}) if db is not None else None
    return {
        "id": s["_id"], "cashier_id": s["cashier_id"],
        "cashier_name": (user or {}).get("full_name") or (user or {}).get("username") or "—",
        "opened_at": s.get("opened_at"), "closed_at": s.get("closed_at"),
        "opening_cash": s.get("opening_cash", 0), "closing_cash": s.get("closing_cash"),
        "expected_cash": s.get("expected_cash"), "variance": s.get("variance"),
        "status": s.get("status", "open"), "notes": s.get("notes"),
        **summary,
    }


@router.post("/shifts/open", response_model=ShiftOut)
def open_shift(payload: ShiftOpen, request: Request, db = Depends(get_db),
               current = Depends(require_cashier)):
    if db[C.shifts].find_one({"cashier_id": current["_id"], "status": ShiftStatus.open.value}):
        raise HTTPException(status_code=400, detail="لديك وردية مفتوحة بالفعل")
    sid = new_id()
    now = datetime.now(timezone.utc)
    db[C.shifts].insert_one({
        "_id": sid, "cashier_id": current["_id"], "opened_at": now,
        "opening_cash": float(payload.opening_cash), "closing_cash": None,
        "expected_cash": None, "variance": None,
        "status": ShiftStatus.open.value, "notes": payload.notes,
        "created_at": now, "updated_at": now,
    })
    log_action(db, current["_id"], "shift_opened", "shifts", sid, request=request)
    s = db[C.shifts].find_one({"_id": sid})
    return ShiftOut.model_validate(_shift_out(s, db))


@router.post("/shifts/{shift_id}/close", response_model=ShiftOut)
def close_shift(shift_id: str, payload: ShiftClose, request: Request,
                db = Depends(get_db), current = Depends(require_cashier)):
    s = db[C.shifts].find_one({"_id": shift_id, "cashier_id": current["_id"]})
    if not s:
        raise HTTPException(status_code=404, detail="Shift not found")
    if s["status"] != ShiftStatus.open.value:
        raise HTTPException(status_code=400, detail="الوردية ليست مفتوحة")
    now = datetime.now(timezone.utc)
    summary = _shift_cash_summary(db, s, now=now)
    expected = summary["expected_cash"]
    variance = _money(float(payload.closing_cash) - expected)
    db[C.shifts].update_one({"_id": shift_id}, {"$set": {
        "closing_cash": float(payload.closing_cash),
        "expected_cash": expected, "variance": variance,
        "cash_summary": summary,
        "closed_at": now, "status": ShiftStatus.closed.value,
        "notes": (s.get("notes") or "") + ("\n" + payload.notes if payload.notes else ""),
        "updated_at": now,
    }})
    log_action(db, current["_id"], "shift_closed", "shifts", shift_id,
               after={"variance": str(variance)}, request=request)
    s = db[C.shifts].find_one({"_id": shift_id})
    return ShiftOut.model_validate(_shift_out(s, db))


@router.get("/shifts/current", response_model=Optional[ShiftOut])
def current_shift(db = Depends(get_db), current = Depends(require_cashier)):
    s = db[C.shifts].find_one({"cashier_id": current["_id"], "status": ShiftStatus.open.value})
    return ShiftOut.model_validate(_shift_out(s, db)) if s else None


@router.get("/shifts", response_model=List[ShiftOut])
def list_shifts(db = Depends(get_db), _u = Depends(require_manager)):
    rows = list(db[C.shifts].find({}).sort("opened_at", -1).limit(100))
    return [ShiftOut.model_validate(_shift_out(s, db)) for s in rows]


# ─── Returnable items (used by POS returns dialog) ───────────────────────────

@router.get("/sales/{sale_id}/returnable-items")
def returnable_items(sale_id: str, db=Depends(get_db), _u=Depends(require_cashier)):
    """Return items from a sale that can still be returned (accounting for prior returns)."""
    sale = db[C.sales].find_one({"_id": sale_id, "deleted_at": None})
    if not sale:
        raise HTTPException(status_code=404, detail="الفاتورة غير موجودة")
    if sale.get("status") != SaleStatus.completed.value:
        raise HTTPException(status_code=400, detail="لا يمكن إرجاع فاتورة ملغاة أو غير مكتملة")
    if not is_return_window_open(sale.get("created_at")):
        raise HTTPException(status_code=400, detail=f"انتهت مهلة المرتجع؛ يسمح بالإرجاع خلال {RETURN_WINDOW_HOURS} ساعة من وقت البيع")

    items = list(db[C.sale_items].find({"sale_id": sale_id}))

    # Pre-fetch products
    prod_ids = [it["product_id"] for it in items]
    prod_map = {p["_id"]: p for p in db[C.products].find(
        {"_id": {"$in": prod_ids}}, {"name": 1, "sku": 1}
    )}

    result_items = []
    for it in items:
        # Sum already-returned qty (approved OR pending) for this sale_item
        agg = list(db[C.sale_return_items].aggregate([
            {"$match": {"sale_item_id": it["_id"]}},
            {"$lookup": {
                "from": C.sale_returns,
                "localField": "return_id",
                "foreignField": "_id",
                "as": "ret",
            }},
            {"$unwind": "$ret"},
            {"$match": {"ret.status": {"$in": ["pending", "approved"]}}},
            {"$group": {"_id": None, "total": {"$sum": "$quantity"}}},
        ]))
        previously_returned = float(agg[0]["total"]) if agg else 0.0
        sold_qty = float(it.get("quantity", 0))
        remaining = max(0.0, sold_qty - previously_returned)

        prod = prod_map.get(it["product_id"], {})
        result_items.append({
            "sale_item_id": it["_id"],
            "product_id": it["product_id"],
            "product_name": prod.get("name", "—"),
            "product_sku": prod.get("sku"),
            "sold_quantity": sold_qty,
            "previously_returned": previously_returned,
            "remaining_returnable": remaining,
            "unit_price": float(it.get("unit_price", 0)),
            "line_total": float(it.get("total", 0)),
        })

    return {
        "sale_id": sale_id,
        "invoice_no": sale.get("invoice_no"),
        "total": float(sale.get("total", 0)),
        "customer_name": None,  # enriched below if customer exists
        "items": result_items,
    }
