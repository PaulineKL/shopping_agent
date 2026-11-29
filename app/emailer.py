"""Outbound email for the magic link fallback."""
from __future__ import annotations

import logging
import smtplib
from email.message import EmailMessage

from .config import Settings

log = logging.getLogger("shopping_agent.email")


def send_magic_link(settings: Settings, to: str, link: str) -> bool:
    """Send the login link. Returns True if delivered or logged."""
    if settings.magic_link_log:
        # Opt-in only (MAGIC_LINK_LOG=true). Useful for first login before SMTP is set up.
        log.warning("Magic login link for %s: %s", to, link)

    if not settings.smtp_configured:
        if not settings.magic_link_log:
            log.error("Magic link requested but SMTP is not configured and MAGIC_LINK_LOG is off")
        return settings.magic_link_log

    msg = EmailMessage()
    msg["Subject"] = f"Sign in to {settings.app_name}"
    msg["From"] = settings.smtp_from
    msg["To"] = to
    msg.set_content(
        f"Tap to sign in:\n\n{link}\n\n"
        f"The link works once and expires in {settings.magic_link_minutes} minutes.\n"
        "If you did not ask for this, ignore this email.\n"
    )
    try:
        if settings.smtp_port == 465:
            server: smtplib.SMTP = smtplib.SMTP_SSL(settings.smtp_host, settings.smtp_port, timeout=15)
        else:
            server = smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=15)
            if settings.smtp_starttls:
                server.starttls()
        with server:
            if settings.smtp_user:
                server.login(settings.smtp_user, settings.smtp_password)
            server.send_message(msg)
        return True
    except Exception:  # noqa: BLE001
        log.exception("Failed to send magic link email")
        return False
