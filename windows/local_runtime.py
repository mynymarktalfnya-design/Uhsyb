"""مشرف تشغيل حزمة حُسب على Windows.

يشغّل نسخة الواجهة المبنية وخادم FastAPI الإنتاجي، ولا يعتمد على pnpm أو
تبويب تطوير. تبقى عمليات POS المشفّرة في IndexedDB عند انقطاع الإنترنت، ثم
تُفرّغ تلقائياً عبر طبقة المزامنة عند عودة الاتصال.
"""
from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[1]
BACKEND = ROOT / "market-backend"
STATIC = ROOT / "artifacts" / "market-frontend" / "dist" / "public"
TELEGRAM = ROOT / "scripts" / "telegram_reports_bot.py"
DATA = BACKEND / "data"
LOGS = ROOT / "windows" / "logs"
LOGS.mkdir(parents=True, exist_ok=True)

API_PORT = os.environ.get("PORT", "8080")
UI_PORT = os.environ.get("MMF_FRONTEND_PORT", "5173")
processes: dict[str, tuple[subprocess.Popen, object]] = {}


def load_local_env() -> None:
    """Load a private, untracked Windows env file without printing its values."""
    path = Path(os.environ.get("MMF_LOCAL_ENV", str(ROOT / "windows" / "local.env")))
    if not path.is_file():
        return
    for raw in path.read_text(encoding="utf-8-sig").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key, value = key.strip(), value.strip()
        if key and key.isidentifier():
            os.environ.setdefault(key, value)


def log_path(name: str):
    return (LOGS / f"{name}.log").open("a", encoding="utf-8", buffering=1)


def internet_available() -> bool:
    try:
        with urlopen("https://www.google.com/generate_204", timeout=5) as response:
            return response.status < 500
    except Exception:
        return False


def api_healthy() -> bool:
    try:
        with urlopen(f"http://127.0.0.1:{API_PORT}/api/health", timeout=2) as response:
            return response.status == 200
    except Exception:
        return False


def telegram_configured() -> bool:
    path = DATA / "telegram_settings.json"
    try:
        cfg = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    except Exception:
        cfg = {}
    token = (cfg.get("bot_token") or os.environ.get("TELEGRAM_BOT_TOKEN", "")).strip()
    chat_id = (cfg.get("chat_id") or os.environ.get("TELEGRAM_CHAT_ID", "")).strip()
    return bool(token and chat_id and cfg.get("enabled", True))


def python_runtime() -> str:
    candidate = BACKEND / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    return str(candidate) if candidate.exists() else sys.executable


def start(name: str, command: list[str], cwd: Path):
    current = processes.get(name)
    if current and current[0].poll() is None:
        return
    handle = log_path(name)
    env = os.environ.copy()
    env.setdefault("PYTHONPATH", str(BACKEND))
    env.setdefault("MMF_STATIC_ROOT", str(STATIC))
    processes[name] = (subprocess.Popen(
        command, cwd=str(cwd), env=env, stdout=handle, stderr=subprocess.STDOUT,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    ), handle)


def stop(name: str):
    item = processes.pop(name, None)
    if not item:
        return
    proc, handle = item
    if proc.poll() is None:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()
    try:
        handle.close()
    except Exception:
        pass


def stop_all(*_):
    for name in list(processes):
        stop(name)
    raise SystemExit(0)


def main():
    load_local_env()
    if not (STATIC / "index.html").is_file():
        raise SystemExit(f"Production frontend is missing: {STATIC / 'index.html'}")
    signal.signal(signal.SIGINT, stop_all)
    signal.signal(signal.SIGTERM, stop_all)
    python = python_runtime()
    env_has_db = bool(os.environ.get("NEON_DATABASE_URL") or os.environ.get("MONGO_URL"))
    if not os.environ.get("JWT_SECRET_KEY"):
        print("تحذير: JWT_SECRET_KEY غير مضبوط؛ لن تعمل جلسات الدخول الإنتاجية.")
    api_command = [python, "-m", "uvicorn", "server:app", "--host", "127.0.0.1", "--port", str(API_PORT), "--workers", "1"]
    if not env_has_db:
        print("تحذير: لا يوجد رابط قاعدة بيانات. ستعمل الواجهة محلياً، وستبقى عمليات POS المشفرة في الطابور حتى إعداد القاعدة.")
    else:
        start("api", api_command, BACKEND)
    os.environ["MMF_BACKEND_URL"] = f"http://127.0.0.1:{API_PORT}"
    os.environ["MMF_FRONTEND_PORT"] = str(UI_PORT)
    start("frontend", [python, str(ROOT / "scripts" / "local_production_server.py")], ROOT)
    print(f"حُسب يعمل محلياً: http://127.0.0.1:{UI_PORT}/login")
    print(f"السجلات: {LOGS}")
    previous_online = None
    while True:
        is_online = internet_available()
        healthy = api_healthy()
        if env_has_db and is_online and "api" not in processes:
            print("إعادة تشغيل API بعد عودة الاتصال أو توقف العملية...")
            start("api", api_command, BACKEND)
        if (is_online, healthy) != previous_online:
            print(f"الحالة: الإنترنت={'متصل' if is_online else 'منقطع'}، API={'جاهز' if healthy else 'غير جاهز'}")
            previous_online = (is_online, healthy)
        if is_online and healthy and telegram_configured():
            start("telegram", [python, str(TELEGRAM)], ROOT)
        else:
            stop("telegram")
        for name, item in list(processes.items()):
            if item[0].poll() is not None:
                try:
                    item[1].close()
                except Exception:
                    pass
                processes.pop(name, None)
        time.sleep(15)


if __name__ == "__main__":
    main()
