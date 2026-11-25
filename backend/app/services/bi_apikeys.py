"""API keys of the read-only public API: creation (secret shown once, only sha256 stored), authentication, rate limit."""
from __future__ import annotations

import hashlib
import hmac
import logging
import secrets
import threading
import time
import uuid
from collections import defaultdict, deque
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import models as m
from ..models_bi import API_SCOPES, ApiKey

log = logging.getLogger(__name__)
KEY_PREFIX = "cfk"
RATE_LIMIT = 60          # requests per key per window
RATE_WINDOW = 60.0       # seconds
FAIL_LIMIT = 30          # failed authentications per client address per window
AUDIT_THROTTLE = 60.0    # at most one audit row per (key, reason) per this many seconds
TOUCH_EVERY = 60.0       # last_used_at is refreshed at most this often

SCOPE_LABEL = {"read:orders": "Đơn hàng", "read:products": "Sản phẩm & SKU", "read:stock": "Tồn kho", "read:kpis": "KPI (không gồm số liệu tài chính)"}


def hash_secret(secret: str) -> str:
    return hashlib.sha256(secret.encode()).hexdigest()


def new_secret() -> tuple[str, str]:
    """(prefix, full secret) as ``cfk_<prefix>_<random>``."""
    prefix = secrets.token_hex(4)
    return prefix, f"{KEY_PREFIX}_{prefix}_{secrets.token_urlsafe(32)}"


def _iso(dt: datetime | None) -> str | None:
    return dt.astimezone(timezone.utc).isoformat() if dt else None


def key_dict(k: ApiKey, creator_names: dict | None = None) -> dict:
    now = datetime.now(timezone.utc)
    status = "revoked" if k.revoked_at else "expired" if (k.expires_at and k.expires_at <= now) else "active"
    return {"id": str(k.id), "name": k.name, "prefix": k.prefix, "display": f"{KEY_PREFIX}_{k.prefix}_…", "scopes": list(k.scopes or []),
            "status": status, "created_by": str(k.created_by) if k.created_by else None,
            "created_by_name": (creator_names or {}).get(k.created_by), "created_at": _iso(k.created_at),
            "last_used_at": _iso(k.last_used_at),
            "revoked_at": _iso(k.revoked_at),
            "expires_at": _iso(k.expires_at)}


def create_key(db: Session, ws: uuid.UUID, user_id: uuid.UUID, name: str, scopes: list[str], expires_in_days: int | None) -> tuple[ApiKey, str]:
    prefix, secret = new_secret()
    exp = datetime.now(timezone.utc) + timedelta(days=expires_in_days) if expires_in_days else None
    key = ApiKey(workspace_id=ws, name=name.strip(), prefix=prefix, key_hash=hash_secret(secret), scopes=sorted(set(scopes)),
                 created_by=user_id, expires_at=exp)
    db.add(key)
    db.flush()
    return key, secret


# ------------------------------------------------------------------ in-memory rate limiting (per process)

class Limiter:
    """Sliding-window counter. In-memory on purpose (no extra infrastructure): with several workers each has its own window."""

    def __init__(self) -> None:
        self._hits: dict[str, deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def hit(self, key: str, limit: int, window: float, now: float | None = None) -> tuple[bool, int, float]:
        """Register one request. -> (allowed, remaining, retry_after_seconds)."""
        now = time.monotonic() if now is None else now
        with self._lock:
            q = self._hits[key]
            while q and q[0] <= now - window:
                q.popleft()
            if len(q) >= limit:
                return False, 0, max(1.0, q[0] + window - now)
            q.append(now)
            return True, limit - len(q), 0.0

    def count(self, key: str, window: float, now: float | None = None) -> int:
        now = time.monotonic() if now is None else now
        with self._lock:
            q = self._hits.get(key)
            return sum(1 for t in q if t > now - window) if q else 0

    def reset(self) -> None:
        with self._lock:
            self._hits.clear()


limiter = Limiter()
_audit_seen: dict[tuple[str, str], float] = {}


def reset_state() -> None:
    limiter.reset()
    _audit_seen.clear()


# ------------------------------------------------------------------ authentication

class AuthFailure(Exception):
    def __init__(self, reason: str, message: str, key: ApiKey | None = None, status: int = 401):
        super().__init__(message)
        self.reason, self.message, self.key, self.status = reason, message, key, status


def authenticate(db: Session, raw: str | None) -> ApiKey:
    """Return the usable key or raise AuthFailure(reason, message, key?)."""
    if not raw:
        raise AuthFailure("missing", "Thiếu header X-API-Key.")
    parts = raw.strip().split("_", 2)
    if len(parts) != 3 or parts[0] != KEY_PREFIX or not parts[1] or not parts[2]:
        raise AuthFailure("malformed", "API key không đúng định dạng.")
    key = db.scalar(select(ApiKey).where(ApiKey.prefix == parts[1]))
    if key is None or not hmac.compare_digest(key.key_hash, hash_secret(raw.strip())):
        raise AuthFailure("invalid", "API key không hợp lệ.", key=None)
    if key.revoked_at is not None:
        raise AuthFailure("revoked", "API key đã bị thu hồi.", key)
    if key.expires_at is not None and key.expires_at <= datetime.now(timezone.utc):
        raise AuthFailure("expired", "API key đã hết hạn.", key)
    creator = db.get(m.Member, (key.workspace_id, key.created_by)) if key.created_by else None
    if creator is None or creator.role not in m.FINANCE_ROLES:
        raise AuthFailure("owner_removed", "Người tạo key không còn là Owner/Admin của workspace; hãy tạo key mới.", key)
    return key


def touch(db: Session, key: ApiKey) -> None:
    now = datetime.now(timezone.utc)
    if key.last_used_at is None or (now - key.last_used_at).total_seconds() >= TOUCH_EVERY:
        key.last_used_at = now
        db.commit()


def audit_failure(db: Session, key: ApiKey | None, reason: str, path: str, client: str, extra: dict | None = None) -> None:
    """Failures of a RECOGNISED key are written to the audit log (throttled per key+reason); unknown keys only to the app log."""
    if key is None:
        log.warning("public api: rejected request (%s) from %s on %s", reason, client, path)
        return
    now = time.monotonic()
    k = (str(key.id), reason)
    if now - _audit_seen.get(k, -1e9) < AUDIT_THROTTLE:
        return
    _audit_seen[k] = now
    db.add(m.AuditLog(workspace_id=key.workspace_id, user_id=None, action=f"bi.api_key.{reason}", entity="api_key", entity_id=str(key.id),
                      data={"reason": reason, "path": path, "client": client, "key_name": key.name, "prefix": key.prefix, **(extra or {})}))
    db.commit()


__all__ = ["API_SCOPES", "AuthFailure", "authenticate", "create_key", "key_dict", "limiter", "touch", "audit_failure"]
