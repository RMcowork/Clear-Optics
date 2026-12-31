# Project status

Updated 2026-12-30. Submission deadline: not yet given (72 hours from receipt).

## Stack and architecture
Python, FastAPI, SQLite, server-rendered Hebrew HTML, unittest. Claude Sonnet 5.6 for one sentence per draft, with a fake adapter. Details: `docs/plan.md` section 4.

## Completed
- Phase 1 analysis and plan: `docs/plan.md`
- Specification in Hebrew: `docs/spec.md` (draft 0.1 then; 1.0 since subtask 8)
- Business rules R-01 to R-64: `qa/business-rules.md`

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
- WhatsApp with official credentials (owner's request, 2026-12-29, R-35, R-42 to R-46): settings in `.env` only, read by `docker compose up --build` and by Python; `WHATSAPP_MODE` off (default), test or live (approved templates, checked with Meta at start-up, `docs/whatsapp-templates.md`); webhook at `/webhook/whatsapp`, off unless configured. `compose.whatsapp.yaml` and `--whatsapp-test` are gone. A customer's own message is answered automatically with the fixed texts listed in README (R-46; test mode: test phone only; off: nothing). Basis: the assignment requires approval for proactive outreach only, and request 2 answers on WhatsApp; `CLAUDE.md` has since been worded to allow the fixed-text replies (R-46). The lab file is not refreshed after the first import. **Never run with real Meta credentials**; templates not submitted. Checked 2026-12-29 in a throwaway Docker copy with made-up values: empty settings give the simulated app and no webhook; test mode plus webhook verified the challenge, a signed message made one handoff (the repeat none), a bad signature got 403; incomplete live settings and a refused token (HTTP 401, code 190) stopped start-up. The automatic replies were added after that check and were not run in Docker. 182 tests pass on the Mac. An earlier Docker check of test mode reached Meta with a made-up token (HTTP 401, code 190). `docs/security-check.md` predates this.
- Request 2 back end (owner's request, 2026-12-29, R-36 to R-41): `app/orders.py`, routes `/chat` and `/handoffs` in `app/main.py`, table `handoffs`, column `lab_orders.last_update` (added to older databases at start-up), `tests/test_orders.py`, `evals/order_questions.json`. Rules only, simulated chat. 147 tests pass on the Mac and in a throwaway Docker copy, where login, chat, handoff and mark-done were tried over HTTP (not in a browser). `.dockerignore` now lets `.env.example` into the image, which a test needs. Open: no age limit on an old lab file; handoffs are never deleted; `docs/demo-script.md` covered request 1 only then (now all three).
- Request 2 front end (2026-12-29): `chat.html`, `handoffs.html`, `_nav.html` (tabs on the three screens), styles, five tests in `tests/test_web.py`. 147 tests pass on the Mac. Checked in a temporary Docker copy in the built-in browser at 375px and 1280px: complaint, status answer, staff list; "handled" button covered by tests only. Not on a real phone.
- WhatsApp mode wording, front end (2026-12-29): in `live` mode the list page shows a header badge, a red warning and a red "approve and send to the customer" button; staff-cases and chat notices reworded. 174 tests pass on the Mac. Live screens checked at 375px and 1280px in a temporary Docker copy with a fake sender; nothing reached Meta. Open: one tap sends, with no second confirmation; a staff case does not show whether it came from a customer or the sample chat.
- Design pass, front end (owner's request, 2026-12-29): glasses mark and a weekly progress bar in the header, handled cards fold their message, action log grouped by day with Hebrew names, tap-to-call on staff cases, stronger focus ring and no faded cards. 183 tests pass on the Mac. List, login and log checked at 375px; staff cases and chat later at 1280px and 320px, in temporary Docker copies.
- Request 3, transfer agent back end (owner's request "build text and whisper voice also", 2026-12-29, R-47 to R-53): `app/transfers.py`, `app/voice.py`, `app/settings.py`, routes `/transfers...` in `app/main.py`, tables `inventory` (filled into older databases at start-up) and `transfers`, `tests/test_transfers.py`, `evals/run_evals.py --transfers`. Claude (`claude-sonnet-5-6`) only if `ANTHROPIC_API_KEY` is set, else fixed rules. Voice: the owner installed faster-whisper and `small`; every recording failed because av 19 rejects an argument faster-whisper 1.2.1 passes, so `requirements-voice.txt` now pins `av<19` (the front-end session saw av 18.1.1 transcribe a computer-made Hebrew voice; rerun after the pin on 2026-12-30, see the mic line below) and number words are read as digits. Rules score 30/30 on the sample messages, which were read before writing them, so not a held-out score. 223 tests pass on the Mac (221 earlier in a throwaway Docker copy), where the flow was tried over HTTP and the SDK's request was checked against a local stand-in. The page was not checked in a browser by the back-end session. `docs/security-check.md` predates this.
- Request 3, transfer agent front end (2026-12-29): `transfers.html` (internal chat, voice-note upload, branch choice, tasks in both directions) and a fourth tab; two tests in `tests/test_web.py`. 221 tests pass on the Mac. Checked in the browser in a temporary Docker copy with a **fake transcriber** and rules mode: request, pick, task, the sending branch's "not there", next-branch offer and transcript prefill at 375px; layout at 1280px and 320px. Not checked: real Whisper, Claude mode, "on the shelf" in the browser (covered by tests), a real phone's file picker or recorder, opening the WhatsApp link.
- Admin area, back end (owner's request "Start, all four", 2026-12-30, R-54 to R-62): roles admin, manager, seller with personal 8-digit codes (`app/users.py`, table `users`, `python -m app.users --new-admin-code`), server-side role check on every route; `/admin` overview and stock, user and shop management, upload of the nine CSVs (`app/admin.py`, tables `shop_edits`, `last_import`); `tests/test_admin.py`. The per-run shop codes are gone: an existing database prints a new admin code on its next start. Both rule evals pass; 248 tests passed in a throwaway Docker copy (removed), where admin recovery, user creation, shop add, upload, role limits, disable and restart were tried over HTTP (not in a browser). Not committed, not security-reviewed. The upload takes all nine files, or `lab_orders.csv` alone (added at the owner's request, 2026-12-30; tests only, not run in Docker).
- Admin area, front end (2026-12-30): five `admin_*.html` screens, tabs per level and a signed-in line with sign-out in `_nav.html`, 8-digit code and management option in `login.html`, no confirm/missing buttons for a seller; five tests in `tests/test_web.py`. 253 tests pass on the Mac. Checked in a temporary Docker copy with made-up accounts: all five screens and the seller view at 375px, four at 1280px, three at 320px; adding a user and signing in with the shown code. Not checked in the browser: a real file upload, adding or editing a shop, disabling a user.
- Wording and time choice, front end (2026-12-30): the card's edit section (now "עריכת ההודעה") has the sentence, a wording choice and a suggested time; one test in `tests/test_web.py`. 273 tests pass on the Mac. Checked at 375px in a temporary Docker copy: saving the short wording with no time changed the preview.
- Mic button in the transfer chat, front end (owner's request, 2026-12-30): **hold to record, release to send** (a short tap starts and the next tap sends; drag away or ביטול cancels; 60 seconds at most). `static/record.js` posts the clip to `/transfers/voice` and, after the reload, sends the transcript to the agent without waiting for a check (owner's choice); an uploaded file still waits in the box. Sending only searches; a transfer is still requested by a button. 300 tests pass on the Mac (the script's ones need node). Tried in the built-in browser with a **synthetic audio stream** and a test transcriber: held (simulated pointer events), tapped twice and dragged away. Not tried: a real microphone, real Whisper on a browser recording, a phone or Safari (mp4).
- Mic button, back end (2026-12-30): CSP now has `script-src 'self'` (no inline, no other sites, no `connect-src`) plus `Permissions-Policy: microphone=(self)`; `tests/test_headers.py`. Transcript limit raised from 500 to 1200 characters (a one-minute clip was cut silently), and a cut is now said on screen. Tried with the real `small` model in a throwaway Docker copy: webm/opus, mp4/AAC and mp4/opus recorded by Chromium's MediaRecorder from a computer-made Hebrew voice, and a fragmented mp4 made with `av` as a stand-in for Safari, all decoded. 8 s took 3-5 s; 63 s took 18-27 s on 8 CPUs, about 1 MB against the 5 MB limit. A clip of one sentence repeated eight times took 90-100 s and one of them came out as nonsense. Not tried: a real microphone, a person's voice, real Safari or a phone. Later that day the front end began sending mic recordings unchecked (owner's choice), so `transfers.scrub` was extended: comma-separated or "מאות" phone numbers, digits read one by one, month-name dates and years, צילינדר/ציר/ספרה values, "מינוס חצי", "2 וחצי". Tested on typed transcript-like strings, not on recordings; 302 tests pass. A name outside the customer file, or a bare number, still reaches Claude.
- Docker times (reported by the front-end session, 2026-12-30): the image sets `TZ=Asia/Jerusalem`; records saved before that stay in UTC.
- One banner on every screen (owner's request, 2026-12-30): logo, signed-in name and sign-out, screen title (`base.html`), then the level's tabs; managers and the admin now have a log tab; signed-in screens share one width. Edited the front end's templates, styles and two expectations in `tests/test_web.py`. Checked in the built-in browser at 320, 375 and 1280px; not on a real phone, seller screens by tests only.
- The manager picks a wording (2-3 fixed texts per reason) and any free time or none (R-63, R-64; `app/templates.py`, `app/review.py`, `tests/test_choices.py`), saved by the existing edit action; older databases get a `wording` column on start. Live mode offers an extra wording only if its `WHATSAPP_TEMPLATE_*` name is set. 2026-12-30: 272 tests pass on the Mac; not tried in Docker, against Meta, or by me in a browser.
- The transfer agent answers "which models / colours / sizes are there" from the catalog, without a model call, and says when a message added nothing (owner's report, 2026-12-30). 280 tests and the 30 transfer messages pass on the Mac; not tried in Docker.
- With a key, the transfer chat is now a free-text Claude agent (owner's request, 2026-12-30): `app/agent.py`, read-only tools, buttons still open tasks; rules remain as fallback and replace the old one-shot parser. 289 tests and the 30 messages (rules) pass on the Mac. Real service, same day, owner's yes and key, Docker copy (since removed): 5 messages, 10 calls, about $0.05; tools used correctly and stock figures matched. `--transfers --real` not run.
- Real drafts from Docker (2026-12-30, after the assignment gap check): `CLEAR_OPTICS_REAL_DRAFTS=1` in `.env` switches them on (off by default, billed); the list screen now says who wrote the saved sentences; drafting prompt asks for singular address, no store name, no emoji. README lists the libraries and tools used. 304 tests pass on the Mac.
- Review fixes (2026-12-30, owner's yes): with Python too, the key, `CLEAR_OPTICS_MODEL`, `CLEAR_OPTICS_REAL_DRAFTS` and `WHISPER_MODEL` are read from `.env` by the app, `app.drafting`, `evals/run_evals.py --real` and `app.voice --fetch` (environment wins; `--env-file` to point elsewhere). Compose forwards `CLEAR_OPTICS_MODEL`; empty means the default. `tests/test_admin.py` skips what needs FastAPI. 312 tests pass with the packages; 80 skipped and none fail without. No real Claude call was made. Not committed.
- Demo video (owner's rule, 2026-12-31): the script and preparations stay local; only the final video is published, on Google Drive (owner's request; the repo copy was removed): https://drive.google.com/file/d/1Bt2wmj30277eHxzEPchLtFnGkAVBtHOP/view?usp=sharing (1:48, recorded 2026-12-31 with Claude on in a throwaway copy).
- CI (2026-12-31, owner's request): `.github/workflows/tests.yml` runs the tests and the sentence-check evals on each push and pull request (Python 3.13, Linux, no key, no deployment). The same test steps passed in a local Linux container (312 tests, 6 skipped there).

## Current and next
- Current: the 8 planned subtasks, requests 2 and 3, WhatsApp test/live modes, voice notes, user levels and the admin area, renewal wording and time choices, and the free-text Claude transfer chat are built (tried once against the real API). Pushed as commit 360fb42 on 2026-12-30 (84 files); a fresh anonymous clone passed 289 tests. Documents updated to match (spec 1.3, demo script, checklist). The mic button (below) was added after that push and is **not committed**; the documents describe it; 302 tests pass on the Mac with Python 3.13. Newcomer check on 2026-12-30: a fresh clone of ad4490b passed with Python 3.13 and Docker (voice transcribed a computer-made clip); README now asks for Python 3.12+ (304 tests pass on 3.12). Windows and Linux not tried. Later the same day: `.env` is read for drafting and model settings outside Docker, `CLEAR_OPTICS_MODEL` reaches Compose, admin tests skip without the web packages (312 tests); README and spec 1.6 list per request why it falls short and how to close it. 2026-12-31 documents: spec 1.7 and rollout 1.2 (₪400/hour pricing, per-request calculation, targets for requests 2 and 3, plan to day 180, charts in `docs/img/`, drawn by `docs/img/make_charts.py`).
- Documents checked against the code on 2026-12-30 (owner's request): spec 1.5, rollout 1.1, demo script, README, checklist, security check, rules. Checked by running: tests, both sentence evals (42/42, holdout 6/14), the 30 transfer messages (rules), and the demo script's customer names and counts. `docs/plan.md` is left as the Phase 1 record. Pushed with the mic work as commit 02b7e22 (2026-12-30); a fresh anonymous clone passed 304 tests.
- First push 2026-12-29 (commit author: GitHub no-reply address). A fresh clone passed 107 tests then.
- Open for the owner: submit; verify real Claude drafting; try a real voice note; AI tools used outside Claude Code.
- Not built, proposed in spec §10 as a pre-pilot step: second Claude check of each sentence.
- Verified 2026-12-29: API data not used for training without permission, and Claude models take text and images, not audio (platform.claude.com docs). Still unverified: WhatsApp rates (third party), Meta template variables, legal points (course material and a lawyer), price proposal assumptions.

## Notes for later subtasks
- Sources: the assignment PDF alone defines what to deliver. Course files are a guide to good practice and to the spec's structure; do not copy their examples or templates into documents.
- Claude tests use a stand-in client. Real runs, both 2026-12-30: transfer chat (5 messages) and drafting (`--generate --real` 24/24, then 16/16 drafts for S01 and S02 after the prompt asked for singular address and no store name; about $0.05 for the 16). Too few to say how often a sentence is unsuitable. The owner added a key to `.env` for the Docker app (billed per transfer message); real drafts in Docker need `CLEAR_OPTICS_REAL_DRAFTS=1` there too.
- It uses server-side refusal fallbacks (`fallbacks="default"`); model from `CLEAR_OPTICS_MODEL`, default `claude-sonnet-5-6`.
- Source tables are replaced on each import; all other tables are kept (no foreign key to customers).
- Not imported: `transfer_messages.csv` (used by the transfer eval and tests), prescription columns (R-29).
- Sample data gives 4 to 9 customers per store, so the cap of 40 is only exercised by tests.

## Known limitations
Listed in `README.md`, "What does not work".

## Decisions and assumptions
See `docs/plan.md` section 2. No name, date, exam or prescription data goes to the model.

## Commands to run and test
Python 3.10+ (tested on 3.13.5). The screen needs `pip install -r requirements.txt`; the rest is standard library.

    python3 scripts/generate_data.py
    python3 -m app.importer --as-of 2026-12-29
    python3 -m app.eligibility --as-of 2026-12-29
    python3 -m app.drafting --as-of 2026-12-29 --store S01          # add --real to call Claude
    python3 -m app.main --as-of 2026-12-29                             # the app, port 8000; first start prints the admin code
    python3 -m app.users --new-admin-code                            # lost admin code
    # WhatsApp: fill .env (see .env.example); app.main and docker compose both read it
    python3 -m unittest discover -s tests -v
    python3 evals/run_evals.py            # add --holdout for the untuned set

Run from the repo root. The database and `rejects.csv` go to `var/` (ignored by git).

Data dates are relative to 2026-12-29 (`AS_OF`); eligibility code must take it as a parameter.
Tests use `unittest`; `test_web.py` calls the app directly (no server, no extra package).
In Claude Code, the sandbox blocks opening a port, and macOS blocks the preview server from Documents.

## Known issues and remaining deliverables
- To verify: WhatsApp rates on Meta's own pages; privacy level with a lawyer.
- Remaining: submission.

## Comax research (2026-12-29, third-party pages only, unverified)
For integration after the pilot. The prototype and spec use exported CSV files.
- Web services (SOAP, XML) under `ws.comax.co.il/Comax_WebServices/`; login ID and password issued by the Comax administrator, often sent in the query string (use POST).
- Described: items, stock per store, price lists, customers. Not described: marketing consent, purchase history, color and size, exam or prescription data, CSV/Excel export, cost, rate limits.
- Ask the client: which of exam date, prescription, consent and purchase history live in Comax; can they be exported; is web-service access enabled.
- Sources: https://docs.fruxon.com/guides/integrations/comax/ and https://alma-ai.co.il/he/blog/comax-api-integration-guide

## Repo
https://github.com/RMcowork/Clear-Optics.git (public). `main` tracks `origin/main`.
Local setup: `.git` was initialized without sample hooks because the sandbox blocks them.

- PDFs (2026-12-31): `docs/pdf/spec.pdf` and `docs/pdf/rollout-90.pdf`, printed from spec 1.7 and rollout 1.2. They do not update by themselves: rebuild them after editing either document.
