# Dad Fishing PWA (`fishing-tracker-pwa`)

[![CI](https://github.com/zach-penn-2807/fishing-tracker-pwa/actions/workflows/ci.yml/badge.svg)](https://github.com/zach-penn-2807/fishing-tracker-pwa/actions/workflows/ci.yml)

A mobile-first Progressive Web App (PWA) for logging UK carp fishing sessions, time-bounded swim stints, 3-rod catch placements, private catch photos, live bankside weather & spawning conditions, offline catches, and natural-language logbook exploration.

## Current Architecture Overview (V2.12 + Stage 1 FastAPI Backend)

- **Core Carp & Swim Domain:** Tracks angling sessions (`sessions`), time-bounded swim moves (`swim_stints`), carp catches (`catches` for `Mirror` / `Common` across `Left`, `Middle`, `Right` rods with structured `bait`/`rig` autocomplete), and privacy-rounded lake coordinates (`lake_locations`, ~1.1 km).
- **Canonical Integer Weights:** All weights are stored canonically as integer `weight_grams`, with UK `lb/oz` and `kg` conversions isolated in `src/utils/formatting.py`.
- **Cloud Persistence & Mode Isolation:** Routes all DB connections through `src/database/connection.py`. Live Mode connects to Turso Cloud (`libsql`, with automatic local SQLite fallback); Test Mode (`data/fishing_test.db`) and per-visitor Public Demo sandboxes (`data/demo_sessions/demo_<id>.db`) remain strictly local.
- **Private Catch Photos:** Compresses uploads (JPEG/PNG/HEIC/WebP, max 10 MB) to EXIF/GPS-stripped 1280 px WebP via `Pillow` + `pillow-heif`, stored privately in Cloudflare R2 (Live) or local disk (Test/Demo, 5-photo Demo cap).
- **Weather, Astronomy & Spawning Radar:** Computes offline moon illumination, 8-phase names, and moonrise/moonset (`astral`), plus non-blocking Open-Meteo weather/pressure trends, UK postcode lookup (`postcodes.io`), 30-day batched backfill, and a `-7..+7` day Carp Spawning Radar.
- **Offline Bankside Queue & PWA:** Lightweight root-scoped Service Worker (`static/sw.js`, `Service-Worker-Allowed: /`) with self-contained `static/offline.html` and chronological auto-sync (`src/utils/offline_sync.py`) enforcing the 4-field catch duplicate guard.
- **Headless Analytics & Gemini NLQ:** Pure completed-interval effort engine (`src/utils/analytics.py`) with UK local-time bite bucketing, Compare A vs. B, 5 zero-API-call offline presets, and read-only Gemini filter translation (`src/utils/nlq.py`, capped at 3 live AI questions per Demo visitor).
- **Strangler Fig FastAPI Migration (Stage 1 Complete):** All business logic lives in Streamlit-free `src/services/` and is exposed via a 100%-parity FastAPI JSON API (`src/api/`) with `HttpOnly` signed cookies, root `/sw.js` & optional `frontend/dist` SPA hooks, and a checked-in OpenAPI 3.1 contract (`docs/openapi.json`). The existing Streamlit + Nginx runtime (`app.py` + `docker/`) remains live and deployable until Stage 2 frontend cutover.

## Repository Structure

```text
.
├── .github/workflows/ci.yml       # GitHub Actions CI (uv, ruff check, pytest)
├── .streamlit/config.toml         # Streamlit theme & static serving config
├── Dockerfile & .dockerignore     # Python 3.13 uv + nginx-light container for Cloud Run (port 8080)
├── app.py                         # Current Streamlit entry point (Strangler Fig live UI)
├── docker/                        # Nginx root /sw.js proxy & Cloud Run startup readiness script
├── docs/openapi.json              # Checked-in deterministic FastAPI OpenAPI 3.1 contract
├── pyproject.toml & uv.lock       # Python 3.13 dependencies & locked environment
├── scripts/
│   ├── export_openapi.py          # Headless OpenAPI exporter & --check drift verifier
│   ├── hash_pin.py                # PBKDF2-HMAC-SHA256 Owner Access passphrase hasher
│   ├── generate_placeholder_icons.py
│   └── etl/                       # Offline 4-stage legacy fishing notes ETL (v2.1 JSON output)
├── src/
│   ├── api/                       # FastAPI app, HttpOnly cookie auth, 8 routers & Pydantic v2 DTOs
│   ├── database/                  # Canonical v2.1 schema, Turso/SQLite adapter, CRUD & transfer engine
│   ├── services/                  # Pure Streamlit-free domain orchestrators
│   ├── ui/                        # Legacy Streamlit presentation layer & compatibility shims
│   └── utils/                     # Pure formatting, moon, weather, conditions, media, offline, analytics & NLQ
├── static/                        # PWA manifest, icons (180/192/512), sw.js & offline.html
└── tests/                         # 345+ headless unit, API, packaging & E2E tests (zero live network)
```

## Local Development & Verification

```bash
# Install locked dependencies (Python 3.13+)
uv sync --frozen

# Run the live Streamlit UI locally
uv run streamlit run app.py

# Run the Stage 1 FastAPI JSON API locally (Swagger UI at http://127.0.0.1:8080/docs)
uv run uvicorn src.api.app:app --host 127.0.0.1 --port 8080 --reload

# Lint, run the full headless test suite, and verify the OpenAPI contract
uv run ruff check .
uv run pytest
uv run python scripts/export_openapi.py --check
```

See [src/README.md](src/README.md), [src/api/README.md](src/api/README.md), [tests/README.md](tests/README.md), and [scripts/etl/README.md](scripts/etl/README.md) for module-level details.
