# Build: Personal Shopping Agent (hosted PWA, mobile-first)

> Original product spec, kept here as the source of truth for the build. Status per step is in the README.

## Goal
An app I use from my phone that finds products I can actually buy in my
market, verifies material, size and colour availability live on the product
page, and compares prices across retailers. It must work for any product
category (coats, cashmere, shoes with grip, anything), with no hardcoded
categories.

## Stack
- Backend: Python, FastAPI. Frontend: server-rendered HTML + HTMX, built as an
  installable PWA (manifest, service worker, offline shell, home-screen icon).
- Mobile-first design: phone width first, desktop second.
- Hosted on a single small VPS or container platform (min 2 GB RAM), deployed
  via Docker. Provide a Dockerfile and a deploy guide for Fly.io and Hetzner.
  HTTPS required.
- Storage: SQLite on a persistent volume.
- Background jobs: simple task queue (arq or RQ with Redis, or an in-process
  worker if simpler) so searches run independently of the phone.
- Notifications: Web Push (VAPID). Permission requested only from an explicit
  "Enable notifications" button tap (required on iOS).
- Reasoning: Anthropic API, claude-sonnet-5-5 (configurable).
- Discovery: Gemini API with Google Search grounding (Flash model, configurable).
  Fallback: Brave Search API. Both behind one interface
  `DiscoveryProvider.search(query) -> list[CandidateURL]`.
- Verification: Playwright (headless Chromium) on the server.
- All config and API keys in environment variables.

## Security
- Single-user app. Login via passkey (WebAuthn) with magic-link email fallback.
- API keys server-side only, never sent to the client.
- HTTPS only. Rate-limit login. Session cookies HttpOnly, Secure, SameSite=Lax.
- Optional inbound API token for the iOS Shortcut endpoint.

## Architecture: three layers
1. Profile (persistent): filled in once via a questionnaire, editable any time.
2. Brief (per session, generated): Claude turns my request + profile into a
   structured brief. No hardcoded category logic anywhere.
3. Pipeline (fixed): discover, gate retailers, extract, verify, price-compare,
   rank, output.

## 1. Profile questionnaire (first-run onboarding)
Stored as JSON. One section per screen, with progress indicator. Fields:
- Location: ship-to country, currency, accept non-EU retailers only if duties
  included (Y/N), max shipping cost, free returns required (Y/N).
- Sizes: tops/outerwear (EU + letter), bottoms, shoes (EU, width, half sizes
  OK), free-text fit notes.
- Style: 3 style words, colours liked, colours never, brands loved, brands
  avoided, logos OK (Y/N).
- Budget: default comfort range, hard ceiling.
- Values (optional): secondhand OK (Vinted, Vestiaire Collective, Sellpy),
  certifications that matter, production countries to prefer/avoid.
- Output: number of results, ranking priority (price, fit to brief, overall).
Searches are blocked until the profile is complete.

## 2. Brief generation (per search)
Flow: I type a free-text request. Claude returns follow-up questions (max 5,
skipping anything the profile covers), rendered as a short form. My answers +
profile become the brief, stored with the session.

Brief JSON schema:
```
{
  "request": str,
  "category": str,
  "hard_constraints": [{"attribute": str, "op": str, "value": any, "verify": str}],
  "soft_preferences": [{"attribute": str, "prefer": str, "weight": float}],
  "profile_overrides": {},
  "traps": [str],
  "discovery_queries": [str]
}
```

Runtime prompt for brief generation (use verbatim, fill placeholders):
```
You are building a product search brief for: "{user_request}".
User profile: {profile_json}
Follow-up answers (may be empty): {answers_json}

1. Identify the 3 to 6 attributes that actually determine whether this product
   fits the user's purpose. Ignore marketing attributes.
2. For each, decide hard constraint or soft preference.
3. For each, state how it can be verified on a product page. If it cannot be
   verified on a product page, it must not be a hard constraint.
4. List known traps for this category (misleading labels, shell vs lining
   composition, sizing quirks, "water-resistant" vs "waterproof", low-percentage
   blends marketed by the premium fibre name).
5. If follow-up answers are empty: return max 5 questions to fill gaps the
   profile does not cover, as JSON {"questions": [...]}, and stop.
6. Otherwise return the brief in the schema provided, including 15 to 30
   diverse discovery queries in the user's market language(s) (e.g. English
   and Dutch for NL), mixing brand-agnostic, retailer-scoped and
   attribute-led queries. Do not bias toward brands popular outside the
   user's market; availability to the user is what matters.
Return JSON only.
```

## 3. Pipeline (runs as a background job)
a. Discover: run discovery_queries through DiscoveryProvider. Collect, dedupe
   and canonicalise product URLs. Target 40+ candidates. Drop non-product pages
   with a cheap URL/heuristic check.
b. Retailer gate: per retailer domain (cache 30 days), check ships to my
   country, currency, duties, returns policy. Drop retailers failing profile
   rules.
c. Extract (code, not LLM): Playwright opens each product page and extracts
   compact JSON: title, brand, image URL, price, currency, composition text
   (shell and lining separately where shown), description, available sizes,
   available colours, stock per size if exposed, article number. Prefer
   JSON-LD/schema.org Product data, then visible DOM. Never send raw HTML to
   Claude. Cap text fields.
d. Verify and score (Claude), batched. Runtime prompt:
```
   Brief: {brief_json}
   Profile: {profile_json}
   Products: {extracted_batch_json}

   For each product:
   - Check every hard constraint against the extracted data only. Never use
     outside knowledge to fill a missing field.
   - If a field needed for a hard constraint is missing, mark UNVERIFIED and
     name the missing field. Do not pass it.
   - My size must be explicitly available, in a colour I accept.
   - Score soft preferences 0 to 1 with a one-line reason each.
   - Watch for the listed traps.
   Return JSON: [{url, status: PASS|FAIL|UNVERIFIED, failed_on, scores,
   fit_summary (max 20 words)}].
```
e. Price compare: for each PASS product, search the same item (brand + product
   name or article number) on other retailers that passed the gate. Extract
   and verify the same way. Total price = item + shipping to my country. Keep
   the cheapest verified offer, list the others.
f. Rank by the profile's ranking priority. Return top N. Send push
   notification: "Results ready: X matches".

## Hard rules (enforce in code, not just prompts)
- Every result shows: product URL, extracted composition text, total price,
  sizes available, colours available, retailer, checked_at timestamp.
- No product is PASS unless size availability was read from the live page in
  this session.
- Blocked or failed pages (anti-bot, timeouts) are logged as UNVERIFIED with
  the reason, never silently skipped.
- Respect robots.txt, rate-limit max 1 request per second per domain,
  realistic user agent, no login, no checkout automation.

## Screens (mobile-first)
- Profile: the questionnaire, editable.
- New Search: request box, follow-up question form, then "Running, we'll
  notify you" with live progress (candidates found, retailers gated, pages
  verified) if I keep the app open.
- Results: one card per product: image, brand + name, composition, total
  price, my size available (yes/no), colours, retailer, "cheaper at X" badge,
  checked-at time. Tap to expand details and alternative offers. Button to
  save to watchlist. Rejected and Unverified lists in collapsible sections,
  each with reasons. Session cost shown at the bottom.
- Watchlist: saved items with last price and stock in my size, re-check
  button. Daily automatic re-check job; push notification on price drop or
  when my size comes back in stock.
- History: past searches, reopenable.
- Check a link: paste a product URL. Runs extraction + verification against a
  brief I pick from history or describe in one line, then price-compares.
  Entry points:
  - Android: register the PWA as a Web Share Target so it appears in the
    share sheet and opens this screen with the URL prefilled.
  - iPhone: paste field with a "Paste from clipboard" button. Also expose an
    authenticated endpoint POST /api/check-link {url, note} and give me
    step-by-step instructions to build an iOS Shortcut that sends the shared
    URL from Safari to this endpoint and opens the result.

## Cost controls
- Log per session: discovery queries, pages fetched, Claude input/output
  tokens, estimated cost.
- Config caps: max discovery queries, max pages verified, max Claude spend per
  session. Stop gracefully and report when a cap is hit.
- Cache extracted product pages for 6 hours and retailer gate results for 30
  days.

## Build order
1. Deploy skeleton: FastAPI + PWA shell + login, live on HTTPS. Confirm it
   installs on my phone home screen and a test push notification arrives.
2. Profile questionnaire.
3. Brief generation with follow-up questions.
4. Discovery providers (Gemini grounding, then Brave). Show me the candidate
   URLs for one test request before continuing.
5. Playwright extraction for 3 test retailers; show me extracted JSON first.
6. Background jobs, verification, price compare, ranking, Results cards.
7. Watchlist, daily re-check, notifications.
8. Check a link: Android share target, iPhone paste + Shortcut endpoint.
After each step, stop and show me what works before continuing.

## Style
- No em dashes in UI copy or outputs.
- Concise UI text, no filler.
