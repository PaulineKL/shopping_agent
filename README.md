# Shopping Agent

A personal shopping agent you use from your phone. It finds products you can actually buy in your market,
verifies material, size and colour availability live on the product page, and compares prices across retailers.
Works for any product category. Nothing is hardcoded per category.

Hosted PWA: FastAPI + HTMX, SQLite, Playwright, Web Push. Full spec: [docs/SPEC.md](docs/SPEC.md).

## Status

Built step by step, with a check-in after each step.

| Step | What | Status |
|---|---|---|
| 1 | Deploy skeleton: FastAPI, PWA shell, passkey + magic link login, test push | **Done, awaiting phone check** |
| 2 | Profile questionnaire | Next |
| 3 | Brief generation with follow-up questions (Claude) | |
| 4 | Discovery providers (Gemini grounding, Brave fallback) | |
| 5 | Playwright extraction | |
| 6 | Background jobs, verification, price compare, ranking, results | |
| 7 | Watchlist, daily re-check, notifications | |
| 8 | Check a link: Android share target, iPhone paste + Shortcut | |

## What step 1 includes

- **Installable PWA**: web manifest with icons (including maskable), service worker, offline page,
  home-screen icon for iOS and Android. The Android share target is already registered (used in step 8).
- **Login**: passkeys (WebAuthn, discoverable credentials) with a magic-link email fallback.
  Single user: only `OWNER_EMAIL` can get a link. Links are single use, expire after 15 minutes, and
  need a tap to confirm, so email scanners that open links cannot use them up.
- **Sessions**: random token in an `HttpOnly`, `Secure`, `SameSite=Lax` cookie with the `__Host-` prefix;
  only a SHA-256 hash is stored server-side.
- **Hardening**: login rate limit per IP, same-origin check on every state-changing request,
  strict Content Security Policy (no inline scripts), HSTS, no API docs exposed.
- **Web Push**: VAPID keys from env, subscribe/unsubscribe, a test notification button.
  Permission is asked only after tapping **Enable notifications** (iOS requires this).
  Expired subscriptions are cleaned up automatically.
- **Mobile-first UI**: bottom tab bar on phones, side rail on desktop, dark mode, safe-area aware.
- **Deploy**: Dockerfile on the official Playwright image (Chromium and its system libraries preinstalled), `fly.toml`, Hetzner `docker-compose.yml` + Caddy. Built and smoke-tested: runs as a non-root user, Chromium launches inside the container.

## Project layout

```
app/
  main.py        app factory, security headers, PWA routes, pages
  asgi.py        uvicorn entry point (app.asgi:app)
  config.py      settings from environment variables
  db.py          SQLite schema and connection helper
  security.py    sessions, rate limiter, login guard
  auth.py        passkey + magic link routes
  push.py        Web Push routes and send_to_all()
  emailer.py     SMTP sender for magic links
  templates/     Jinja2 + HTMX pages
  static/        CSS, JS, service worker, icons, vendored htmx
scripts/         gen_vapid.py, make_icons.py, backup_db.py
deploy/hetzner/  docker-compose.yml, Caddyfile
docs/            SPEC.md, deploy-fly.md, deploy-hetzner.md
tests/           pytest suite
```

## Configuration

All configuration is in environment variables. See [.env.example](.env.example) for the full list.

| Variable | Required | Purpose |
|---|---|---|
| `BASE_URL` | yes | Public URL, e.g. `https://shop.example.com`. Passkeys are bound to this host. |
| `OWNER_EMAIL` | yes | The only address that can receive a sign-in link. |
| `DATA_DIR` | no | Where `app.db` lives. `/data` in Docker. |
| `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASSWORD`, `SMTP_FROM` | for email login | Any SMTP provider. |
| `MAGIC_LINK_LOG` | no | `true` writes the sign-in link to the server log. For first login only. |
| `VAPID_PUBLIC_KEY`, `VAPID_PRIVATE_KEY`, `VAPID_SUBJECT` | for push | Generate with `python scripts/gen_vapid.py`. |

API keys for Anthropic, Gemini and Brave come in later steps. They stay server-side and are never sent to the browser.

## Run locally

```bash
python3 -m venv .venv && . .venv/bin/activate && pip install -r requirements-dev.txt
```

```bash
python scripts/gen_vapid.py > .env.push
```

```bash
set -a; . ./.env.push; set +a; BASE_URL=http://localhost:8080 OWNER_EMAIL=you@example.com VAPID_SUBJECT=mailto:you@example.com MAGIC_LINK_LOG=true uvicorn app.asgi:app --port 8080 --reload
```

Open http://localhost:8080, request a sign-in link, copy it from the terminal. Passkeys and the service worker
work on `localhost` without HTTPS. On a phone they need the deployed HTTPS URL.

## Tests

```bash
pytest -q
```

Covers the magic link flow and cookie flags, single-use links, rate limiting, cross-site request blocking,
passkey option generation, manifest and service worker, security headers, and push send/cleanup.

## Deploy

- [Fly.io guide](docs/deploy-fly.md): HTTPS on `*.fly.dev` or your own domain, volume for SQLite.
- [Hetzner guide](docs/deploy-hetzner.md): one VPS, Docker Compose, Caddy for automatic HTTPS.

Both need at least 2 GB RAM for Chromium. The app runs as one process on purpose: background jobs
(from step 6) run in-process, and SQLite has a single writer.

## Step 1 check on your phone

1. Open the deployed URL and sign in with the emailed link.
2. Settings, **Add a passkey**. Sign out, then sign in with the passkey.
3. Install: iPhone, Safari, Share, Add to Home Screen. Android, Settings, Install app.
4. Open the installed app, Settings, **Enable notifications**, then **Send test notification**.
5. Turn on airplane mode and open the app: the offline page should show.

## Regenerating icons

```bash
python scripts/make_icons.py
```
