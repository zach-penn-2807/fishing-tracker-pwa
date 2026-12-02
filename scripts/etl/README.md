# Legacy Notes ETL (`scripts/etl/`)

Standalone pipeline scripts for transforming unstructured historical fishing notes (such as `Pit 2 full report 20/21/22.txt`) into a v2.0 JSON import bundle compatible with `src/utils/transfer.py` and `src/database/transfer_db.py`[cite: 3, 4, 6].

## Pipeline Stages

1. `step1_normalize.py`: Strips Unicode replacement characters (`U+FFFC`), normalizes blank lines and headers/tokens, and inventories non-standard lines[cite: 4, 6].
2. `step2_segment.py`: Groups lines into chronological sessions and mid-session swim stints with start/end timestamps[cite: 4, 6].
3. `step3_parse_catches.py`: Parses `Mirror` and `Common` carp records (defaulting valid weight lines without an explicit species keyword to `Mirror`), converts weights to integer grams, formats ISO-8601 timestamps, and handles exclusions/notes[cite: 4, 6].
4. `step4_export_bundle.py`: Validates against v2.0 bundle structure (`format_version: "2.0"`, `temp_session_id`, `temp_stint_id`, `sessions`, `swim_stints`, `catches`) and writes the JSON bundle and quarantine/exclusion reports[cite: 4, 6].

## Domain & Edge-Case Rules

- Default lake is `'Pit 2'` unless overridden in session headers; blank sessions are preserved, while non-carp species, unlanded fish, and guest catches are excluded from `catches`[cite: 4].
- Raw notes and generated ETL output files are excluded from Git via `.gitignore` to keep local historical data private[cite: 4].
- Catches exported with `0.0` illumination or `"Unknown"` moon phase are recalculated via `src/utils/moon.py` during import/validation, and suspicious timestamps/swims (such as `sess_007`, `sess_026`, `sess_055`, or `Unknown Swim`) can be reviewed/edited in the importer UI[cite: 3, 4].