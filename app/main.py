"""FastAPI app factory."""
from __future__ import annotations

import logging
from pathlib import Path

from fastapi import Depends, FastAPI, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from . import auth, push
from .config import Settings, get_settings
from .db import connect, init_db
from .security import LoginRequired, RateLimiter, require_login

APP_DIR = Path(__file__).parent
VERSION = "0.1.0"

UNSAFE = {"POST", "PUT", "PATCH", "DELETE"}


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    init_db(settings.db_path)

    app = FastAPI(title=settings.app_name, docs_url=None, redoc_url=None, openapi_url=None)
    app.state.settings = settings
    app.state.rate_limiter = RateLimiter()
    templates = Jinja2Templates(directory=APP_DIR / "templates")
    templates.env.globals.update(app_name=settings.app_name, version=VERSION)
    app.state.templates = templates

    @app.middleware("http")
    async def guards(request: Request, call_next):
        # CSRF defence on top of SameSite=Lax: state-changing requests must come from our own origin.
        # /api/ is excluded because it authenticates with a bearer token, not the cookie.
        if request.method in UNSAFE and not request.url.path.startswith("/api/"):
            origin = request.headers.get("origin")
            site = request.headers.get("sec-fetch-site")
            if (origin and origin != settings.origin) or site == "cross-site":
                return JSONResponse({"detail": "Cross-site request blocked."}, status_code=403)
        response: Response = await call_next(request)
        h = response.headers
        h.setdefault(
            "Content-Security-Policy",
            "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data: https:; "
            "connect-src 'self'; manifest-src 'self'; worker-src 'self'; frame-ancestors 'none'; "
            "base-uri 'self'; form-action 'self'",
        )
        h.setdefault("X-Content-Type-Options", "nosniff")
        h.setdefault("Referrer-Policy", "same-origin")
        h.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
        if settings.secure_cookies:
            h.setdefault("Strict-Transport-Security", "max-age=31536000; includeSubDomains")
        return response

    @app.exception_handler(LoginRequired)
    async def login_required(request: Request, _exc: LoginRequired):
        wants_html = "text/html" in request.headers.get("accept", "") and request.method == "GET"
        if request.headers.get("hx-request"):
            return Response(status_code=401, headers={"HX-Redirect": "/login"})
        if wants_html:
            return RedirectResponse("/login", status_code=303)
        return JSONResponse({"detail": "Login required."}, status_code=401)

    app.mount("/static", StaticFiles(directory=APP_DIR / "static"), name="static")
    app.include_router(auth.router)
    app.include_router(push.router)

    # ------------------------------------------------------------- PWA files

    @app.get("/manifest.webmanifest")
    def manifest():
        data = {
            "id": "/",
            "name": settings.app_name,
            "short_name": "Shopping",
            "description": "Finds products you can buy, verifies size and material, compares prices.",
            "start_url": "/?source=pwa",
            "scope": "/",
            "display": "standalone",
            "orientation": "portrait",
            "background_color": "#f6f4ef",
            "theme_color": "#1f3a34",
            "icons": [
                {"src": "/static/icons/icon-192.png", "sizes": "192x192", "type": "image/png"},
                {"src": "/static/icons/icon-512.png", "sizes": "512x512", "type": "image/png"},
                {"src": "/static/icons/maskable-512.png", "sizes": "512x512", "type": "image/png", "purpose": "maskable"},
            ],
            # Android share sheet entry point (used by Check a link, step 8).
            "share_target": {
                "action": "/check",
                "method": "GET",
                "params": {"title": "title", "text": "text", "url": "url"},
            },
        }
        return JSONResponse(data, media_type="application/manifest+json")

    @app.get("/sw.js")
    def service_worker():
        # Served from the root so its scope covers the whole app.
        return FileResponse(
            APP_DIR / "static" / "sw.js",
            media_type="text/javascript",
            headers={"Cache-Control": "no-cache", "Service-Worker-Allowed": "/"},
        )

    @app.get("/favicon.ico")
    def favicon():
        return FileResponse(APP_DIR / "static" / "icons" / "favicon-32.png", media_type="image/png")

    @app.get("/healthz")
    def healthz():
        with connect(settings.db_path) as db:
            db.execute("SELECT 1").fetchone()
        return {"ok": True, "version": VERSION}

    # ----------------------------------------------------------------- pages

    @app.get("/offline", response_class=HTMLResponse)
    def offline(request: Request):
        return templates.TemplateResponse(request, "offline.html", {})

    @app.get("/", response_class=HTMLResponse, dependencies=[Depends(require_login)])
    def home(request: Request):
        return templates.TemplateResponse(request, "home.html", {"active": "search"})

    @app.get("/settings", response_class=HTMLResponse, dependencies=[Depends(require_login)])
    def settings_page(request: Request):
        with connect(settings.db_path) as db:
            passkeys = db.execute("SELECT * FROM passkeys ORDER BY created_at").fetchall()
            n_subs = db.execute("SELECT COUNT(*) FROM push_subscriptions").fetchone()[0]
        return templates.TemplateResponse(
            request,
            "settings.html",
            {
                "active": "settings",
                "passkeys": passkeys,
                "n_subs": n_subs,
                "push_configured": settings.push_configured,
                "welcome": request.query_params.get("welcome") == "1",
            },
        )

    for path, name in (("/watchlist", "watchlist"), ("/history", "history"), ("/profile", "profile"), ("/check", "check")):
        app.add_api_route(
            path,
            _placeholder(templates, name),
            methods=["GET"],
            response_class=HTMLResponse,
            dependencies=[Depends(require_login)],
        )

    return app


def _placeholder(templates: Jinja2Templates, name: str):
    def page(request: Request):
        return templates.TemplateResponse(request, "placeholder.html", {"active": name})

    page.__name__ = f"placeholder_{name}"
    return page



