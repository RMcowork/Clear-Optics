# Project status

Updated 2026-12-29. Submission deadline: not yet given (72 hours from receipt).

## Stack and architecture
Python, FastAPI, SQLite, server-rendered Hebrew HTML, unittest. Claude Sonnet 5.6 for one sentence per draft, with a fake adapter. Details: `docs/plan.md` section 4.

## Completed
- Phase 1 analysis and plan: `docs/plan.md`
- Specification in Hebrew: `docs/spec.md` (draft 0.1 then; 1.0 since subtask 8)
- Business rules R-01 to R-34: `qa/business-rules.md`

- Plan approved by the owner: renewal list is the prototype.
- Subtask 1, synthetic data: `scripts/generate_data.py`, `data/` (see `data/README.md`), `tests/test_data.py`, `tests/fixtures/customers_bad_rows.csv`.

- Subtask 2, import and validation: `app/db.py`, `app/importer.py`, `tests/test_import.py`.

- Subtask 3, selection: `app/eligibility.py` (`build_weekly_lists`), `app/slots.py`, `tests/test_eligibility.py`.

- Subtask 4, messages: `app/templates.py`, `app/drafting.py` (`draft_lists`, `check_sentence`), `tests/test_drafting.py`; tables `draft_attempts`, `drafts`.

- Subtask 5, manager screen: `app/review.py` (decisions, audit log), `app/main.py` (FastAPI), `app/web/`, `tests/test_review.py`, `tests/test_web.py`; tables `weekly_lists`, `list_items`, `audit_log`. Checked in a browser at 375px: login, approve, refused edit, log.

- Subtask 6, evals and security check: `evals/`, `docs/security-check.md`, `tests/test_security.py`, `requirements.txt`; rules R-32 to R-34.

- Subtask 7, `README.md` and `docs/checklist.md`; a test checks their links and cited tests. README commands run on a clean copy with the existing interpreter. Not tried: `git clone`, a new virtualenv with `pip install`, Windows or Linux.

- Subtask 8, `docs/spec.md` 1.0, `docs/rollout-90.md`, `docs/demo-script.md` (Hebrew); checklist and README updated. Demo steps dry-run through the web app on a temporary database.

- Docker (requested 2026-12-29): `Dockerfile`, `compose.yaml`, `.dockerignore`, `tests/test_docker.py`. Built and run on Docker Desktop: login, approve, database kept after restart, 103 tests passed in the container. Not tried: Linux or Windows hosts, `--real` in Docker.

- Store names now read "אופטיקה צלול, סניף <city>" (owner's request, 2026-12-29); login page shows the business name; screen says סניף. Documents still say חנות. 104 tests pass; a container built before this needs `docker compose down -v` and `up --build`.

- Responsive layout (owner's request, 2026-12-29): one column on phones; 2 columns from 900px, 3 from 1200px; narrow login and log pages. Checked in the built-in browser at 320, 375, 1024 and 1280px; not on a real phone.

- List grouped by category with counts, contact lenses first (owner's request, 2026-12-29).

- Optical-shop colors (owner's request, 2026-12-29): navy header band with a brass line on all three pages, lens-blue buttons and message preview; a test checks text contrast. 106 tests pass. Checked in the built-in browser (375px and 1280px), not on a real phone.

- `/graphify` knowledge graph built in `graphify-out/` (ignored by git and Docker; it holds local paths).

- `ensure_list` computes the weekly list once, so left-out counts match the cards even if a removal arrives during drafting (owner's request, 2026-12-29). 107 tests pass on the Mac; not rerun in Docker.

## Current and next
- Current: all 8 planned subtasks are done, waiting for the owner.
- Pushed to GitHub on 2026-12-29 (commit author: GitHub no-reply address). A fresh clone passed 107 tests.
- Open for the owner: record the video; submit; run real Claude; AI tools used outside Claude Code.
- Not built, proposed in spec §10 as a pre-pilot step: second Claude check of each sentence.
- Verified 2026-12-29: API data not used for training without permission, and Claude models take text and images, not audio (platform.claude.com docs). Still unverified: WhatsApp rates (third party), Meta template variables, legal points (course material and a lawyer), price proposal assumptions.

## Notes for later subtasks
- Sources: the assignment PDF alone defines what to deliver. Course files are a guide to good practice and to the spec's structure; do not copy their examples or templates into documents.
- The real Claude adapter has only run against a stand-in client: the `anthropic` package is not installed and there is no sign-in. Run it for real: `python3 evals/run_evals.py --generate --real`.
- It uses server-side refusal fallbacks (`fallbacks="default"`); model from `CLEAR_OPTICS_MODEL`, default `claude-sonnet-5-6`.
- Source tables are replaced on each import; all other tables are kept (no foreign key to customers).
- Not imported, not needed for renewals: `inventory.csv`, `transfer_messages.csv`, prescription columns (R-29).
- Sample data gives 4 to 9 customers per store, so the cap of 40 is only exercised by tests.

## Known limitations
Listed in `README.md`, "What does not work". One is a code fix if wanted: with `--real` on an existing list, simulated sentences stay and the "simulated" notice disappears (`app/main.py`, `simulated_model`).

## Decisions and assumptions
See `docs/plan.md` section 2. No name, date, exam or prescription data goes to the model.

## Commands to run and test
Python 3.10+ (tested on 3.13.5). The screen needs `pip install -r requirements.txt`; the rest is standard library.

    python3 scripts/generate_data.py
    python3 -m app.importer --as-of 2026-12-29
    python3 -m app.eligibility --as-of 2026-12-29
    python3 -m app.drafting --as-of 2026-12-29 --store S01          # add --real to call Claude
    python3 -m app.main --as-of 2026-12-29                             # manager screen, port 8000
    python3 -m unittest discover -s tests -v
    python3 evals/run_evals.py            # add --holdout for the untuned set

Run from the repo root. The database and `rejects.csv` go to `var/` (ignored by git).

Data dates are relative to 2026-12-29 (`AS_OF`); eligibility code must take it as a parameter.
Tests use `unittest`; `test_web.py` calls the app directly (no server, no extra package).
In Claude Code, the sandbox blocks opening a port, and macOS blocks the preview server from Documents.

## Known issues and remaining deliverables
- To verify: WhatsApp rates and template-variable limits on Meta's own pages; privacy level with a lawyer.
- Remaining: video (owner), push, submission.

## Comax research (2026-12-29, third-party pages only, unverified)
For integration after the pilot. The prototype and spec use exported CSV files.
- Web services (SOAP, XML) under `ws.comax.co.il/Comax_WebServices/`; login ID and password issued by the Comax administrator, often sent in the query string (use POST).
- Described: items, stock per store, price lists, customers. Not described: marketing consent, purchase history, color and size, exam or prescription data, CSV/Excel export, cost, rate limits.
- Ask the client: which of exam date, prescription, consent and purchase history live in Comax; can they be exported; is web-service access enabled.
- Sources: https://docs.fruxon.com/guides/integrations/comax/ and https://alma-ai.co.il/he/blog/comax-api-integration-guide

## Repo
https://github.com/RMcowork/Clear-Optics.git (public). `main` tracks `origin/main`.
Local setup: `.git` was initialized without sample hooks because the sandbox blocks them.
