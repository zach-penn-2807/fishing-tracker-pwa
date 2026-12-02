# Test Suite (`tests/`)

Automated unit and end-to-end tests verifying v2.0 JSON bundle validation, anomaly detection, SQLite import/export transactions, UI transfer helpers, and multipage wiring[cite: 3, 6].

## Test Files

- `tests/test_transfer_step1.py`: Tests `src/utils/transfer.py` bundle validation (`format_version == "2.0"`, timestamps, `carp_type`, `rod`, positive integer `weight_grams`), moon backfill, 4-field catch match keys, schema rejection, and anomaly detection[cite: 3, 6].
- `tests/test_transfer_step2.py`: Tests `src/database/transfer_db.py` transactional `replace` and `append` modes, atomic rollback, foreign key resolution, 4-field match skipping with manual deflagging override, and filtered round-trip JSON export[cite: 3, 6].
- `tests/test_transfer_step3.py`: Tests `src/ui/transfer_page.py` anomaly edit patching and re-validation, deflag selection mapping into import, filtered export payloads, and `app.py` navigation wiring[cite: 3, 6].
- `tests/test_transfer_step4_e2e.py`: End-to-end round-trip tests covering bundle validation, inline anomaly fixes, `append` import with 4-field match deflagging, filtered export, and re-import into a clean database while preserving notes and moon fields[cite: 3, 6].

## Running Tests

```bash
uv run pytest