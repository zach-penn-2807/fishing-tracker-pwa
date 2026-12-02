## `src/README.md`

```markdown
# Core Application (`src/`)

Contains the database access layers, Streamlit UI views, unit/time formatting helpers, PWA integration, and utility modules for the Dad Fishing PWA.

## Modules

### `src/database/`
- `db.py`: Core V2 relational SQLite layer (`sessions`, `swim_stints`, `catches`), session/swim stint lifecycle (`switch_swim`, `find_stint_for_timestamp`), catch logging/queries, and drill-down/filter/comparison queries[cite: 2, 6].
- `transfer_db.py`: Decoupled SQLite import/export engine supporting `replace` and `append` modes, atomic rollback, foreign key resolution for temporary IDs, 4-field catch match detection (`caught_at`, `weight_grams`, `carp_type`, `rod`) with manual deflagging override, and filtered v2.0 JSON export[cite: 3, 6].

### `src/ui/`
- `log_tab.py`: **Log** view for active session state, swim switching (current or earlier timestamp), retroactive swim stint mismatch handling, and fast carp catch logging[cite: 2, 6].
- `sessions_tab.py`: **Sessions** view showing session durations, chronological swim stint windows, `Mirror`/`Common` counts, and catches by session/swim[cite: 2, 6].
- `analytics_tab.py`: **Explore** view with lake-to-swim drill-downs, `Mirror`/`Common` ratios and counts, `Left`/`Middle`/`Right` rod summaries, size filters (`> X` / `< Y` in `lb/oz` or `kg`), and side-by-side comparisons (swims and moon phases)[cite: 2, 6].
- `transfer_page.py`: Dedicated **Backup & Import/Export** multipage view with inline anomaly editing, duplicate/4-field match review and deflagging, `Replace All` safeguard, and filtered v2.0 JSON download[cite: 3, 6].
- `formatting.py`: Weight conversions (`grams` <-> UK `lb/oz` <-> `kg`), duration and swim window formatting, and `Mirror:Common` ratio/count formatting[cite: 2, 6].
- `pwa_helper.py`: PWA head injection and connectivity status helpers used alongside `.streamlit/config.toml` and `static/manifest.json`[cite: 2, 3, 6].

### `src/utils/`
- `moon.py`: Offline astronomical moon illumination percentage (`0.0`–`100.0`) and 8-phase classification from timestamp[cite: 2, 6].
- `transfer.py`: v2.0 JSON bundle validation, schema/type/timestamp checks, moon backfill triggers, 4-field match key generation, and pre-import anomaly detection[cite: 3, 6].

## AI Handoff Notes

- Keep `src/database/transfer_db.py` decoupled from `src/database/db.py` so import/export changes do not regress live session logging or analytics[cite: 3].
- Keep pure transformation/validation helpers in `src/ui/transfer_page.py` and `src/utils/` separable from Streamlit widget state where possible so unit tests can exercise them directly[cite: 3].