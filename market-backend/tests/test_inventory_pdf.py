import os
import sys
from pathlib import Path

os.environ.pop("NEON_DATABASE_URL", None)
os.environ.pop("MONGO_URL", None)
os.environ["ALLOW_MONGOMOCK"] = "true"
sys.path.insert(0, str(Path(__file__).parents[1]))

from routes import telegram
import inventory_audit_report


class FakeProducts:
    def find(self, *_args, **_kwargs):
        return self

    def sort(self, *_args, **_kwargs):
        return [
            {
                "_id": "p-1", "sku": "SKU-001", "name": "منتج اختبار 1",
                "cost_price": 10, "sale_price": 15, "current_stock": 48,
                "unit": "carton", "pieces_per_carton": 24,
                "deleted_at": None,
            },
            {
                "_id": "p-2", "sku": "SKU-002", "name": "منتج اختبار 2",
                "cost_price": 20, "sale_price": 30, "current_stock": 2,
                "deleted_at": None,
            },
        ]


class FakeBarcodes:
    def find(self, *_args, **_kwargs):
        return []


class FakeDb:
    def __getitem__(self, key):
        if key == telegram.C.products:
            return FakeProducts()
        if key == telegram.C.barcodes:
            return FakeBarcodes()
        raise AssertionError(f"unexpected collection: {key}")


def test_inventory_pdf_is_nonempty_and_pdf():
    original = telegram.db
    telegram.db = FakeDb()
    try:
        content = telegram._inventory_pdf()
    finally:
        telegram.db = original
    assert content.startswith(b"%PDF")
    assert len(content) > 1200


def test_arabic_text_is_shaped_for_reportlab():
    shaped = telegram._rtl("جرد المخزون")
    assert shaped != "جرد المخزون"


def test_telegram_inventory_report_excludes_profit_columns():
    source = Path(__file__).parents[1].joinpath("routes", "telegram.py").read_text(encoding="utf-8")
    start = source.index("def _inventory_pdf")
    end = source.index("def _send_requested_report", start)
    report_source = source[start:end]
    assert "الربح" not in report_source
    assert "مع الأرباح" not in report_source
    assert "render_inventory_pdf" in report_source


def test_shared_inventory_renderer_is_profit_free_and_has_required_columns():
    source = Path(__file__).parents[1].joinpath("inventory_audit_report.py").read_text(encoding="utf-8")
    assert "الربح" not in source
    assert "قيمة المخزون بالتكلفة" in source
    assert "عدد القطع" in source
    assert "عدد الكراتين" in source
    assert "قطعة/كرتون" in source


def test_inventory_renderer_uses_readable_typography_and_contrast():
    source = Path(__file__).parents[1].joinpath("inventory_audit_report.py").read_text(encoding="utf-8")
    assert 'fontSize=8.2' in source
    assert '#0b2340' in source
    assert '#eef4f8' in source
