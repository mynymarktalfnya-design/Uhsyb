"""Auth endpoints — MongoDB."""
import os
import hashlib
from uuid import uuid4
from datetime import datetime, timezone, timedelta
from fastapi import APIRouter, Depends, HTTPException, Request, Response, status

from database import get_db, C
from models import doc, new_id
from schemas.auth import LoginRequest, UserCreate, UserOut, TokenResponse
from utils.security import hash_password, verify_password, create_access_token, JWT_ACCESS_TOKEN_EXPIRE_MINUTES
from utils.deps import get_current_user, require_admin
from utils.audit import log_action

router = APIRouter(prefix="/api/auth", tags=["auth"])

LOCK_THRESHOLD = 5
LOCK_DURATION_MIN = 15


def _device_fingerprint(request: Request) -> str:
    """Hash a client-provided/device header without storing the raw identifier."""
    supplied = request.headers.get("x-device-id", "").strip()
    user_agent = request.headers.get("user-agent", "")
    raw = supplied or f"{user_agent}|{request.client.host if request.client else ''}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _login_throttle_key(identifier: str, request: Request) -> str:
    return hashlib.sha256(f"{identifier}|{_device_fingerprint(request)}".encode("utf-8")).hexdigest()


def _throttle_is_locked(db, key: str, now: datetime) -> bool:
    row = db[C.login_throttles].find_one({"key": key})
    return bool(row and row.get("locked_until") and row["locked_until"] > now)


def _record_failed_attempt(db, key: str, now: datetime) -> None:
    row = db[C.login_throttles].find_one({"key": key}) or {"attempts": 0}
    attempts = int(row.get("attempts") or 0) + 1
    update = {"attempts": attempts, "last_attempt_at": now}
    if attempts >= LOCK_THRESHOLD:
        update["locked_until"] = now + timedelta(minutes=LOCK_DURATION_MIN)
    db[C.login_throttles].update_one(
        {"key": key},
        {"$set": update, "$setOnInsert": {"_id": uuid4().hex, "key": key}},
        upsert=True,
    )


def _clear_failed_attempts(db, key: str) -> None:
    db[C.login_throttles].delete_one({"key": key})


def _user_dict(u) -> dict:
    return {
        "id": u["_id"], "username": u["username"], "email": u["email"],
        "full_name": u["full_name"], "role": u["role"], "phone": u.get("phone"),
        "is_active": u.get("is_active", True),
        "last_login_at": u.get("last_login_at"),
        "created_at": u.get("created_at"),
    }



def _find_login_user(db, identifier: str):
    """Resolve login identifiers deterministically after restores or imports.

    The configured admin email is authoritative for the short ``admin`` login;
    this prevents a stale duplicate username row from shadowing the real admin.
    """
    active_filter = {"deleted_at": None}
    configured_email = os.environ.get("ADMIN_EMAIL", "").strip().lower()
    if identifier == "admin" and configured_email:
        user = db[C.users].find_one({**active_filter, "email": configured_email})
        if user:
            return user
    user = db[C.users].find_one({**active_filter, "email": identifier})
    if user:
        return user
    return db[C.users].find_one({**active_filter, "username": identifier})


@router.post("/login", response_model=TokenResponse)
def login(payload: LoginRequest, request: Request, response: Response, db = Depends(get_db)):
    identifier = payload.email_or_username.strip().lower()
    now = datetime.now(timezone.utc)
    throttle_key = _login_throttle_key(identifier, request)
    if _throttle_is_locked(db, throttle_key, now):
        raise HTTPException(status_code=429, detail="Too many login attempts from this device. Try again later.")
    u = _find_login_user(db, identifier)

    if not u:
        # A restore can temporarily remove the seed row if it is interrupted.
        # Recreate only the configured admin after verifying the exact secure
        # bootstrap credentials; never create users from arbitrary login input.
        configured_email = os.environ.get("ADMIN_EMAIL", "").strip().lower()
        configured_password = os.environ.get("ADMIN_PASSWORD")
        is_admin_bootstrap = (
            configured_password
            and configured_email
            and identifier in {configured_email, "admin"}
            and payload.password == configured_password
        )
        if not is_admin_bootstrap:
            _record_failed_attempt(db, throttle_key, now)
            raise HTTPException(status_code=401, detail="Invalid credentials")
        admin_id = new_id()
        u = {
            "_id": admin_id,
            "username": "admin",
            "email": configured_email,
            "full_name": "System Administrator",
            "password_hash": hash_password(configured_password),
            "role": "admin",
            "phone": None,
            "is_active": True,
            "last_login_at": None,
            "failed_login_attempts": 0,
            "locked_until": None,
            "created_by": None,
            "created_at": now,
            "updated_at": now,
            "deleted_at": None,
        }
        db[C.users].insert_one(u)

    locked_until = u.get("locked_until")
    if locked_until and locked_until > now:
        raise HTTPException(status_code=423, detail="Account temporarily locked. Try again later.")
    if not u.get("is_active"):
        raise HTTPException(status_code=403, detail="Account disabled")

    if not verify_password(payload.password, u["password_hash"]):
        _record_failed_attempt(db, throttle_key, now)
        new_attempts = (u.get("failed_login_attempts") or 0) + 1
        update = {"failed_login_attempts": new_attempts}
        if new_attempts >= LOCK_THRESHOLD:
            update["locked_until"] = now + timedelta(minutes=LOCK_DURATION_MIN)
        db[C.users].update_one({"_id": u["_id"]}, {"$set": update})
        log_action(db, u["_id"], "login_failed", "users", u["_id"], request=request)
        raise HTTPException(status_code=401, detail="Invalid credentials")

    # success
    db[C.users].update_one({"_id": u["_id"]}, {"$set": {
        "failed_login_attempts": 0, "locked_until": None, "last_login_at": now,
    }})
    _clear_failed_attempts(db, throttle_key)
    log_action(db, u["_id"], "login_success", "users", u["_id"], request=request)

    u["last_login_at"] = now
    jti = uuid4().hex
    expires_at = now + timedelta(minutes=JWT_ACCESS_TOKEN_EXPIRE_MINUTES)
    token = create_access_token(u["_id"], u["username"], u["role"], jti=jti)
    db[C.auth_sessions].insert_one({
        "_id": uuid4().hex, "jti": jti, "user_id": u["_id"],
        "issued_at": now, "expires_at": expires_at, "revoked_at": None,
        "device_fingerprint": _device_fingerprint(request),
    })
    # Use secure=True on HTTPS (production), False on plain HTTP (dev)
    is_https = (
        request.url.scheme == "https"
        or request.headers.get("x-forwarded-proto", "") == "https"
    )
    response.set_cookie(
        key="access_token", value=token, httponly=True, samesite="lax",
        max_age=60 * JWT_ACCESS_TOKEN_EXPIRE_MINUTES, path="/", secure=is_https,
    )
    return TokenResponse(access_token=token, user=UserOut.model_validate(_user_dict(u)))


@router.post("/logout")
def logout(response: Response, current = Depends(get_current_user),
           db = Depends(get_db), request: Request = None):
    response.delete_cookie("access_token", path="/")
    session = getattr(request.state, "auth_session", None) if request else None
    if session:
        db[C.auth_sessions].update_one(
            {"jti": session.get("jti")},
            {"$set": {"revoked_at": datetime.now(timezone.utc)}},
        )
    log_action(db, current["_id"], "logout", "users", current["_id"], request=request)
    return {"detail": "Logged out"}


@router.post("/logout-all")
def logout_all(response: Response, current=Depends(get_current_user),
               db=Depends(get_db), request: Request = None):
    now = datetime.now(timezone.utc)
    result = db[C.auth_sessions].update_many(
        {"user_id": current["_id"], "revoked_at": None},
        {"$set": {"revoked_at": now}},
    )
    response.delete_cookie("access_token", path="/")
    log_action(db, current["_id"], "logout_all", "users", current["_id"],
               after={"revoked_sessions": result.modified_count}, request=request)
    return {"detail": "All sessions revoked", "revoked_sessions": result.modified_count}


@router.get("/me", response_model=UserOut)
def me(current = Depends(get_current_user)):
    return UserOut.model_validate(_user_dict(current))


@router.post("/register", response_model=UserOut, status_code=status.HTTP_201_CREATED)
def register(payload: UserCreate, request: Request, db = Depends(get_db),
             current = Depends(require_admin)):
    """Only admin can register new employees."""
    email = payload.email.lower().strip()
    username = payload.username.lower().strip()
    if db[C.users].find_one({"$or": [{"email": email}, {"username": username}]}):
        raise HTTPException(status_code=409, detail="Email or username already exists")
    now = datetime.now(timezone.utc)
    user_id = new_id()
    role_val = payload.role.value if hasattr(payload.role, "value") else str(payload.role)
    db[C.users].insert_one({
        "_id": user_id, "username": username, "email": email,
        "full_name": payload.full_name,
        "password_hash": hash_password(payload.password),
        "role": role_val, "phone": payload.phone, "is_active": True,
        "last_login_at": None, "failed_login_attempts": 0, "locked_until": None,
        "created_by": current["_id"],
        "created_at": now, "updated_at": now, "deleted_at": None,
    })
    log_action(db, current["_id"], "user_created", "users", user_id,
               after={"username": username, "email": email, "role": role_val}, request=request)
    u = db[C.users].find_one({"_id": user_id})
    return UserOut.model_validate(_user_dict(u))
