"""Login: passkeys (WebAuthn) with a magic link email fallback. Single user."""
from __future__ import annotations

import json
import secrets

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from webauthn import (
    generate_authentication_options,
    generate_registration_options,
    options_to_json,
    verify_authentication_response,
    verify_registration_response,
)
from webauthn.helpers import base64url_to_bytes, bytes_to_base64url
from webauthn.helpers.structs import (
    AuthenticatorSelectionCriteria,
    AuthenticatorTransport,
    PublicKeyCredentialDescriptor,
    ResidentKeyRequirement,
    UserVerificationRequirement,
)

from .config import Settings
from .db import connect
from .emailer import send_magic_link
from .security import (
    check_login_rate,
    create_session,
    destroy_session,
    hash_token,
    now,
    require_login,
    session_valid,
)

router = APIRouter()

CHALLENGE_TTL_S = 300
# Stable opaque user handle for the single owner.
USER_HANDLE = b"shopping-agent-owner"


def _settings(request: Request) -> Settings:
    return request.app.state.settings


def _templates(request: Request):
    return request.app.state.templates


# ------------------------------------------------------------------ pages

@router.get("/login", response_class=HTMLResponse)
def login_page(request: Request):
    settings = _settings(request)
    if session_valid(settings, request):
        return RedirectResponse("/", status_code=303)
    with connect(settings.db_path) as db:
        has_passkey = db.execute("SELECT 1 FROM passkeys LIMIT 1").fetchone() is not None
    return _templates(request).TemplateResponse(
        request, "login.html", {"has_passkey": has_passkey, "owner_set": bool(settings.owner_email)}
    )


@router.post("/logout")
def logout(request: Request):
    resp = RedirectResponse("/login", status_code=303)
    destroy_session(_settings(request), request, resp)
    return resp


# ------------------------------------------------------------- magic link

MAGIC_SENT = "If that address is registered, a sign-in link is on its way. Check your inbox."


@router.post("/auth/magic", response_class=HTMLResponse)
def request_magic_link(request: Request, email: str = Form(...)):
    check_login_rate(request, "magic")
    settings = _settings(request)
    email = email.strip().lower()
    if settings.owner_email and secrets.compare_digest(email, settings.owner_email):
        token = secrets.token_urlsafe(32)
        ts = now()
        with connect(settings.db_path) as db:
            db.execute("DELETE FROM magic_links WHERE expires_at < ?", (ts,))
            db.execute(
                "INSERT INTO magic_links (token_hash, created_at, expires_at) VALUES (?, ?, ?)",
                (hash_token(token), ts, ts + settings.magic_link_minutes * 60),
            )
        send_magic_link(settings, email, f"{settings.base_url}/auth/magic/{token}")
    # Same answer either way, so the address cannot be probed.
    return HTMLResponse(f'<p class="notice" role="status">{MAGIC_SENT}</p>')


def _magic_row(settings: Settings, token: str):
    with connect(settings.db_path) as db:
        return db.execute(
            "SELECT * FROM magic_links WHERE token_hash = ? AND used_at IS NULL AND expires_at >= ?",
            (hash_token(token), now()),
        ).fetchone()


@router.get("/auth/magic/{token}", response_class=HTMLResponse)
def magic_link_landing(request: Request, token: str):
    # Do not consume on GET: mail scanners prefetch links. The user taps a button instead.
    valid = _magic_row(_settings(request), token) is not None
    return _templates(request).TemplateResponse(request, "magic.html", {"token": token, "valid": valid})


@router.post("/auth/magic/{token}")
def magic_link_consume(request: Request, token: str):
    check_login_rate(request, "magic-consume", multiplier=4)
    settings = _settings(request)
    with connect(settings.db_path) as db:
        cur = db.execute(
            "UPDATE magic_links SET used_at = ? WHERE token_hash = ? AND used_at IS NULL AND expires_at >= ?",
            (now(), hash_token(token), now()),
        )
        ok = cur.rowcount == 1
    if not ok:
        return RedirectResponse("/login?expired=1", status_code=303)
    resp = RedirectResponse("/settings?welcome=1", status_code=303)
    create_session(settings, resp, request.headers.get("user-agent"))
    return resp


# --------------------------------------------------------------- passkeys

def _store_challenge(settings: Settings, challenge: bytes, purpose: str) -> str:
    cid = secrets.token_urlsafe(16)
    ts = now()
    with connect(settings.db_path) as db:
        db.execute("DELETE FROM webauthn_challenges WHERE expires_at < ?", (ts,))
        db.execute(
            "INSERT INTO webauthn_challenges (id, challenge, purpose, expires_at) VALUES (?, ?, ?, ?)",
            (cid, challenge, purpose, ts + CHALLENGE_TTL_S),
        )
    return cid


def _pop_challenge(settings: Settings, cid: str, purpose: str) -> bytes:
    with connect(settings.db_path) as db:
        row = db.execute(
            "SELECT challenge FROM webauthn_challenges WHERE id = ? AND purpose = ? AND expires_at >= ?",
            (cid, purpose, now()),
        ).fetchone()
        db.execute("DELETE FROM webauthn_challenges WHERE id = ?", (cid,))
    if not row:
        raise HTTPException(status_code=400, detail="Challenge expired. Try again.")
    return row["challenge"]


def _transports(raw: str | None) -> list[AuthenticatorTransport] | None:
    if not raw:
        return None
    out = []
    for t in json.loads(raw):
        try:
            out.append(AuthenticatorTransport(t))
        except ValueError:
            pass
    return out or None


@router.post("/auth/passkey/register/options", dependencies=[Depends(require_login)])
def passkey_register_options(request: Request):
    settings = _settings(request)
    with connect(settings.db_path) as db:
        existing = db.execute("SELECT credential_id, transports FROM passkeys").fetchall()
    options = generate_registration_options(
        rp_id=settings.rp_id,
        rp_name=settings.app_name,
        user_id=USER_HANDLE,
        user_name=settings.owner_email or "owner",
        user_display_name="Owner",
        authenticator_selection=AuthenticatorSelectionCriteria(
            resident_key=ResidentKeyRequirement.REQUIRED,
            user_verification=UserVerificationRequirement.PREFERRED,
        ),
        exclude_credentials=[
            PublicKeyCredentialDescriptor(id=base64url_to_bytes(r["credential_id"]), transports=_transports(r["transports"]))
            for r in existing
        ],
    )
    cid = _store_challenge(settings, options.challenge, "register")
    return JSONResponse({"challenge_id": cid, "options": json.loads(options_to_json(options))})


@router.post("/auth/passkey/register/verify", dependencies=[Depends(require_login)])
async def passkey_register_verify(request: Request):
    settings = _settings(request)
    body = await request.json()
    challenge = _pop_challenge(settings, str(body.get("challenge_id", "")), "register")
    try:
        verified = verify_registration_response(
            credential=body["credential"],
            expected_challenge=challenge,
            expected_rp_id=settings.rp_id,
            expected_origin=settings.origin,
        )
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=400, detail=f"Passkey not accepted: {exc}") from exc
    transports = body["credential"].get("response", {}).get("transports") or []
    name = (str(body.get("name") or "").strip() or "Passkey")[:60]
    with connect(settings.db_path) as db:
        db.execute(
            "INSERT OR REPLACE INTO passkeys (credential_id, public_key, sign_count, transports, name, created_at)"
            " VALUES (?, ?, ?, ?, ?, ?)",
            (
                bytes_to_base64url(verified.credential_id),
                verified.credential_public_key,
                verified.sign_count,
                json.dumps(transports),
                name,
                now(),
            ),
        )
    return {"ok": True}


@router.post("/auth/passkey/login/options")
def passkey_login_options(request: Request):
    check_login_rate(request, "passkey-options", multiplier=4)
    settings = _settings(request)
    # Empty allow list: the browser offers any discoverable passkey for this site.
    options = generate_authentication_options(
        rp_id=settings.rp_id, user_verification=UserVerificationRequirement.PREFERRED
    )
    cid = _store_challenge(settings, options.challenge, "login")
    return JSONResponse({"challenge_id": cid, "options": json.loads(options_to_json(options))})


@router.post("/auth/passkey/login/verify")
async def passkey_login_verify(request: Request):
    check_login_rate(request, "passkey-verify")
    settings = _settings(request)
    body = await request.json()
    challenge = _pop_challenge(settings, str(body.get("challenge_id", "")), "login")
    credential = body.get("credential") or {}
    cred_id = str(credential.get("id", ""))
    with connect(settings.db_path) as db:
        row = db.execute("SELECT * FROM passkeys WHERE credential_id = ?", (cred_id,)).fetchone()
    if not row:
        raise HTTPException(status_code=400, detail="Unknown passkey.")
    try:
        verified = verify_authentication_response(
            credential=credential,
            expected_challenge=challenge,
            expected_rp_id=settings.rp_id,
            expected_origin=settings.origin,
            credential_public_key=row["public_key"],
            credential_current_sign_count=row["sign_count"],
        )
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=400, detail="Passkey check failed.") from exc
    with connect(settings.db_path) as db:
        db.execute(
            "UPDATE passkeys SET sign_count = ?, last_used_at = ? WHERE credential_id = ?",
            (verified.new_sign_count, now(), cred_id),
        )
    resp = JSONResponse({"ok": True, "redirect": "/"})
    create_session(settings, resp, request.headers.get("user-agent"))
    return resp


@router.post("/auth/passkey/{credential_id}/delete", dependencies=[Depends(require_login)])
def passkey_delete(request: Request, credential_id: str):
    with connect(_settings(request).db_path) as db:
        db.execute("DELETE FROM passkeys WHERE credential_id = ?", (credential_id,))
    return RedirectResponse("/settings", status_code=303)
