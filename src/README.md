# Core Application (`src/`)

Contains the layered backend, pure domain services, FastAPI HTTP JSON API, utility modules, and current Strangler Fig Streamlit UI for the Dad Fishing PWA.

## Layer Architecture & Guardrails

- **Zero UI Coupling Below `src/ui/`:** `src/database/`, `src/utils/`, `src/services/`, and `src/api/` contain zero `streamlit` or `src.ui` imports (verified via AST tests).
- **Pure Database Layer:** `src/database/db.py` and `src/database/transfer_db.py` never make network, cloud media, or AI calls, and transactional import/export stays decoupled from live session CRUD.
- **Canonical Storage:** All fish weights are stored as canonical integer `weight_grams`; UK `lb/oz` and `kg` presentation formatting lives in `src/utils/formatting.py`.

## Modules

### `src/database/`
- `schema.py`: Single canonical v2.1 SQLite/libSQL DDL, idempotent column migrations, and mobile query indexes (`ensure_v21_schema()`).
- `config.py`: Turso Cloud credential loading (`TURSO_DATABASE_URL`, `TURSO_AUTH_TOKEN`) with fail-loud half-config checks and `PYTEST_CURRENT_TEST` `.env` suppression.
- `connection.py`: Unified `open_connection()` factory, `DictRow` / `LibSQLConnectionAdapter`, secret-safe storage status descriptor, and lazy schema-init cache.
- `env.py`: Live/Test/Demo path definitions, `assert_not_live_db()` safety guard, backup filename builder, and emptiness check.
- `demo_sandbox.py`: Isolated per-visitor Demo SQLite sandbox provisioning, 60-minute TTL expiry, 25-file ceiling, and WAL/media cleanup.
- `db.py`: Core V2.1 CRUD, bulk projections & mobile pagination (`get_all_sessions()`, `query_catches()`), tackle autocomplete, lake locations, and read-only cascade `photo_key` helpers.
- `transfer_db.py`: Decoupled atomic v2.0/v2.1 JSON import (`replace` / `append` with 4-field catch duplicate detection & deflagging) and <=4-query bulk export engine.

### `src/utils/`
- `env_loader.py`: Pure-stdlib mtime/size-cached `.env` parser with `os.environ` precedence and automatic `PYTEST_CURRENT_TEST` suppression.
- `formatting.py`: Canonical weight (`grams` <-> UK `lb/oz` <-> `kg`), duration, swim window, and `Mirror:Common` ratio formatting.
- `auth.py`: PBKDF2-HMAC-SHA256 passphrase hashing, 3-attempt/60s lockout, and 90-day HMAC-signed owner tokens.
- `notifications.py`: Non-blocking `ntfy.sh` security alerts (3s timeout) for owner logins and lockouts.
- `moon.py`: Offline astronomical moon illumination %, 8-phase classification, and `astral` moonrise/moonset times.
- `weather.py`: Pure-stdlib Open-Meteo historical/forecast weather client, `postcodes.io` UK lookup (~1.1 km rounding), bounded TTL caches, catch enrichment, and 30-day batched backfill.
- `conditions.py`: Headless `-7..+7` day conditions loader and UK carp spawning likelihood estimator with offline lunar-only fallback.
- `media.py`: Pillow + `pillow-heif` WebP processing (1280 px, EXIF/GPS stripping, 10 MB cap), pooled Cloudflare R2 backend, and local disk backend with 5-photo Demo quota.
- `offline_sync.py`: Shared `localStorage` keys, offline context snapshot export, and chronological event queue replay with per-item failure isolation.
- `transfer.py`: v2.0/v2.1 JSON bundle validation, moon backfill triggers, 4-field catch match key generation, and anomaly detection.
- `seeder.py`: Randomised v2.1 Test/Demo database seeder with realistic baits, rigs, weather, and lake locations.
- `analytics.py`: Pure completed-interval effort KPIs (Option B), UK local-time bite bucketing, PB progression, tackle leaderboards, and Bait x Rig matrix.
- `analytics_charts.py`: Decoupled Plotly chart builders used by the current Streamlit Explore tab (retired at Stage 2 cutover).
- `nlq.py` & `nlq_engine.py`: Read-only Gemini filter translator (`NLQQuerySpec` + OpenAPI 3.0 enum schema) and deterministic query/preset execution engine with `include_figure=False` JSON payloads.

### `src/services/`
- `catch_service.py`: Unified catch/tackle/weather/photo CRUD orchestrators (`create_catch_record`, `edit_catch_record`, `delete_{catch,stint,session}_with_media`).
- `lake_service.py`: Lake coordinate management, weather backfill gating/summaries, and `-7..+7` day conditions orchestration.
- `transfer_service.py`: Anomaly edit application, duplicate deflagging, pre-import backup gating, and export filter queries.
- `analytics_service.py`: Plotly-free analytics snapshot loading, Compare A vs. B (`build_comparison_summary`), and Demo-quota-aware NLQ orchestration.
- `app_service.py`: Mode resolution (`resolve_app_mode`), secret-free status formatters, callback-decoupled owner unlock/lock handlers, and environment state/cache cleanup.

### `src/api/`
- Complete FastAPI HTTP JSON REST API (36 endpoints across 8 routers + `/api/health`), stateless `HttpOnly` cookies, root `/sw.js` & optional static SPA hooks. See [src/api/README.md](api/README.md).

### `src/ui/` (Strangler Fig Legacy Presentation Layer)
- Thin Streamlit views (`log_tab.py`, `sessions_tab.py`, `analytics_tab.py`, `conditions_tab.py`, `dev_tools_page.py`, `transfer_page.py`) and browser bridges (`auth_cookie.py`, `offline_bridge.py`, `photo_ui.py`, `pwa_helper.py`, `formatting.py` shim) kept 100% functional until Stage 2 frontend cutover.
