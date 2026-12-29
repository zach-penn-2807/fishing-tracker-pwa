# Carp Radar — Offline-First UK Carp Fishing PWA (`fishing-tracker-pwa`)

[![CI](https://github.com/zach-penn-2807/fishing-tracker-pwa/actions/workflows/ci.yml/badge.svg)](https://github.com/zach-penn-2807/fishing-tracker-pwa/actions/workflows/ci.yml)

**Live Portfolio Demo:** [Try Carp Radar Demo](https://carp-radar-demo-989844319790.europe-west2.run.app) *(no login required — every visitor gets an isolated, pre-seeded SQLite sandbox with 3 live Gemini AI queries/session, 5 instant presets, live weather/spawning radar, and up to 5 test photo uploads)*

A mobile-first, offline-capable Progressive Web App (PWA) built for real bankside UK carp fishing — logging multi-day sessions, time-bounded swim stints, 3-rod catch placements, EXIF/GPS-stripped private catch photos, automated weather & spawning telemetry, offline catches, and natural-language logbook queries.

---

## Why & How It Was Built

Originally prototyped in Streamlit (`V2.x`) to digitize years of unstructured bankside phone notes via a 4-stage offline ETL pipeline (`scripts/etl/`), **Carp Radar (V3.0)** was migrated incrementally via a Strangler Fig rollout into a custom **React 19 + TypeScript + Tailwind CSS v4** mobile HUD served directly by a **Python 3.13 FastAPI** backend in a single Cloud Run container — retiring Streamlit, Plotly, and Nginx and shrinking the production Docker image by **62%** (`1.93 GB → 738 MB` disk, `441 MB → 184 MB` compressed) with `6s` container health readiness.

---

## Key Engineering Highlights

- **Emerald Sonar Mobile PWA (`frontend/`):** Custom 3:00 AM night-vision HUD with self-hosted typography (`Pixelify Sans`, `VT323`, `Inter`), 53 hand-crafted 8-bit inline SVGs, 11 zero-dependency touch-friendly SVG charts, and 5 tabs: **Log**, **Sessions**, **Explore** (Gemini AI Ask, Stats, 5-Dimension Compare A vs. B, Compound Filter, PB Photo Gallery), **Conditions** (`-7..+7` day Spawning Radar + true offline lunar math), and **More** (Lakes, Weather Backfill, Sandbox/Dev Tools, v2.0/v2.1 JSON Transfer Wizard, Owner Access).
- **Unified Offline-First Engine:** `vite-plugin-pwa` (`injectManifest`) serves root `/sw.js` (`Service-Worker-Allowed: /`, `no-cache`) precaching the SPA shell and fonts while keeping `/api/*` strictly network-only. Bankside actions queue in `localStorage` and replay chronologically on reconnect with a 4-field catch duplicate guard and client-side `suncalc` lunar calculations.
- **Domain-Accurate Analytics & Canonical Storage:** All fish weights are stored canonically as integer `weight_grams` with live UK `lb/oz` ↔ `kg` switching. Effort KPIs (hours fished, hours/fish, blank rate) strictly use closed intervals (Option B) so active sessions and catch-level filters never distort effort math.
- **Automated Telemetry & Privacy by Design:** Open-Meteo historical/forecast weather and 6-hour barometric pressure trends use ~1.1 km privacy-rounded lake coordinates (no exact swim GPS pins). Catch photos (JPEG/PNG/HEIC/WebP, 10 MB streaming cap) are auto-oriented, stripped of EXIF/GPS metadata, resized to 1280 px WebP, and served privately through an authenticated ETag/304 proxy backed by Cloudflare R2 (Live) or isolated local storage (Test/Demo).
- **Read-Only Gemini NLQ Engine:** Gemini acts strictly as a Pydantic-validated JSON filter translator (OpenAPI 3.0 enum schema, privacy-safe vocabulary only — never raw SQL, notes, or photos), feeding a deterministic Python execution engine plus 5 zero-quota offline presets.
- **Hardened Two-Service Cloud Run Topology:** The same lean container image powers both the public Portfolio Demo (`carp-radar-demo`: zero live DB/media/auth secrets, per-visitor ephemeral SQLite sandboxes, IP- and container-rate-limited Gemini NLQ) and an unlisted private Owner-Locked Live service (`APP_REQUIRE_OWNER_AUTH=true`, fail-closed `401` gating, PBKDF2-HMAC-SHA256 + exponential lockout backoff + global throttle + `ntfy.sh` alerts, 90-day `HttpOnly`/`Secure` cookies, CSRF `Origin`/`Sec-Fetch-Site` guard, strict `CSP`/`HSTS`/`X-Frame-Options: DENY`, and production `/docs` suppression).
- **Contract & Test Discipline:** Backed by **420 headless automated tests** (**328 Python `pytest` + 92 Vitest across 23 files**, zero live network calls), AST guards enforcing zero legacy UI imports, a deterministic checked-in OpenAPI 3.1 contract (`docs/openapi.json`), and parallel Python + Node 22 GitHub Actions CI.

---

## Architecture Overview

```text
Browser / iPhone PWA (React 19 + TS + Tailwind v4 + /sw.js + Offline Queue)
         │  Same-origin HTTPS + HttpOnly Cookies + CSRF Origin Guard
         ▼
Single-Container FastAPI + uvicorn (:8080, Google Cloud Run europe-west2)
 ├── Static SPA (frontend/dist) & root /sw.js
 └── 36 REST Endpoints (/api/*) → Pure Domain Services (src/services/)
      ├── Database Layer (src/database/)  → Turso Cloud libSQL (Live) | Isolated SQLite (Test/Demo)
      ├── Private Media (src/utils/media) → Cloudflare R2 WebP (Live) | Ephemeral Local Disk (Test/Demo)
      ├── Telemetry (weather & moon)      → Open-Meteo + postcodes.io (~1.1 km) + Offline astral
      └── Read-Only NLQ (nlq & engine)    → Gemini JSON Translator → Deterministic Python Analytics
```

---

## Repository Structure

```text
.
├── .github/workflows/ci.yml       # Parallel CI jobs: Python (uv, ruff, pytest, openapi) & Node 22 (frontend)
├── Dockerfile & .dockerignore     # Multi-stage node:22-slim + Python 3.13 uv container (uvicorn :8080)
├── LICENSE                        # MIT License
├── docs/openapi.json              # Checked-in deterministic FastAPI OpenAPI 3.1 contract
├── frontend/                      # Carp Radar React 19 + TypeScript + Vite + Tailwind CSS v4 PWA
│   ├── public/                    # manifest.webmanifest, favicons, PNG icons (180/192/512) & og-preview.png
│   └── src/                       # 5 tabs, Emerald Sonar components, 11 SVG charts, 53 pixel icons, SW & Vitest
├── pyproject.toml & uv.lock       # Lean Python 3.13 dependencies & lockfile
├── scripts/
│   ├── export_openapi.py          # Headless OpenAPI exporter & --check drift verifier
│   ├── hash_pin.py                # PBKDF2-HMAC-SHA256 Owner Access passphrase hasher
│   └── etl/                       # Offline 4-stage legacy fishing notes ETL (v2.1 JSON output)
├── src/
│   ├── api/                       # FastAPI app, security middleware, cookies, 8 routers & Pydantic v2 DTOs
│   ├── database/                  # Canonical v2.1 schema, Turso/SQLite adapter, CRUD & transfer engine
│   ├── services/                  # Pure framework-free domain orchestrators
│   └── utils/                     # Formatting, moon, weather, conditions, media, offline, analytics & NLQ
└── tests/                         # 328 headless Python unit, API, security, packaging & E2E tests (zero live network)
```

---

## Local Development & Verification

```bash
# Install locked Python dependencies (Python 3.13+)
uv sync --frozen

# Run the FastAPI backend (Swagger UI at http://127.0.0.1:8080/docs when local)
uv run uvicorn src.api.app:app --host 127.0.0.1 --port 8080 --reload

# Run the React + Vite frontend dev server (proxies /api -> 127.0.0.1:8080)
cd frontend && npm ci && npm run dev

# Backend checks (run from repo root)
uv run ruff check .
uv run pytest
uv run python scripts/export_openapi.py --check

# Frontend checks (run from frontend/)
npm run typecheck
npm run test
npm run build
```

See [src/README.md](src/README.md), [src/api/README.md](src/api/README.md), [tests/README.md](tests/README.md), and [scripts/etl/README.md](scripts/etl/README.md) for module-level details.
