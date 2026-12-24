# Dad Fishing PWA FastAPI Backend (`src/api/`)

Stateless HTTP JSON API providing 100% feature parity with the Dad Fishing PWA domain services, built for the Stage 2 mobile-first PWA SPA while keeping the existing Streamlit app untouched during Stage 1.

## Running Locally & Exploring Endpoints

```bash
uv run uvicorn src.api.app:app --host 127.0.0.1 --port 8080 --reload
```

- **Swagger UI:** `http://127.0.0.1:8080/docs`
- **Live OpenAPI JSON:** `http://127.0.0.1:8080/openapi.json`
- **Checked-In Contract:** [`docs/openapi.json`](../../docs/openapi.json)

Whenever an endpoint or Pydantic DTO changes, regenerate and verify the contract:

```bash
uv run python scripts/export_openapi.py
uv run python scripts/export_openapi.py --check
```

## Module Layout

- `app.py`: `create_app()` factory, global exception-to-HTTP mapping, `GET /api/health`, root `GET/HEAD /sw.js`, and optional static SPA (`frontend/dist`) serving hooks.
- `dependencies.py`: `RequestContext`, lightweight `AuthRequestContext`, `HttpOnly` cookie helpers, HTTPS proxy detection (`X-Forwarded-Proto`), `require_non_demo` / `require_sandbox_writable` guards, and `validate_photo_key_for_context()`.
- `session_store.py`: Thread-safe, TTL-pruned in-process store for Demo visitor NLQ counters and IP-keyed Owner Unlock lockout state, plus HMAC-signed Demo cookie helpers.
- `schemas/`: Strict Pydantic v2 DTOs (`fishing.py`, `photos_conditions.py`, `analytics.py`, `dev_tools.py`).
- `routers/`: 8 domain routers covering all 36 `/api/*` paths.

## Endpoint Groups (36 Paths)

| Router | Endpoints | Purpose |
| --- | --- | --- |
| `app.py` | `GET /api/health` | Zero-DB liveness pulse check (`{"status": "ok"}`). |
| `routers/auth.py` | `GET /api/bootstrap`, `POST /api/auth/unlock`, `POST /api/auth/lock` | First-paint hydration (mode, status, active session, tackle, Demo AI quota) and Owner passphrase unlock/lock with 3-attempt / 60s IP lockout + `ntfy.sh` alerts. |
| `routers/sessions.py` | `GET/POST /api/sessions`, `GET /api/sessions/active`, `GET/PATCH/DELETE /api/sessions/{id}`, `POST /api/sessions/{id}/end`, `POST /api/sessions/{id}/stints/switch`, `PATCH/DELETE /api/stints/{id}` | Paginated sessions, 1-call active session hydration, swim switching, explicit-null reopen PATCH, and cascade orphan photo cleanup. |
| `routers/catches.py` | `GET/POST /api/catches`, `PATCH/DELETE /api/catches/{id}`, `GET /api/tackle/options` | Compound catch filtering/sorting/pagination, non-blocking weather/moon enrichment, backdated `stint_mismatch` detection (`confirm_stint_id`), sentinel partial PATCH, and single-connection autocomplete. |
| `routers/photos.py` | `POST /api/photos`, `GET/DELETE /api/photos/{photo_key}` | Streaming 10 MB-capped WebP upload (EXIF/GPS stripped, 5-photo Demo cap), private proxy (`Cache-Control: private, max-age=3600`, `ETag`/`304`, `Vary: Cookie`), cross-env isolation, and `409` attached-photo delete guard. |
| `routers/conditions.py` | `GET /api/conditions/lakes`, `GET /api/conditions`, `PUT /api/lakes/locations/{postcode,manual}`, `DELETE /api/lakes/locations/{lake}` | `-7..+7` day weather + offline lunar + UK Carp Spawning Radar (`configured=false` 200 when unconfigured) and ~1.1 km rounded lake coordinates. |
| `routers/analytics.py` | `GET /api/analytics/snapshot`, `GET /api/analytics/compare`, `GET /api/nlq/presets`, `POST /api/nlq/presets/{preset_id}`, `POST /api/nlq/ask` | Pure JSON analytics snapshot (Option B completed intervals, zero Plotly), Compare A vs. B, 5 zero-quota offline presets, and Gemini NLQ with server-enforced 3-question Demo cap + cache-first repeats. |
| `routers/offline.py` | `GET /api/offline/context`, `POST /api/offline/sync` | Native HTTP offline context snapshot (`enabled=false` zero-DB in Demo) and chronological bankside queue replay (500-event cap, per-item failure isolation, `403` in Demo). |
| `routers/dev_tools.py` | `GET /api/dev-tools/status`, `POST /api/dev-tools/environment`, `POST /api/dev-tools/sandbox/{seed,clear}`, `POST /api/dev-tools/weather/backfill`, `GET /api/transfer/export`, `POST /api/transfer/{preview,apply-anomalies,import}` | Secret-free Demo-masked status, Live/Test cookie switching, Live-blocked Sandbox Seed/Clear, batched weather backfill, and full v2.0/v2.1 JSON Export/Preview/Anomaly-Edit/Deflag/Atomic Import workflow. |

## HttpOnly Cookie Contract

All cookies are set with `HttpOnly`, `SameSite=Lax`, `Path=/`, and `Secure=True` whenever the request arrives over HTTPS (including behind Google Cloud Run via `X-Forwarded-Proto: https`).

| Cookie Name | Lifetime | Role |
| --- | --- | --- |
| `fishing_owner_token` | 90 days | HMAC-signed owner unlock token derived from `LIVE_ACCESS_PIN_HASH` (passphrase rotation auto-revokes prior cookies). |
| `fishing_demo_sid` | 60 minutes (sliding) | HMAC-signed per-visitor Demo sandbox identifier (`data/demo_sessions/demo_<id>.db` + Demo NLQ counter). Cleared on Owner Unlock. |
| `fishing_env_mode` | Session | `"live"` or `"test"` mode selector for unlocked/non-Demo users (strictly defaults to `"live"` on any other value; cleared on Lock). |

## HTTP Error Status Mapping

- `400 Bad Request`: Domain/input `ValueError` (invalid timestamps, missing import gates, invalid moon phase, unsafe `photo_key`).
- `401 Unauthorized`: Wrong Owner Access passphrase.
- `403 Forbidden`: `PermissionError` (Demo lockout on Live/Import/Backfill/Offline Sync, Live lockout on Sandbox Seed/Clear, cross-environment `photo_key` access).
- `404 Not Found`: `LookupError` (missing session/stint/catch/photo/preset, unknown `/api/*` or `/assets/*` path, blocked SPA traversal).
- `409 Conflict`: Attempting to `DELETE /api/photos/{key}` while still attached to a catch.
- `413 Content Too Large`: Catch photo upload exceeding 10 MB (aborted mid-stream in 64 KB chunks).
- `422 Unprocessable Entity`: Pydantic request/query schema validation errors.
- `429 Too Many Requests`: Owner unlock lockout (`Retry-After` header), Demo 5-photo `MediaQuotaError`, or Demo 3-question / Gemini rate limit.
- `503 Service Unavailable`: `MediaStorageError` (R2 outage), `postcodes.io` outage, or unconfigured/failing Gemini NLQ.

## Root `/sw.js` & Static SPA Hook

`create_app()` mounts two non-OpenAPI (`include_in_schema=False`) hooks so FastAPI can replace `nginx-light` cleanly at Stage 2 cutover:

- **`GET/HEAD /sw.js`:** Prefers `<frontend_dist>/sw.js` when SPA serving is active, falling back to `static/sw.js`. Always sets `Content-Type: application/javascript`, `Service-Worker-Allowed: /`, and `Cache-Control: no-cache, no-store, must-revalidate`.
- **Optional Static SPA (`frontend/dist` or `FRONTEND_DIST_DIR`):** Activates automatically only when the resolved directory exists and contains `index.html` (pass `frontend_dist_dir=None` to disable explicitly). Mounts `/assets` with 1-year `immutable` caching, serves root static files safely (blocking `..` traversal and escaping symlinks), keeps `/api/*` and `/assets/*` returning real `404`s, and serves `index.html` with `Cache-Control: no-cache` for client-side routes.
