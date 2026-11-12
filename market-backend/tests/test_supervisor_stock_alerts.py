from pathlib import Path
from datetime import datetime, timedelta, timezone
import sys

sys.path.insert(0, str(Path(__file__).parents[1]))
from utils.return_policy import is_return_window_open


ROOT = Path(__file__).parents[2]
STOCK_ALERTS = (ROOT / "artifacts/market-frontend/src/pages/StockAlerts.jsx").read_text(encoding="utf-8")
SIDEBAR = (ROOT / "artifacts/market-frontend/src/components/layout/Sidebar.jsx").read_text(encoding="utf-8")
DASHBOARD = (ROOT / "artifacts/market-frontend/src/pages/Dashboard.jsx").read_text(encoding="utf-8")
WALLETS = (ROOT / "artifacts/market-frontend/src/pages/Wallets.jsx").read_text(encoding="utf-8")
RETURNS = (ROOT / "artifacts/market-frontend/src/components/pos/PosReturnsDialog.jsx").read_text(encoding="utf-8")


def test_supervisor_stock_alerts_use_alert_endpoint_not_full_catalog():
    assert "api.get('/reports/low-stock')" in STOCK_ALERTS
    assert "api.get('/pos/products'" not in STOCK_ALERTS
    assert "سعر البيع" not in STOCK_ALERTS
    assert "sale_price" not in STOCK_ALERTS


def test_inventory_audit_and_product_catalog_remain_admin_only():
    assert "path: '/dashboard/products'" in SIDEBAR
    assert "path: '/dashboard/inventory-audits'" in SIDEBAR
    assert SIDEBAR.count("roles: ['admin']") >= 2


def test_supervisor_dashboard_alerts_do_not_link_to_full_products():
    assert "isSupervisor ? '/dashboard/stock-alerts'" in DASHBOARD
    assert "'/dashboard/products?lowStock=1'" in DASHBOARD
    assert "عرض التنبيهات" in DASHBOARD


def test_wallet_screen_uses_net_real_amounts_after_returns():
    assert "stats?.grand_net" in WALLETS
    assert "value: it.net_total" in WALLETS
    assert "total: it.net_total" in WALLETS
    assert "الصافي الحقيقي" in WALLETS


def test_return_invoice_search_is_optional_and_recent_sales_are_selectable():
    assert "البحث اختياري" in RETURNS
    assert "اختر إحدى الفواتير الأخيرة مباشرة" in RETURNS
    assert "api.get('/sales-returns/search-sales', { params: { q: '', limit: 30 } })" in RETURNS


def test_return_policy_allows_only_last_24_hours():
    now = datetime.now(timezone.utc)
    assert is_return_window_open(now - timedelta(hours=23, minutes=59), now)
    assert is_return_window_open(now - timedelta(hours=24), now)
    assert not is_return_window_open(now - timedelta(hours=24, seconds=1), now)
