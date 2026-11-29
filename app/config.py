"""All configuration comes from environment variables."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from urllib.parse import urlparse


def _bool(name: str, default: bool = False) -> bool:
    raw = os.environ.get(name)
    if raw is None or raw == "":
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _int(name: str, default: int) -> int:
    raw = os.environ.get(name)
    return int(raw) if raw else default


@dataclass(frozen=True)
class Settings:
    base_url: str
    owner_email: str
    data_dir: Path
    app_name: str = "Shopping Agent"

    # Sessions and login
    session_days: int = 30
    magic_link_minutes: int = 15
    magic_link_log: bool = False
    login_rate_limit: int = 5            # attempts per window per IP
    login_rate_window_s: int = 15 * 60

    # Email (magic link)
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_user: str = ""
    smtp_password: str = ""
    smtp_from: str = ""
    smtp_starttls: bool = True

    # Web Push
    vapid_public_key: str = ""
    vapid_private_key: str = ""
    vapid_subject: str = ""

    # Optional token for the iOS Shortcut endpoint (step 8)
    inbound_api_token: str = ""

    extra: dict = field(default_factory=dict)

    @property
    def origin(self) -> str:
        p = urlparse(self.base_url)
        return f"{p.scheme}://{p.netloc}"

    @property
    def rp_id(self) -> str:
        return urlparse(self.base_url).hostname or "localhost"

    @property
    def secure_cookies(self) -> bool:
        return urlparse(self.base_url).scheme == "https"

    @property
    def session_cookie_name(self) -> str:
        # __Host- prefix pins the cookie to this host, path=/ and Secure.
        return "__Host-sa_session" if self.secure_cookies else "sa_session"

    @property
    def db_path(self) -> Path:
        return self.data_dir / "app.db"

    @property
    def smtp_configured(self) -> bool:
        return bool(self.smtp_host and self.smtp_from)

    @property
    def push_configured(self) -> bool:
        return bool(self.vapid_public_key and self.vapid_private_key and self.vapid_subject)


def load_settings() -> Settings:
    base_url = os.environ.get("BASE_URL", "http://localhost:8080").rstrip("/")
    owner = os.environ.get("OWNER_EMAIL", "").strip().lower()
    data_dir = Path(os.environ.get("DATA_DIR", "./data")).resolve()
    data_dir.mkdir(parents=True, exist_ok=True)
    return Settings(
        base_url=base_url,
        owner_email=owner,
        data_dir=data_dir,
        app_name=os.environ.get("APP_NAME", "Shopping Agent"),
        session_days=_int("SESSION_DAYS", 30),
        magic_link_minutes=_int("MAGIC_LINK_MINUTES", 15),
        magic_link_log=_bool("MAGIC_LINK_LOG"),
        login_rate_limit=_int("LOGIN_RATE_LIMIT", 5),
        login_rate_window_s=_int("LOGIN_RATE_WINDOW_S", 15 * 60),
        smtp_host=os.environ.get("SMTP_HOST", ""),
        smtp_port=_int("SMTP_PORT", 587),
        smtp_user=os.environ.get("SMTP_USER", ""),
        smtp_password=os.environ.get("SMTP_PASSWORD", ""),
        smtp_from=os.environ.get("SMTP_FROM", ""),
        smtp_starttls=_bool("SMTP_STARTTLS", True),
        vapid_public_key=os.environ.get("VAPID_PUBLIC_KEY", ""),
        vapid_private_key=os.environ.get("VAPID_PRIVATE_KEY", ""),
        vapid_subject=os.environ.get("VAPID_SUBJECT", ""),
        inbound_api_token=os.environ.get("INBOUND_API_TOKEN", ""),
    )


@lru_cache
def get_settings() -> Settings:
    return load_settings()
