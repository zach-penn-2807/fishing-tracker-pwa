# Test Suite (`tests/` & `frontend/src/**/__tests__/`)

Headless automated test suites covering both the Python backend (`uv run pytest`, **326 tests**) and the Carp Radar React PWA (`frontend/`, Vitest, **90 tests across 23 files**) — all with **zero live network calls**.

## Backend Test Categories (`tests/`)

- **Database, Schema & Turso:** `test_schema_v21_db.py`, `test_db_separation.py`, `test_env.py`, `test_edit_delete_db.py`, `test_turso_config.py`, `test_turso_adapter.py`, `test_turso_db_routing.py`, `test_turso_transfer_transactions.py`, `test_turso_ui_status.py`, `test_phase1_hardening.py`, `test_phase2_db_performance.py`, `test_phase3_mobile_queries.py`.
- **JSON Transfer, Seeding & Legacy ETL:** `test_transfer_step1.py`–`test_transfer_step4_e2e.py`, `test_transfer_v21.py`, `test_pre_import_backup.py`, `test_seeder.py`, `test_seeder_v21.py`, `test_v23_e2e.py`, `test_etl_step2_segment.py`, `test_etl_step3_parse.py`, `test_etl_step4_export.py`.
- **Auth, Public Demo, Security & Notifications:** `test_auth.py`, `test_demo_sandbox.py`, `test_demo_transfer_gate.py`, `test_dev_tools.py`, `test_dev_tools_demo_gate.py`, `test_app_mode_routing.py`, `test_notifications.py`, `test_phase13_security_hardening.py`.
- **Weather, Moon & Conditions:** `test_moon_astronomy.py`, `test_weather.py`, `test_weather_backfill.py`, `test_catch_weather_wiring.py`, `test_conditions.py`, `test_conditions_tab.py`, `test_dev_tools_weather.py`.
- **Catch Photos & Media Isolation:** `test_media_hygiene.py`, `test_media_processing.py`, `test_media_storage.py`, `test_media_db_helpers.py`, `test_photo_ui_helpers.py`, `test_dev_tools_media.py`.
- **Offline Sync & Frontend PWA Assets:** `test_offline_sync.py`, `test_pwa_assets.py` (validates `frontend/public/manifest.webmanifest` & PNG icon dimensions).
- **Headless Analytics & Gemini NLQ:** `test_analytics_engine.py`, `test_analytics_tab_helpers.py`, `test_nlq_db_filters.py`, `test_nlq_translator.py`, `test_nlq_engine.py`, `test_nlq_ui_helpers.py`, `test_nlq_dev_tools.py`.
- **Domain Services & Decoupling Guards:** `test_catch_service.py`, `test_services_decoupling.py` (repo-wide zero Streamlit/Plotly/legacy-UI AST check), `test_display_unit.py`, `test_log_tackle_helpers.py`, `test_log_edit_delete_helpers.py`, `test_sessions_tackle_helpers.py`, `test_sessions_edit_delete_helpers.py`.
- **FastAPI Backend, Contract Alignment, E2E & OpenAPI Drift:** `test_api_auth_bootstrap.py`, `test_api_fishing.py`, `test_api_photos_conditions.py`, `test_api_analytics_nlq.py`, `test_api_offline_devtools.py`, `test_phase12_api_alignment.py`, `test_api_e2e.py`.
- **CI, Packaging & Hygiene:** `test_ci_packaging.py`, `test_project_hygiene.py`.

## Running Checks

```bash
# Backend checks (repo root)
uv run ruff check .
uv run pytest
uv run python scripts/export_openapi.py --check

# Frontend checks (frontend/)
npm run typecheck
npm run test
npm run build
```
