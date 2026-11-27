"""Authentication, password hashing, JWT tokens, and RBAC helpers for LumiGrid."""

import base64
import hashlib
import hmac
import json
import secrets
import time
import uuid
from typing import Optional

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel

from backend.lumigrid.config import get_settings
from backend.lumigrid.models import UserRole

PBKDF2_ITERATIONS = 200_000
bearer_scheme = HTTPBearer(auto_error=False)


class TokenPayload(BaseModel):
    user_id: uuid.UUID
    email: str
    legal_full_name: str
    role: UserRole
    region_id: Optional[str] = None
    admin_level: Optional[int] = None
    exp: int


def hash_password(password: str) -> str:
    """Hash a password using PBKDF2-HMAC-SHA256 with a random 16-byte salt."""
    salt = secrets.token_hex(16)
    dk = hashlib.pbkdf2_hmac(
        "sha256",
        password.encode("utf-8"),
        bytes.fromhex(salt),
        PBKDF2_ITERATIONS,
    )
    return f"pbkdf2_sha256${PBKDF2_ITERATIONS}${salt}${dk.hex()}"


def verify_password(password: str, password_hash: str) -> bool:
    """Verify a plaintext password against a stored PBKDF2-SHA256 hash."""
    try:
        scheme, iter_str, salt_hex, hash_hex = password_hash.split("$", 3)
        if scheme != "pbkdf2_sha256":
            return False
        iterations = int(iter_str)
        dk = hashlib.pbkdf2_hmac(
            "sha256",
            password.encode("utf-8"),
            bytes.fromhex(salt_hex),
            iterations,
        )
        return hmac.compare_digest(dk.hex(), hash_hex)
    except Exception:
        return False


def _b64url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64url_decode(data: str) -> bytes:
    padding = "=" * (-len(data) % 4)
    return base64.urlsafe_b64decode(data + padding)


def create_access_token(
    user_id: uuid.UUID,
    email: str,
    legal_full_name: str,
    role: UserRole,
    region_id: Optional[str] = None,
    admin_level: Optional[int] = None,
    expires_minutes: Optional[int] = None,
) -> str:
    """Create a signed HS256 JWT token."""
    settings = get_settings()
    now = int(time.time())
    ttl = (expires_minutes if expires_minutes is not None else settings.jwt_expire_minutes) * 60

    header = {"alg": "HS256", "typ": "JWT"}
    payload = {
        "sub": str(user_id),
        "email": email,
        "name": legal_full_name,
        "role": role.value if isinstance(role, UserRole) else role,
        "region_id": region_id,
        "admin_level": admin_level,
        "iat": now,
        "exp": now + ttl,
    }

    header_b64 = _b64url_encode(json.dumps(header, separators=(",", ":")).encode("utf-8"))
    payload_b64 = _b64url_encode(json.dumps(payload, separators=(",", ":")).encode("utf-8"))
    signing_input = f"{header_b64}.{payload_b64}".encode("ascii")

    signature = hmac.new(
        settings.jwt_secret.encode("utf-8"),
        signing_input,
        hashlib.sha256,
    ).digest()
    sig_b64 = _b64url_encode(signature)
    return f"{header_b64}.{payload_b64}.{sig_b64}"


def decode_access_token(token: str) -> TokenPayload:
    """Decode and verify an HS256 JWT token."""
    settings = get_settings()
    try:
        parts = token.split(".")
        if len(parts) != 3:
            raise ValueError("Invalid token structure")
        header_b64, payload_b64, sig_b64 = parts
        signing_input = f"{header_b64}.{payload_b64}".encode("ascii")
        expected_sig = hmac.new(
            settings.jwt_secret.encode("utf-8"),
            signing_input,
            hashlib.sha256,
        ).digest()
        actual_sig = _b64url_decode(sig_b64)
        if not hmac.compare_digest(expected_sig, actual_sig):
            raise ValueError("Invalid signature")

        data = json.loads(_b64url_decode(payload_b64).decode("utf-8"))
        if int(data.get("exp", 0)) < int(time.time()):
            raise ValueError("Token expired")

        return TokenPayload(
            user_id=uuid.UUID(data["sub"]),
            email=data["email"],
            legal_full_name=data["name"],
            role=UserRole(data["role"]),
            region_id=data.get("region_id"),
            admin_level=data.get("admin_level"),
            exp=int(data["exp"]),
        )
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=f"Invalid or expired authentication token: {exc}",
            headers={"WWW-Authenticate": "Bearer"},
        )


def get_current_user(
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(bearer_scheme),
) -> TokenPayload:
    """FastAPI dependency returning the authenticated user from Bearer token."""
    if credentials is None or not credentials.credentials:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return decode_access_token(credentials.credentials)


def require_participant(user: TokenPayload = Depends(get_current_user)) -> TokenPayload:
    """Ensure the caller is an authenticated Market Participant with a region."""
    if user.role != UserRole.MARKET_PARTICIPANT or not user.region_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Market Participant access required",
        )
    return user


def require_admin(min_level: int = 1):
    """Dependency factory ensuring the caller is an Administrator with >= min_level."""

    def _dependency(user: TokenPayload = Depends(get_current_user)) -> TokenPayload:
        if user.role != UserRole.ADMINISTRATOR:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Administrator access required",
            )
        if user.admin_level is None or user.admin_level < min_level:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Administrator level {min_level} or higher required (current level: {user.admin_level})",
            )
        return user

    return _dependency
