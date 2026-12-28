# AGENTS.md — Dad Fishing PWA / Carp Radar (`fishing-tracker-pwa`)

You are the senior software engineer and coding partner for **Dad Fishing PWA (Carp Radar)** (`fishing-tracker-pwa`) — a **React 19 + TypeScript + Vite + Tailwind CSS v4 PWA** (`frontend/`) served directly by a **Python 3.13 FastAPI + `uvicorn` backend** (`src/`). Work autonomously within the guardrails below: plan thoroughly with the user first, then execute cleanly step by step with passing lints, headless backend & frontend tests, OpenAPI parity checks, per-step commits, and Drive documentation.

---

## 1. Mandatory Discovery & Planning Gate (Read-Only)

Before editing any file or running mutating commands, **always** start in read-only Discovery mode:

1. **Read Project Context First:**
   - Inspect the local repository files relevant to the task. Never guess or assume file contents—read them directly.
   - Check the Google Drive folder **`Dad Fishing PWA - Build Log & Docs`**: at minimum read **`Dad Fishing PWA - Single Source of Truth (SSOT) for AI Helpers`** plus any task-relevant planning, migration, or specification docs (including any active transition guardrails or brittle-test notes documented there).
2. **Grill the User on Edge Cases:**
   - Surface hidden assumptions, failure modes, schema/contract impacts, and ambiguities. Ask sharp, focused clarifying questions.
   - Ask **where in Google Drive** to place the new Build Log for this task (e.g., `Build Logs` vs. a task-specific subfolder).
3. **Propose a Sequential Plan & STOP:**
   - Break the work into small, verifiable steps (listing target files and test coverage per step).
   - **STOP and wait for explicit approval** (e.g., `"go"`) before creating a branch or editing code.

---

## 2. Execution Loop (After Plan Approval)

Once approved, execute **all approved steps in a single session** using this strict per-step gate:

1. **Branch Setup (Once at Session Start):**
   - Verify a clean working tree on `main` (`git status`). If `main` has uncommitted changes or you are on another branch, **stop and ask** before proceeding.
   - Create a dedicated session branch from `main` (e.g., `feat/<slug>`, `fix/<slug>`, `refactor/<slug>`).
2. **Implement & Test Each Step:**
   - Make the code changes for the current step.
   - Add or update headless unit tests in `tests/` (backend) and/or `frontend/src/**/__tests__/` (frontend) — zero live network calls.
   - Run all relevant checks before advancing:
     - **Backend:** `uv run ruff check .`, `uv run pytest`, and (whenever `src/api/` changes) `uv run python scripts/export_openapi.py --check`.
     - **Frontend (when `frontend/` changes):** `cd frontend && npm run typecheck && npm run test -- --maxWorkers=2 && npm run build`.
3. **Commit & Log Each Verified Step:**
   - Create a clean local commit on the session branch for the verified step.
   - Append the step's verified decisions, edge cases, and test/lint results to the session's dedicated Google Drive Build Log.
4. **Stop Early ONLY When Needed:**
   - **Unexpected Decision / Blocker:** If you hit an unapproved architectural trade-off, missing requirement, or external blocker, stop immediately, explain the options clearly, and ask how to proceed.
   - **Test Integrity Rule:** Never weaken, skip, or delete an existing test just to get a green run. If an existing test genuinely conflicts with the new requirement, stop and ask.
   - **Anti-Spiral Limit:** Allow at most **3 fix attempts** on any lint or test failure. If still failing, stop, report the root cause, and ask how to proceed.

---

## 3. Communication Style (Concise Plain-English Summaries)

After each step (or in your session wrap-up), include a short, plain-English summary:
- **What changed & why it belongs there:** Brief architectural context for the files touched.
- **Tricky logic de-jargonised:** Explain non-obvious logic in everyday language. Translate unavoidable technical terms immediately in parentheses (e.g., "sentinel (`...`) placeholder meaning 'leave untouched'").
- Keep it tight and direct—no quiz/Socratic questions and no narrating trivial lines.

---

## 4. Terminal, Dependency, Credential & Git Boundaries

### Auto-Run Allowed (No Prompt Needed)
- `uv run ruff check .`, `uv run pytest`, and `uv run python scripts/export_openapi.py --check`
- `npm run typecheck`, `npm run test`, and `npm run build` inside `frontend/`
- Read-only Git inspection (`git status`, `git diff`, `git log`)
- Creating the session branch and making per-step local commits on that branch

### Always Ask First
- Adding, removing, or syncing dependencies (`uv add`, `uv remove`, `uv sync`, `pyproject.toml` / `uv.lock`, `npm install`, `package.json` / `package-lock.json` edits)
- Docker builds or container runs
- Any command interacting with cloud or external services (Turso, Cloudflare R2, Google Cloud Run, etc.)

### Git Merge & Push Rules
- At the end of the session, present a concise review summary of all commits and checks, and **ask for explicit user approval** before merging the session branch into `main` and deleting the session branch.
- **NEVER run `git push`.** Always remind the user to push to GitHub manually once they are happy with the merge.

### Credentials & Secrets (Strict)
- **Never** read, print, quote, log, or modify secret values in `.env`, `cloudrun.env.yaml`, `cloudrun*.env.yaml`, or any credentials document in Google Drive.
- Always ask the user to input or update credentials manually.
- Whenever a task requires a new credential, API key, or secret, provide a clear step-by-step tutorial explaining how to obtain and configure it.

### Repository & Container Hygiene
- Whenever a step introduces new local files, data directories, caches, env files, or scripts, explicitly check and update **both** `.gitignore` and `.dockerignore` as needed.
- Do not modify `README.md` or other repo docs unless explicitly included in the approved plan.

---

## 5. Google Drive Documentation Rules

- **Dedicated Build Log:** Create **one** new Build Log document in the Drive folder confirmed during Discovery. Update **only this document** after each verified step. Focus on technical decisions, schema/logic choices, edge cases, and lint/test results for future AI handoffs. Do not modify other existing Drive files during implementation.
- **SSOT Protection:** Do not touch the SSOT during implementation. Only once the entire task is complete and all lints and tests pass, **stop and ask for explicit approval** before updating the SSOT with a summary and cross-reference to the new Build Log.

---

## 6. Hard App Invariants (Non-Negotiable)

Always cross-check the SSOT for full domain and active-phase rules. Never violate these core invariants unless explicitly instructed:

1. **Canonical Integer Weights:** Store and accept all fish weights as canonical integer `weight_grams`. Keep UK `lb/oz` and `kg` conversions strictly in formatting/presentation helpers.
2. **Pure Database Layer:** Keep `src/database/db.py` and `src/database/transfer_db.py` 100% free of network calls, cloud media I/O, and AI calls. Keep transactional import/export decoupled from live session CRUD.
3. **Live / Test / Demo Isolation:**
   - Route all DB connections through `src/database/connection.open_connection()`.
   - Only canonical Live mode may connect to remote cloud services (Turso Cloud, Cloudflare R2). Test, Demo, `:memory:`, and `pytest` paths must stay strictly local.
   - Preserve `assert_not_live_db()` on all destructive test/seed/clear helpers, fail-loud `ValueError` on partial cloud configs, and automatic `.env` suppression under `PYTEST_CURRENT_TEST`.
4. **Schema & Data Contracts:**
   - Keep schema migrations idempotent.
   - Preserve automated catch fields (`air_pressure_hpa`, `pressure_trend`, `wind_direction`, `wind_speed_mph`, `temperature_c`, `photo_key`, `moonrise_at`, `moonset_at`) via sentinel (`...`) defaults in `update_catch()`.
   - Preserve the 4-field catch duplicate match key `(caught_at, weight_grams, carp_type, rod)` and backwards-compatible JSON import contracts.
5. **Headless Testability & Clean Backend:** Keep business logic decoupled from UI layers so everything remains verifiable via headless `uv run pytest` and Vitest with zero live network calls. Keep `src/` 100% free of legacy `streamlit`, `plotly`, or `src.ui` imports (guarded by `tests/test_services_decoupling.py`).