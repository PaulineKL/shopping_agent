"""Sessions, login rate limiting and request guards."""
from __future__ import annotations

import hashlib
import secrets
import threading
import time
from collections import defaultdict, deque

from fastapi import HTTPException, Request, Response

from .config import Settings
from .db import connect


def now() -> int:
    return int(time.time())


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


# ---------------------------------------------------------------- sessions

def create_session(settings: Settings, response: Response, user_agent: str | None) -> None:
    token = secrets.token_urlsafe(32)
    ts = now()
    with connect(settings.db_path) as db:
        db.execute(
            "INSERT INTO sessions (token_hash, created_at, expires_at, last_seen_at, user_agent)"
            " VALUES (?, ?, ?, ?, ?)",
            (hash_token(token), ts, ts + settings.session_days * 86400, ts, (user_agent or "")[:200]),
        )
    response.set_cookie(
        settings.session_cookie_name,
        token,
        max_age=settings.session_days * 86400,
        httponly=True,
        secure=settings.secure_cookies,
        samesite="lax",
        path="/",
    )


def session_valid(settings: Settings, request: Request) -> bool:
    token = request.cookies.get(settings.session_cookie_name)
    if not token:
        return False
    th = hash_token(token)
    ts = now()
    with connect(settings.db_path) as db:
        row = db.execute("SELECT expires_at, last_seen_at FROM sessions WHERE token_hash = ?", (th,)).fetchone()
        if not row or row["expires_at"] < ts:
            return False
        if ts - row["last_seen_at"] > 300:
            db.execute("UPDATE sessions SET last_seen_at = ? WHERE token_hash = ?", (ts, th))
    return True


def destroy_session(settings: Settings, request: Request, response: Response) -> None:
    token = request.cookies.get(settings.session_cookie_name)
    if token:
        with connect(settings.db_path) as db:
            db.execute("DELETE FROM sessions WHERE token_hash = ?", (hash_token(token),))
    response.delete_cookie(
        settings.session_cookie_name, path="/", secure=settings.secure_cookies, httponly=True, samesite="lax"
    )


class LoginRequired(Exception):
    """Raised by require_login; turned into a redirect or 401 by the app."""


def require_login(request: Request) -> None:
    settings: Settings = request.app.state.settings
    if not session_valid(settings, request):
        raise LoginRequired()


# ------------------------------------------------------------ rate limiting

class RateLimiter:
    """Sliding window limiter, in memory. Fine for a single process app."""

    def __init__(self) -> None:
        self._hits: dict[str, deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def hit(self, key: str, limit: int, window_s: int) -> bool:
        """Record an attempt. Returns False if the key is over the limit."""
        t = time.monotonic()
        with self._lock:
            q = self._hits[key]
            while q and t - q[0] > window_s:
                q.popleft()
            if len(q) >= limit:
                return False
            q.append(t)
            return True

    def reset(self) -> None:
        with self._lock:
            self._hits.clear()


def client_ip(request: Request) -> str:
    # Fly sets Fly-Client-IP; uvicorn --proxy-headers fills request.client from X-Forwarded-For.
    return request.headers.get("fly-client-ip") or (request.client.host if request.client else "unknown")


def check_login_rate(request: Request, bucket: str, multiplier: int = 1) -> None:
    settings: Settings = request.app.state.settings
    limiter: RateLimiter = request.app.state.rate_limiter
    limit = settings.login_rate_limit * multiplier
    if not limiter.hit(f"{bucket}:{client_ip(request)}", limit, settings.login_rate_window_s):
        raise HTTPException(status_code=429, detail="Too many attempts. Try again later.")
