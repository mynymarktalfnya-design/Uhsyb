"""Return policy shared by sale-return and POS return endpoints."""
from datetime import datetime, timedelta, timezone

RETURN_WINDOW_HOURS = 24


def is_return_window_open(created_at, now=None) -> bool:
    """Return True only while a sale is within the configured 24-hour window."""
    if not created_at:
        return False
    if isinstance(created_at, str):
        try:
            created_at = datetime.fromisoformat(created_at.replace("Z", "+00:00"))
        except ValueError:
            return False
    if not isinstance(created_at, datetime):
        return False
    if created_at.tzinfo is None:
        created_at = created_at.replace(tzinfo=timezone.utc)
    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    return now - created_at <= timedelta(hours=RETURN_WINDOW_HOURS)
