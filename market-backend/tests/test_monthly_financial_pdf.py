from pathlib import Path

REPORTS = Path(__file__).resolve().parents[2] / "artifacts" / "market-frontend" / "src" / "pages" / "Reports.jsx"
PDF = Path(__file__).resolve().parents[2] / "artifacts" / "market-frontend" / "src" / "lib" / "pdfExport.js"
PRINT = Path(__file__).resolve().parents[2] / "artifacts" / "market-frontend" / "src" / "print.css"


def test_monthly_financial_print_uses_real_daily_rows_and_blocks_empty_months():
    source = REPORTS.read_text(encoding="utf-8")
    assert "لا توجد عمليات لهذا الشهر" in source
    assert "اختر شهرًا يحتوي على مبيعات أو مشتريات أو مصروفات" in source
    assert "const daily = Array.isArray(month?.daily) ? month.daily : [];" in source
    assert "const sumDaily = (key)" in source
    assert "const salesTotal = total('sales_total');" in source


def test_monthly_financial_pdf_is_explicitly_rtl():
    source = PDF.read_text(encoding="utf-8")
    assert '<div dir="rtl" style="padding:0 0 18px;background:#fff;">' in source
    assert '<table dir="rtl" style="width:100%;border-collapse:collapse;">' in source


def test_pdf_branding_and_print_ready_invoice_header():
    source = PDF.read_text(encoding="utf-8")
    assert "STORE_LOGO_DATA_URL" in source
    assert 'alt="شعار ${BRAND.name}"' in source
    assert "${BRAND.address} • ${BRAND.phone}" in source
    assert "تفاصيل الأصناف" in source
    assert "page-break-inside:avoid" in source
    assert 'alt="شعار المتجر"' in source


def test_statement_print_styles_force_arabic_rtl_flow():
    source = PRINT.read_text(encoding="utf-8")
    assert "direction: rtl" in source
    assert "unicode-bidi: embed" in source
    assert "unicode-bidi: plaintext" in source
    assert "Noto Kufi Arabic" in source
