"""Validated unit conversions used by catalog, sales and returns."""
from decimal import Decimal

WEIGHT_UNITS = {"gram", "kilogram"}
SALE_UNITS = {"piece", "carton", "gram", "kilogram"}


def product_unit(product: dict) -> str:
    unit = str(product.get("unit") or "piece").lower()
    return unit if unit in WEIGHT_UNITS else "piece"


def conversion_factor(sale_unit: str, product: dict) -> Decimal:
    """Return entered quantity -> product stock-unit multiplier."""
    entered = str(sale_unit or "piece").lower()
    base = product_unit(product)
    if base in WEIGHT_UNITS and entered not in WEIGHT_UNITS:
        raise ValueError("منتج الوزن يباع بالجرام أو الكيلو فقط")
    if base not in WEIGHT_UNITS and entered in WEIGHT_UNITS:
        raise ValueError("لا يمكن بيع منتج القطعة أو الكرتون بوحدة وزن")
    if entered == "carton":
        return Decimal(str(product.get("pieces_per_carton", 1) or 1))
    if base == "kilogram" and entered == "gram":
        return Decimal("0.001")
    if base == "gram" and entered == "kilogram":
        return Decimal("1000")
    if entered not in SALE_UNITS:
        raise ValueError("وحدة البيع غير مدعومة")
    return Decimal("1")


def stock_quantity(quantity, sale_unit: str, product: dict) -> Decimal:
    return Decimal(str(quantity)) * conversion_factor(sale_unit, product)


def unit_label(unit: str) -> str:
    return {"piece": "قطعة", "carton": "كرتون", "gram": "جرام", "kilogram": "كيلو"}.get(unit, unit)
