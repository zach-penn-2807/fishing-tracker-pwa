# Dad Fishing PWA (`fishing-tracker-pwa`)

[![CI](https://github.com/zach-penn-2807/fishing-tracker-pwa/actions/workflows/ci.yml/badge.svg)](https://github.com/zach-penn-2807/fishing-tracker-pwa/actions/workflows/ci.yml)

A mobile-first Progressive Web App (PWA) built with Python and Streamlit for logging carp fishing sessions, swim stints, rod placements, and lunar context, plus importing and exporting v2.0 JSON data bundles.

## Current Architecture Overview (V2.1 + V2.2)

- **Core Domain:** Tracks carp angling sessions (`sessions`), time-bounded swim moves (`swim_stints`), and carp catches (`catches`) classified as `Mirror` or `Common` across `Left`, `Middle`, and `Right` rods.
- **Canonical Storage & Units:** Weights are stored canonically as integer `weight_grams` in SQLite (`data/fishing.db`, git-ignored) with UI support for UK `lb/oz` and `kg`.
- **Astronomical Moon Context:** Calculates lunar illumination percentage (`0.0%`–`100.0%`) and 8-phase classifications via `src/utils/moon.py`, including backfill for `"Unknown"` or `<= 0.0` entries during import.
- **Navigation:** Uses Streamlit multipage navigation (`st.navigation`) in `app.py` to route between the core **Fishing Tracker** (`Log`, `Sessions`, `Explore`) and **Backup & Import/Export** (`src/ui/transfer_page.py`).
- **V1 Archive Note:** The earlier V1 GPS/multi-species/Folium design (`map_tab.py`, `stats_tab.py`) has been superseded by the V2.1 Carp & Swim architecture.

## Repository Structure

```text
.
├── .github/workflows/ci.yml       # GitHub Actions CI (uv, ruff check, pytest)
├── .streamlit/config.toml         # Streamlit theme & static serving config
├── Dockerfile & .dockerignore     # Lean Python 3.13 uv container for Cloud Run (port 8080)
├── app.py                         # Multipage entry point & PWA head/banner wiring
├── pyproject.toml & uv.lock       # Python dependencies & locked environment
├── scripts/etl/                   # Legacy notes ETL pipeline (steps 1–4)
├── src/
│   ├── database/                  # SQLite schema, tracker queries & transfer DB engine
│   ├── ui/                        # Tracker tabs, formatting helpers, transfer UI & PWA helper
│   └── utils/                     # Moon calculations & import validation/anomaly helpers
├── static/manifest.json           # Web app manifest for Add to Home Screen
└── tests/                         # Unit and end-to-end tests