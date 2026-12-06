"""Authentication, sessions, CSRF and rate limiting."""
from __future__ import annotations

import hashlib
import ipaddress
import socket
import secrets
import threading
import time
from collections import defaultdict, deque

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError
from sqlalchemy import text

from .db import DB

SESSION_COOKIE = "rg_session"
CSRF_HEADER = "x-csrf-token"
_ph = PasswordHasher()  # argon2id with library defaults


def hash_password(pw: str) -> str:
    return _ph.hash(pw)


def verify_password(hash_: str, pw: str) -> bool:
    try:
        return _ph.verify(hash_, pw)
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False


def validate_new_password(pw: str) -> None:
    if not isinstance(pw, str) or len(pw) < 10:
        raise ValueError("Password must be at least 10 characters.")
    if len(pw) > 256:
        raise ValueError("Password is too long.")


def _token_id(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def create_session(db: DB, user_id: int, hours: int, ip: str | None, ua: str | None) -> tuple[str, str]:
    token = secrets.token_urlsafe(32)
    csrf = secrets.token_urlsafe(24)
    now = time.time()
    with db.tx() as c:
        c.execute(text("DELETE FROM sessions WHERE expires_at < :now"), {"now": now})
        c.execute(text("""INSERT INTO sessions(id,user_id,csrf,created_at,expires_at,last_seen,ip,user_agent)
                          VALUES(:id,:u,:c,:t,:e,:t,:ip,:ua)"""),
                  {"id": _token_id(token), "u": user_id, "c": csrf, "t": now, "e": now + hours * 3600,
                   "ip": ip, "ua": (ua or "")[:300]})
    return token, csrf


def get_session(db: DB, token: str | None) -> dict | None:
    if not token:
        return None
    s = db.one("SELECT * FROM sessions WHERE id=:id", id=_token_id(token))
    if not s or s["expires_at"] < time.time():
        return None
    if time.time() - s["last_seen"] > 60:
        db.exec("UPDATE sessions SET last_seen=:t WHERE id=:id", t=time.time(), id=s["id"])
    return s


def delete_session(db: DB, token: str | None) -> None:
    if token:
        db.exec("DELETE FROM sessions WHERE id=:id", id=_token_id(token))


def delete_all_sessions(db: DB) -> None:
    db.exec("DELETE FROM sessions")


class RateLimiter:
    """Sliding-window limiter keyed by client (e.g. IP + route)."""

    def __init__(self, limit: int, window_s: float):
        self.limit = limit
        self.window = window_s
        self.hits: dict[str, deque] = defaultdict(deque)
        self.lock = threading.Lock()

    def allow(self, key: str) -> bool:
        now = time.monotonic()
        with self.lock:
            q = self.hits[key]
            while q and now - q[0] > self.window:
                q.popleft()
            if len(q) >= self.limit:
                return False
            q.append(now)
            return True

    def reset(self, key: str) -> None:
        with self.lock:
            self.hits.pop(key, None)


def is_loopback(ip: str | None) -> bool:
    try:
        return ip is not None and ipaddress.ip_address(ip).is_loopback
    except ValueError:
        return False


_own_cache: tuple[float, frozenset[str]] = (0.0, frozenset())


def _own_addresses() -> frozenset[str]:
    """IP addresses assigned to this Mac's interfaces (cached briefly; changes when Wi-Fi changes)."""
    global _own_cache
    now = time.monotonic()
    if now - _own_cache[0] > 30:
        import psutil
        addrs = set()
        for entries in psutil.net_if_addrs().values():
            for a in entries:
                if a.family in (socket.AF_INET, socket.AF_INET6):
                    addrs.add(a.address.split("%")[0])
        _own_cache = (now, frozenset(addrs))
    return _own_cache[1]


def is_this_mac(ip: str | None) -> bool:
    """True for connections that originate on this Mac: loopback, or a source address that belongs to one
    of its own interfaces (e.g. opening https://<mac-ip>:8080 or rudra-gallery.local on the Mac itself).
    A remote host cannot complete a TCP handshake with a spoofed own-address source, since the replies
    never leave the machine."""
    if is_loopback(ip):
        return True
    try:
        return ip is not None and str(ipaddress.ip_address(ip.split("%")[0])) in _own_addresses()
    except ValueError:
        return False


def is_private_lan(ip: str | None) -> bool:
    try:
        a = ipaddress.ip_address(ip)
        return a.is_loopback or a.is_private or a.is_link_local
    except (ValueError, TypeError):
        return False
