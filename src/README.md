# Core Application (`src/`)

Contains the layered backend, pure domain services, utility modules, and FastAPI HTTP JSON API for **Carp Radar** (Dad Fishing PWA).

## Layer Architecture & Guardrails

- **Zero Legacy UI Coupling:** The entire `src/` tree contains zero `streamlit`, `plotly`, or `src.ui` imports (enforced via repo-wide AST check in `tests/test_services_decoupling.py`).
- **Pure Database Layer:** `src/database/db.py` and `src/database/transfer_db.py` never make network, cloud media, or AI calls, and transactional import/export stays decoupled from live session CRUD.
- **Canonical Storage:** All fish weights are stored as canonical integer `weight_grams`; UK `lb/oz` and `kg` presentation formatting lives in `src/utils/formatting.py` (and mirrored in `frontend/src/utils/formatting.ts`).

## Modules

### `src/database/`
- `schema.py`: Single canonical v2.1 SQLite/libSQL DDL, idempotent column migrations, and mobile query indexes (`ensure_v21_schema()`).
- `config.py`: Turso Cloud credential loading (`TURSO_DATABASE_URL`, `TURSO_AUTH_TOKEN`) with fail-loud half-config checks and `PYTEST_CURRENT_TEST` `.env` suppression.
- `connection.py`: Unified `open_connection()` factory, `DictRow` / `LibSQLConnectionAdapter`, secret-safe storage status descriptor, and lazy schema-init cache.
- `env.py`: Live/Test/Demo path definitions, `assert_not_live_db()` safety guard, backup filename builder, and emptiness check.
- `demo_sandbox.py`: Isolated per-visitor Demo SQLite sandbox provisioning, 60-minute TTL expiry, 25-file ceiling, and WAL/media cleanup.
- `db.py`: Core V2.1 CRUD, bulk projections, multi-value filtering & mobile pagination (`get_all_sessions()`, `query_catches()`), UK meteorological season helpers, tackle autocomplete, lake locations, and read-only cascade `photo_key` helpers.
- `transfer_db.py`: Decoupled atomic v2.0/v2.1 JSON import (`replace` / `append` with 4-field catch duplicate detection & deflagging) and <=4-query bulk export engine.

### `src/utils/`
- `env_loader.py`: Pure-stdlib mtime/size-cached `.env` parser with `os.environ` precedence and automatic `PYTEST_CURRENT_TEST` suppression.
- `formatting.py`: Canonical weight (`grams` <-> UK `lb/oz` <-> `kg`), duration, swim window, and `Mirror:Common` ratio formatting.
- `auth.py`: PBKDF2-HMAC-SHA256 passphrase hashing, `APP_REQUIRE_OWNER_AUTH` config, exponential-backoff lockout (`60s -> 5m -> 30m -> 2h`), and 90-day HMAC-signed owner tokens.
- `notifications.py`: Non-blocking `ntfy.sh` security alerts (3s timeout) for owner logins and lockouts.
- `moon.py`: Offline astronomical moon illumination %, 8-phase classification, and `astral` moonrise/moonset times.
- `weather.py`: Pure-stdlib Open-Meteo historical/forecast weather client, `postcodes.io` UK lookup (~1.1 km rounding), bounded TTL caches, catch enrichment, and 30-day batched backfill.
- `conditions.py`: Headless `-7..+7` day conditions loader and UK carp spawning likelihood estimator with offline lunar-only fallback.
- `media.py`: Pillow + `pillow-heif` WebP processing (1280 px, EXIF/GPS stripping, 10 MB cap), pooled Cloudflare R2 backend, and local disk backend with 5-photo Demo quota.
- `offline_sync.py`: Shared `localStorage` keys, offline context snapshot export, and chronological event queue replay with per-item failure isolation.
- `transfer.py`: v2.0/v2.1 JSON bundle validation, moon backfill triggers, 4-field catch match key generation, and anomaly detection.
- `seeder.py`: Randomised v2.1 Test/Demo database seeder with realistic baits, rigs, weather, and lake locations.
- `analytics.py`: Pure completed-interval effort KPIs (Option B), UK local-time bite bucketing, PB progression, tackle leaderboards, and Bait x Rig matrix.
- `nlq.py` & `nlq_engine.py`: Read-only Gemini filter translator (`NLQQuerySpec` + OpenAPI 3.0 enum schema) and pure-JSON deterministic query/preset execution engine (`chart_kind`, `chart_data`, `headline_stats` — zero Plotly).

### `src/services/`
- `catch_service.py`: Unified catch/tackle/weather/photo CRUD orchestrators (`create_catch_record`, `edit_catch_record`, `delete_{catch,stint,session}_with_media`).
- `lake_service.py`: Lake coordinate management, weather backfill gating/summaries, and `-7..+7` day conditions orchestration.
- `transfer_service.py`: Anomaly edit application, duplicate deflagging, pre-import backup gating, and export filter queries.
- `analytics_service.py`: Pure-JSON analytics snapshot loading, 5-dimension Effort-safe Compare A vs. B (`lake`, `swim`, `bait`, `season`, `moon`), and Demo-quota-aware NLQ orchestration.
- `app_service.py`: Mode resolution (`resolve_app_mode`), secret-free status formatters, callback-decoupled owner unlock/lock handlers, and environment state/cache cleanup.

### `src/api/`
- Complete FastAPI HTTP JSON REST API (36 endpoints across 8 routers + `/api/health`), security headers/CSRF middleware, `HttpOnly` cookies, and built SPA (`frontend/dist`) + strict root `/sw.js` serving. See [src/api/README.md](api/README.md).
