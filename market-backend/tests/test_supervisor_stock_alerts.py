from pathlib import Path


ROOT = Path(__file__).parents[2]
STOCK_ALERTS = (ROOT / "artifacts/market-frontend/src/pages/StockAlerts.jsx").read_text(encoding="utf-8")
SIDEBAR = (ROOT / "artifacts/market-frontend/src/components/layout/Sidebar.jsx").read_text(encoding="utf-8")


def test_supervisor_stock_alerts_use_alert_endpoint_not_full_catalog():
    assert "api.get('/reports/low-stock')" in STOCK_ALERTS
    assert "api.get('/pos/products'" not in STOCK_ALERTS
    assert "سعر البيع" not in STOCK_ALERTS
    assert "sale_price" not in STOCK_ALERTS


def test_inventory_audit_and_product_catalog_remain_admin_only():
    assert "path: '/dashboard/products'" in SIDEBAR
    assert "roles: ['admin']" in SIDEBAR
    assert "path: '/dashboard/inventory-audits'" in SIDEBAR
    assert "roles: ['admin']" in SIDEBAR
