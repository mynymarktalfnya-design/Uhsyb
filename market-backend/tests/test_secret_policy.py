import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[1]))
from utils.secrets import get_secret_status, validate_production_secrets


def _set_secure_env(monkeypatch):
    values = {
        "ADMIN_PASSWORD": "A-new-admin-password-2026",
        "JWT_SECRET_KEY": "a-long-random-jwt-signing-key-2026",
        "NEON_DATABASE_URL": "postgresql://configured.example/db",
        "TELEGRAM_BOT_TOKEN": "configured-token",
        "TELEGRAM_CHAT_ID": "123456",
        "TELEGRAM_WEBHOOK_SECRET": "SafeHook_9x-2026",
    }
    for key, value in values.items():
        monkeypatch.setenv(key, value)
    for key in ("SESSION_SECRET", "JWT_SECRET", "SECRET_KEY", "MONGO_URL", "ALLOW_MONGOMOCK"):
        monkeypatch.delenv(key, raising=False)


def test_secret_status_is_healthy_and_never_returns_values(monkeypatch):
    _set_secure_env(monkeypatch)
    result = get_secret_status(production=True)

    assert result["healthy"] is True
    assert result["missing_required"] == []
    assert result["weak_defaults"] == []
    serialized = str(result)
    assert "configured-token" not in serialized
    assert "postgresql://configured.example/db" not in serialized


def test_secret_status_detects_weak_defaults_and_invalid_webhook(monkeypatch):
    monkeypatch.setenv("ADMIN_PASSWORD", "Admin@2026")
    monkeypatch.setenv("JWT_SECRET_KEY", "local-test-only-not-production-32-chars-minimum")
    monkeypatch.setenv("MONGO_URL", "mongodb://configured.example")
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "configured-token")
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "123456")
    monkeypatch.setenv("TELEGRAM_WEBHOOK_SECRET", "سر غير صالح!")

    result = get_secret_status(production=False)

    assert result["healthy"] is False
    assert "ADMIN_PASSWORD" in result["weak_defaults"]
    assert "JWT_SECRET_KEY" in result["weak_defaults"]
    assert result["webhook_format_valid"] is False


def test_production_rejects_mongomock(monkeypatch):
    _set_secure_env(monkeypatch)
    monkeypatch.setenv("ALLOW_MONGOMOCK", "true")

    result = get_secret_status(production=True)

    assert result["healthy"] is False


def test_production_startup_fails_closed(monkeypatch):
    _set_secure_env(monkeypatch)
    monkeypatch.setenv("ALLOW_MONGOMOCK", "true")

    try:
        validate_production_secrets()
    except RuntimeError as exc:
        assert "secret policy" in str(exc)
    else:
        raise AssertionError("production startup must reject mongomock")
