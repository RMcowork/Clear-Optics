# Clear-Optics: weekly renewal list for an optics chain

A prototype for a course assignment. The client, Optica Tzalul, its people and all data are **fictional**.

<div dir="rtl">

**בקצרה:** אב־טיפוס לבקשה 1 של הלקוחה. כל שבוע כל חנות מקבלת רשימה של לקוחות שכדאי לפנות אליהם (בדיקה בת שנתיים או עדשות מגע שנגמרות), עם טיוטת הודעה ומועד מוצע. מנהלת החנות קוראת ומאשרת כל הודעה בטלפון. **שום הודעה לא נשלחת באמת.**

</div>

## Run it

```bash
git clone https://github.com/RMcowork/Clear-Optics.git
cd Clear-Optics
```

Run every command from the repository root.

### With Docker

Needs Docker with Compose (tested with Docker Desktop on macOS).

```bash
docker compose up --build
```

The terminal prints a 6-digit login code for each store. Open <http://127.0.0.1:8000>, choose a store and enter its code. Ctrl+C stops the container.

- The port is published on this computer only. If 8000 is taken: `PORT=8010 docker compose up --build`, then open port 8010 (the printed address still says 8000).
- The database and action log are kept between runs. `docker compose down -v` deletes them.
- Started with `-d`? Read the codes with `docker compose logs app`.
- Tests: `docker compose run --rm app python -m unittest discover -s tests`
- Simulated drafts only: the image has no Claude library or key.

### With Python

Needs Python 3 (tested on 3.13.5 on macOS only).

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python3 -m app.main --as-of 2026-12-29
```

The terminal prints a 6-digit login code for each store. Open <http://127.0.0.1:8000>, choose a store and enter its code. Ctrl+C stops the server.

- `--as-of 2026-12-29` matters: the sample data is dated around that day. Without it the lists change with the real date.
- The database is created in `var/` on first run. For a fresh start add `--db var/another.db`.
- `--port 8001` if 8000 is taken.
- From a phone on the same Wi-Fi: add `--host 0.0.0.0` and browse to the computer's IP address. **There is no HTTPS**, so use this only with the sample data.

### Try this

1. Log in as a store. Each card shows why the customer is listed, their consent date and the exact message.
2. **אישור ושליחה** sends that one message (simulated). There is no "approve all".
3. Open **עריכת המשפט האישי**, type `יש הנחה השבוע` and save: it is refused.
4. **הלקוח ביקש הסרה** records a removal, immediately and for good.
5. Open the action log to see who did what, and when.
6. At the bottom of the list, see how many customers were left out and why.

## Test

```bash
python3 -m unittest discover -s tests -v
python3 evals/run_evals.py
python3 evals/run_evals.py --holdout   # exits 1: see "What does not work"
```

The web tests call the app directly, so no server or port is needed.

Without the screen (standard library only):

```bash
python3 -m app.importer --as-of 2026-12-29
python3 -m app.eligibility --as-of 2026-12-29
python3 -m app.drafting --as-of 2026-12-29 --store S01
```

## Drafts from Claude (optional, costs money)

By default the personal sentence comes from a fixed stand-in: no network, no key, no cost, and the screen says so. To use Claude:

```bash
pip install anthropic
ant auth login   # or set ANTHROPIC_API_KEY, ant CLI: https://platform.claude.com/docs/en/cli-sdks-libraries/cli/quickstart
python3 evals/run_evals.py --generate --real
python3 -m app.main --as-of 2026-12-29 --real --db var/real.db
```

Use a new database (`var/real.db`), because a saved weekly list is not drafted again. The model is `claude-sonnet-5-6`; set `CLEAR_OPTICS_MODEL` to change it. **This path has so far run only against a test stand-in, never against the real service.**

## What works

One request, end to end:

exported CSV files → validation → who is due (rules in code) → a sentence inside a fixed template → checks → the manager approves on a phone → simulated send → action log

- Only customers with recorded consent and no removal request. Consent is checked again at the moment of sending.
- Exam reminders after 24 months, lens reminders around the day supply runs out, limits on how often.
- A 15% control group, so the effect can be measured.
- A suggested exam time from that store's free calendar slots.
- A manager sees only their own store. A second tap does not send twice.
- The model never gets a name, phone, date or prescription. Prescriptions are not even loaded.

The rules are in [qa/business-rules.md](qa/business-rules.md).

## What does not work (yet)

**Not built**
- Request 2 (order status on WhatsApp) and request 3 (frame transfers). Their data is in `data/`; the plan for them is in [docs/rollout-90.md](docs/rollout-90.md).
- A metrics screen for the chain manager.
- Handling customer replies or booking the slot. A removal request is recorded by hand.

**Simulated, not connected**

| System | In the prototype |
|---|---|
| Comax, appointment calendar, lab file | CSV files in a layout we invented |
| WhatsApp | Nothing is sent. Templates are **not approved by Meta** |
| Claude | A stand-in unless you pass `--real` |

**Known limits**
- **The sentence checks are a first filter, not a safety net.** On new sentences they missed 8 of 10 unsafe ones. The manager's approval is the real control.
- Demo login only: printed codes, sessions in memory, no HTTPS.
- A suggested time is not reserved, so lists from different weeks could offer it again.
- Lists and logs are never deleted; the database is not encrypted.
- With `--real` on a database whose list already exists, the old simulated sentences stay but the "simulated" notice disappears.
- The limit of 40 per store is exercised only by tests; the sample lists have 4 to 9.

Details: [docs/security-check.md](docs/security-check.md).

## Assumptions

- Comax and the calendar can export the columns we need, including exam dates and consent. To be confirmed with the client.
- Approval is per message.
- The sample data uses 5 of the chain's 14 stores, matching the assignment's five.
- Messages are in Hebrew only.
- The timing rules (lens window, 90 days between messages, 40 per week, list expiry) are our proposals, marked **[הנחה]** in the rules file.

Open questions for the client are in section 14 of [the specification](docs/spec.md).

## Data

Everything in `data/` is invented: 150 customers, 60 open lab orders, 120 frames with stock in five stores, 30 transfer messages, plus calendar, purchase and consent records. Phone numbers follow `050-000-XXXX`. See [data/README.md](data/README.md). `python3 scripts/generate_data.py` rebuilds the same files.

## Layout

| Path | What |
|---|---|
| `app/` | Import, eligibility, drafting, approval and the web screen |
| `tests/`, `evals/` | Tests and the sentence-check evals |
| `Dockerfile`, `compose.yaml` | Run the demo in a container |
| [docs/spec.md](docs/spec.md) | Specification, Hebrew |
| [docs/rollout-90.md](docs/rollout-90.md) | 90-day plan, Hebrew |
| [docs/demo-script.md](docs/demo-script.md) | Demo video script, Hebrew |
| `docs/plan.md` | Phase 1 analysis and subtasks |
| `docs/checklist.md` | Each requirement and where it is met |
| `PROJECT_STATUS.md` | Handoff notes for the next work session |

## AI tools used

- **Claude Code** in the Claude desktop app, mainly with **Claude Sonnet 5.6**: analysis, documents, sample-data generator, code, tests and reviews.
- **Claude Haiku 5.5**: a few helper calls inside Claude Code.
- Claude Code's web search and page reading (Comax and WhatsApp pricing research) and the Claude API documentation.
- Inside the product: Claude, for one sentence per message (see above).

The author directed the work, approved each step and ran checks.
