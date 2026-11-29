"""Web Push (VAPID). Subscriptions are stored in SQLite; send_to_all is reused by later jobs."""
from __future__ import annotations

import json
import logging
from dataclasses import dataclass

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse
from pywebpush import WebPushException, webpush

from .config import Settings
from .db import connect
from .security import now, require_login

log = logging.getLogger("shopping_agent.push")
router = APIRouter(prefix="/push", dependencies=[Depends(require_login)])


@dataclass
class PushResult:
    sent: int = 0
    removed: int = 0
    failed: int = 0


def send_to_all(settings: Settings, title: str, body: str, url: str = "/") -> PushResult:
    result = PushResult()
    if not settings.push_configured:
        log.warning("Push not configured; skipping notification %r", title)
        return result
    payload = json.dumps({"title": title, "body": body, "url": url})
    with connect(settings.db_path) as db:
        subs = db.execute("SELECT endpoint, p256dh, auth FROM push_subscriptions").fetchall()
    for s in subs:
        info = {"endpoint": s["endpoint"], "keys": {"p256dh": s["p256dh"], "auth": s["auth"]}}
        try:
            webpush(
                subscription_info=info,
                data=payload,
                vapid_private_key=settings.vapid_private_key,
                vapid_claims={"sub": settings.vapid_subject},
                ttl=24 * 3600,
                timeout=10,
            )
            result.sent += 1
        except WebPushException as exc:
            status = getattr(exc.response, "status_code", None)
            if status in (404, 410):
                with connect(settings.db_path) as db:
                    db.execute("DELETE FROM push_subscriptions WHERE endpoint = ?", (s["endpoint"],))
                result.removed += 1
            else:
                log.warning("Push failed (%s): %s", status, exc)
                result.failed += 1
        except Exception:  # noqa: BLE001
            log.exception("Push failed")
            result.failed += 1
    return result


@router.get("/public-key")
def public_key(request: Request):
    settings: Settings = request.app.state.settings
    if not settings.push_configured:
        raise HTTPException(status_code=503, detail="Push is not configured on the server.")
    return {"key": settings.vapid_public_key}


@router.post("/subscribe")
async def subscribe(request: Request):
    settings: Settings = request.app.state.settings
    body = await request.json()
    endpoint = str(body.get("endpoint", ""))
    keys = body.get("keys") or {}
    if not endpoint.startswith("https://") or not keys.get("p256dh") or not keys.get("auth"):
        raise HTTPException(status_code=400, detail="Invalid subscription.")
    with connect(settings.db_path) as db:
        db.execute(
            "INSERT OR REPLACE INTO push_subscriptions (endpoint, p256dh, auth, user_agent, created_at)"
            " VALUES (?, ?, ?, ?, ?)",
            (endpoint, keys["p256dh"], keys["auth"], (request.headers.get("user-agent") or "")[:200], now()),
        )
    return {"ok": True}


@router.post("/unsubscribe")
async def unsubscribe(request: Request):
    settings: Settings = request.app.state.settings
    body = await request.json()
    with connect(settings.db_path) as db:
        db.execute("DELETE FROM push_subscriptions WHERE endpoint = ?", (str(body.get("endpoint", "")),))
    return {"ok": True}


@router.post("/test", response_class=HTMLResponse)
def send_test(request: Request):
    settings: Settings = request.app.state.settings
    if not settings.push_configured:
        return HTMLResponse('<p class="notice error" role="status">Push is not configured on the server.</p>')
    r = send_to_all(settings, "Test notification", "Push works on this device.", "/settings")
    if r.sent == 0 and r.failed == 0:
        msg, cls = "No devices subscribed. Tap Enable notifications first.", "error"
    elif r.failed:
        msg, cls = f"Sent to {r.sent} device(s), {r.failed} failed. Check server logs.", "error"
    else:
        msg, cls = f"Sent to {r.sent} device(s).", ""
    if r.removed:
        msg += f" Removed {r.removed} expired subscription(s)."
    return HTMLResponse(f'<p class="notice {cls}" role="status">{msg}</p>')
