"""Safe secret-policy checks.

This module never returns or logs secret values. Secret rotation is performed by the
platform environment/secret manager; the application only validates what it received.
"""
from __future__ import annotations

import os
import re
from typing import Any


_WEBHOOK_SECRET_RE = re.compile(r"^[A-Za-z0-9_-]+$")


def _configured(name: str) -> bool:
    return bool(os.environ.get(name, "").strip())


def _first_configured(*names: str) -> str | None:
    return next((name for name in names if _configured(name)), None)


def _safe_status(name: str, *, required: bool = True, source: str = "environment") -> dict[str, Any]:
    return {
        "name": name,
        "configured": _configured(name),
        "required": required,
        "source": source,
    }


def get_secret_status(*, production: bool = False) -> dict[str, Any]:
    """Return redacted secret health information for an admin-only endpoint."""
    jwt_source = _first_configured("JWT_SECRET_KEY", "SESSION_SECRET", "JWT_SECRET", "SECRET_KEY")
    database_source = _first_configured("NEON_DATABASE_URL", "MONGO_URL")
    items = [
        _safe_status("ADMIN_PASSWORD"),
        {"name": "JWT_SIGNING_KEY", "configured": jwt_source is not None, "required": True, "source": "environment", "resolved_from": jwt_source},
        {"name": "DATABASE_URL", "configured": database_source is not None, "required": True, "source": "environment", "resolved_from": database_source},
        _safe_status("TELEGRAM_BOT_TOKEN"),
        _safe_status("TELEGRAM_CHAT_ID"),
        {"name": "TELEGRAM_WEBHOOK_SECRET", "configured": _configured("TELEGRAM_WEBHOOK_SECRET"), "required": False, "source": "environment", "format_valid": _webhook_format_valid()},
    ]

    weak_defaults = []
    if os.environ.get("ADMIN_PASSWORD", "") in {"Admin@2026", "admin", "password"}:
        weak_defaults.append("ADMIN_PASSWORD")
    for name in ("SECRET_KEY", "JWT_SECRET_KEY", "SESSION_SECRET", "JWT_SECRET"):
        value = os.environ.get(name, "")
        if value and value in {"minimarket-super-secret-jwt-key-2026-secure", "local-test-only-not-production-32-chars-minimum"}:
            weak_defaults.append(name)

    missing_required = [item["name"] for item in items if item["required"] and not item["configured"]]
    webhook_invalid = _configured("TELEGRAM_WEBHOOK_SECRET") and not _webhook_format_valid()
    healthy = not missing_required and not weak_defaults and not webhook_invalid
    if production and os.environ.get("ALLOW_MONGOMOCK", "").lower() in {"1", "true", "yes"}:
        healthy = False

    return {
        "healthy": healthy,
        "environment": "production" if production else "development",
        "items": items,
        "missing_required": missing_required,
        "weak_defaults": weak_defaults,
        "webhook_format_valid": not webhook_invalid,
        "policy": {
            "values_are_read_from_environment": True,
            "values_are_never_returned": True,
            "rotation_action": "Update the secret in the platform secret manager, then restart the service and refresh this check.",
        },
    }


def validate_production_secrets() -> None:
    """Fail closed before production starts when secret policy is unhealthy."""
    status = get_secret_status(production=True)
    if not status["healthy"]:
        problems = status["missing_required"] + status["weak_defaults"]
        if not status["webhook_format_valid"]:
            problems.append("TELEGRAM_WEBHOOK_SECRET_FORMAT")
        detail = ", ".join(problems) or "secret policy check failed"
        raise RuntimeError(f"Production secret policy rejected: {detail}")


def _webhook_format_valid() -> bool:
    value = os.environ.get("TELEGRAM_WEBHOOK_SECRET", "").strip()
    return bool(value) and bool(_WEBHOOK_SECRET_RE.fullmatch(value))
