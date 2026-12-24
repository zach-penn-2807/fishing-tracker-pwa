# Legacy Notes ETL (`scripts/etl/`)

Standalone, 100% offline pipeline scripts for transforming unstructured historical fishing notes (such as `Pit 2 full report 20/21/22.txt`) into a native **v2.1** JSON import bundle compatible with `src/utils/transfer.py` and `src/database/transfer_db.py`.

## Pipeline Stages

1. `step1_normalize.py`: Strips Unicode replacement characters (`U+FFFC`), normalizes blank lines and canonical swim names, and writes `scripts/etl/output/step1_cleaned.txt`.
2. `step2_segment.py`: Groups lines into chronological sessions (supporting day-first, month-first, slash-date, and lake-override headers) and time-bounded swim stints with strict clock-time parsing, writing `scripts/etl/output/step2_segmented.json`.
3. `step3_parse_catches.py`: Parses `Mirror` and `Common` carp catches (defaulting weight-bearing lines without an explicit species to `Mirror`), converts weights to canonical integer `weight_grams`, deduplicates multi-catch photo captions and stock notes, computes offline moon illumination % and phase via `src/utils/moon.py:calculate_moon_details()`, and extracts canonical v2.1 `bait` and `rig` fields into `scripts/etl/output/step3_parsed.json`.
4. `step4_export_bundle.py`: Validates records against v2.1 constraints, writes `scripts/etl/output/step4_quarantine_report.json`, and exports the native v2.1 bundle (`format_version: "2.1"`, `lake_locations: []`, automated weather/photo/lunar rise-set fields set to `null`) to `scripts/etl/output/pit2_legacy_import_v2_1.json`.

## Running the Pipeline Locally

Place your raw notes at `scripts/etl/raw_notes.txt` (git-ignored) and run:

```bash
uv run python scripts/etl/step1_normalize.py
uv run python scripts/etl/step2_segment.py
uv run python scripts/etl/step3_parse_catches.py
uv run python scripts/etl/step4_export_bundle.py
```