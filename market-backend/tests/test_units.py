from decimal import Decimal

import pytest

from utils.units import conversion_factor, stock_quantity


def test_weight_conversions_are_exact():
    kg_product = {"unit": "kilogram", "sale_price": 800}
    assert conversion_factor("gram", kg_product) == Decimal("0.001")
    assert stock_quantity(250, "gram", kg_product) == Decimal("0.250")
    assert stock_quantity(1.5, "kilogram", kg_product) == Decimal("1.5")


def test_gram_product_converts_kilogram_to_grams():
    gram_product = {"unit": "gram"}
    assert stock_quantity(2, "kilogram", gram_product) == Decimal("2000")


def test_weight_cannot_be_used_for_piece_product():
    with pytest.raises(ValueError):
        conversion_factor("gram", {"unit": "piece"})


def test_carton_keeps_legacy_piece_conversion():
    assert stock_quantity(3, "carton", {"unit": "piece", "pieces_per_carton": 12}) == Decimal("36")
