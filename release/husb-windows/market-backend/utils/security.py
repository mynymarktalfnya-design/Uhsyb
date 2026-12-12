"""Security utilities: bcrypt password hashing + JWT token issuance."""
import os
import bcrypt
import jwt
from uuid import uuid4
from datetime import datetime, timezone, timedelta
from typing import Optional

JWT_SECRET_KEY = (
    os.environ.get("JWT_SECRET_KEY")
    or os.environ.get("SESSION_SECRET")
    or os.environ.get("JWT_SECRET")
    or os.environ.get("SECRET_KEY")
)
if not JWT_SECRET_KEY:
    raise RuntimeError(
        "يجب تعيين متغير البيئة JWT_SECRET_KEY أو SESSION_SECRET"
    )
JWT_ALGORITHM = os.environ.get("JWT_ALGORITHM", "HS256")
JWT_ACCESS_TOKEN_EXPIRE_MINUTES = int(os.environ.get("JWT_ACCESS_TOKEN_EXPIRE_MINUTES", "1440"))


def hash_password(password: str) -> str:
    salt = bcrypt.gensalt()
    return bcrypt.hashpw(password.encode("utf-8"), salt).decode("utf-8")


def verify_password(plain: str, hashed: str) -> bool:
    try:
        return bcrypt.checkpw(plain.encode("utf-8"), hashed.encode("utf-8"))
    except Exception:
        return False


def create_access_token(user_id: str, username: str, role: str, expires_minutes: Optional[int] = None, jti: Optional[str] = None) -> str:
    exp = datetime.now(timezone.utc) + timedelta(minutes=expires_minutes or JWT_ACCESS_TOKEN_EXPIRE_MINUTES)
    payload = {
        "sub": user_id,
        "username": username,
        "role": role,
        "type": "access",
        "exp": exp,
        "iat": datetime.now(timezone.utc),
        "jti": jti or uuid4().hex,
    }
    return jwt.encode(payload, JWT_SECRET_KEY, algorithm=JWT_ALGORITHM)


def decode_token(token: str) -> dict:
    return jwt.decode(token, JWT_SECRET_KEY, algorithms=[JWT_ALGORITHM])
