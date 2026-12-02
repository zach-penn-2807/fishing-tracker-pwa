# Dad Fishing PWA (`fishing-tracker-pwa`)

A mobile-first Progressive Web App (PWA) built with Python and Streamlit for logging carp fishing sessions, swim stints, rod placements, and lunar context, plus importing and exporting v2.0 JSON data bundles.

## Current Architecture Overview (V2.1 + V2.2)

- **Core Domain:** Tracks carp angling sessions (`sessions`), time-bounded swim moves (`swim_stints`), and carp catches (`catches`) classified as `Mirror` or `Common` across `Left`, `Middle`, and `Right` rods[cite: 2, 3].
- **Canonical Storage & Units:** Weights are stored canonically as integer `weight_grams` in SQLite (`data/fishing.db`, git-ignored) with UI support for UK `lb/oz` and `kg`[cite: 2, 3, 4].
- **Astronomical Moon Context:** Calculates lunar illumination percentage (`0.0%`–`100.0%`) and 8-phase classifications via `src/utils/moon.py`, including backfill for `"Unknown"` or `<= 0.0` entries during import[cite: 2, 3].
- **Navigation:** Uses Streamlit multipage navigation (`st.navigation`) in `app.py` to route between the core **Fishing Tracker** (`Log`, `Sessions`, `Explore`) and **Backup & Import/Export** (`src/ui/transfer_page.py`)[cite: 2, 3, 6].
- **V1 Archive Note:** The earlier V1 GPS/multi-species/Folium design (`map_tab.py`, `stats_tab.py`) has been superseded by the V2.1 Carp & Swim architecture[cite: 1, 2, 6].

## Repository Structure

```text
.
├── .streamlit/config.toml         # Streamlit theme & static serving config
├── app.py                         # Multipage entry point & PWA head/banner wiring
├── pyproject.toml & uv.lock       # Python dependencies & locked environment
├── scripts/etl/                   # Legacy notes ETL pipeline (steps 1–4)
├── src/
│   ├── database/                  # SQLite schema, tracker queries & transfer DB engine
│   ├── ui/                        # Tracker tabs, formatting helpers, transfer UI & PWA helper
│   └── utils/                     # Moon calculations & import validation/anomaly helpers
├── static/manifest.json           # Web app manifest for Add to Home Screen
└── tests/                         # Unit and end-to-end tests for import/export