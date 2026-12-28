# Dad Fishing PWA — Carp Radar (`fishing-tracker-pwa`)

[![CI](https://github.com/zach-penn-2807/fishing-tracker-pwa/actions/workflows/ci.yml/badge.svg)](https://github.com/zach-penn-2807/fishing-tracker-pwa/actions/workflows/ci.yml)

A mobile-first, offline-capable Progressive Web App (PWA) for logging UK carp fishing sessions, time-bounded swim stints, 3-rod catch placements, private catch photos, bankside weather & spawning conditions, offline catches, and natural-language logbook exploration.

## Architecture Overview (V3.0 — Carp Radar)

- **Emerald Sonar Mobile PWA (`frontend/`):** React 19 + TypeScript + Vite + Tailwind CSS v4 frontend with self-hosted typography (`Pixelify Sans`, `VT323`, `Inter`), 53 custom 8-bit inline SVGs, zero-dependency SVG/Tailwind charts (all 11 backend `chart_kind` views), and 5 tabs: **Log**, **Sessions**, **Explore** (Ask, Stats, Compare A vs. B, Compound Filter, PB Photo Gallery), **Conditions** (`-7..+7` day Spawning Radar + true offline lunar math), and **More** (Lakes, Weather Backfill, Dev Tools, v2.0/v2.1 JSON Transfer Wizard, Owner Access).
- **Single-Container FastAPI Backend (`src/api/`):** Serves the built SPA (`frontend/dist`), root-scoped `/sw.js` (`Service-Worker-Allowed: /`, `no-cache`), `/manifest.webmanifest` (`application/manifest+json`), and 36 `/api/*` REST endpoints directly via `uvicorn` on port `8080` (no Nginx, no Streamlit, no Plotly).
- **Canonical Integer Weights:** All weights are stored canonically as integer `weight_grams`, with UK `lb/oz` and `kg` conversions isolated in `src/utils/formatting.py` and `frontend/src/utils/formatting.ts`.
- **Cloud Persistence & Mode Isolation:** Routes all DB connections through `src/database/connection.py`. Live Mode connects to Turso Cloud (`libsql`, with automatic local SQLite fallback); Test Mode (`data/fishing_test.db`) and per-visitor Public Demo sandboxes (`data/demo_sessions/demo_<id>.db`) remain strictly local.
- **Private Catch Photos:** Compresses uploads (JPEG/PNG/HEIC/WebP, max 10 MB) to EXIF/GPS-stripped 1280 px WebP via `Pillow` + `pillow-heif`, stored privately in Cloudflare R2 (Live) or local disk (Test/Demo, 5-photo Demo cap).
- **Unified Offline Engine:** `vite-plugin-pwa` (`injectManifest`) generates root `/sw.js` precaching the SPA shell and fonts while keeping `/api/*` network-only, paired with a pure JSON `localStorage` queue (`src/utils/offline_sync.py`) enforcing the 4-field catch duplicate guard and offline `suncalc` lunar calculations.
- **Security Hardening & Two-Service Cloud Run Ready:** Supports both a zero-secret Public Portfolio Demo (`APP_PUBLIC_DEMO=true`, IP-keyed NLQ & sandbox rate limits) and a private Owner-Locked Live service (`APP_REQUIRE_OWNER_AUTH=true`, PBKDF2 passphrase + exponential backoff + global unlock throttle, 90-day `HttpOnly` cookie, CSRF `Origin`/`Sec-Fetch-Site` guard, strict `CSP`/`HSTS`/`X-Frame-Options`, and production `/docs` suppression).

## Repository Structure

```text
.
├── .github/workflows/ci.yml       # Parallel CI jobs: Python (uv, ruff, pytest, openapi) & Node 22 (frontend)
├── Dockerfile & .dockerignore     # Multi-stage node:22-slim + Python 3.13 uv container (uvicorn :8080)
├── docs/openapi.json              # Checked-in deterministic FastAPI OpenAPI 3.1 contract
├── frontend/                      # Carp Radar React 19 + TypeScript + Vite + Tailwind CSS PWA
│   ├── public/                    # Canonical manifest.webmanifest, favicons & PNG icons (180/192/512)
│   └── src/                       # Tabs, Emerald Sonar components, SVG charts, pixel icons, SW & Vitest tests
├── pyproject.toml & uv.lock       # Lean Python 3.13 dependencies (zero Streamlit/Plotly) & lockfile
├── scripts/
│   ├── export_openapi.py          # Headless OpenAPI exporter & --check drift verifier
│   ├── hash_pin.py                # PBKDF2-HMAC-SHA256 Owner Access passphrase hasher
│   └── etl/                       # Offline 4-stage legacy fishing notes ETL (v2.1 JSON output)
├── src/
│   ├── api/                       # FastAPI app, security middleware, cookies, 8 routers & Pydantic v2 DTOs
│   ├── database/                  # Canonical v2.1 schema, Turso/SQLite adapter, CRUD & transfer engine
│   ├── services/                  # Pure framework-free domain orchestrators
│   └── utils/                     # Pure formatting, moon, weather, conditions, media, offline, analytics & NLQ
└── tests/                         # 326 headless Python unit, API, packaging & E2E tests (zero live network)
```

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
