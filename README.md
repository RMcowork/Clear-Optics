# Clear-Optics: AI tools for an optics chain

A prototype for a course assignment. The client, Optica Tzalul, its people and all data are **fictional**.

<div dir="rtl">

**בקצרה:** אב־טיפוס לבקשות 1 עד 3 של הלקוחה. כל שבוע כל חנות מקבלת רשימה של לקוחות שכדאי לפנות אליהם (בדיקה בת שנתיים או עדשות מגע שנגמרות), עם טיוטת הודעה ומועד מוצע. מנהלת החנות קוראת ומאשרת כל הודעה בטלפון. **כברירת מחדל שום הודעה לא נשלחת באמת.** אפשר (לא חובה) להגדיר ב‑`.env` מצב בדיקה, שבו הודעה שאושרה נשלחת ב‑WhatsApp לטלפון של הבודק בלבד, או מצב live, שבו נשלחת ללקוח תבנית מאושרת. שני המצבים לא נוסו מול Meta. בנוסף, שיחה מדומה שעונה ללקוח איפה המשקפיים שלו, ומעבירה לאדם כל מה שאינו שאלה ברורה על מצב ההזמנה. ולבקשה 3, צ׳אט פנימי להעברת מסגרות בין סניפים: מסגרת לא זזה בלי שהסניף השולח אישר שהיא על המדף.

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
- Drafts are always simulated in the container. The transfer agent calls Claude (billed) only if `ANTHROPIC_API_KEY` is set in `.env` or your shell.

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

## Order status assistant (request 2, simulated)

A chat page where you play the customer asking where their glasses are. Rules in code, no model, and nothing is sent from this page. Real incoming messages are described under WhatsApp below.

1. Log in as a store and open **מצב הזמנה**.
2. Pick one of the sample phones (order in progress, ready, late, or a phone that is not on the order).
3. Ask `איפה המשקפיים שלי?`. An answer gives the stage, the expected date and the day the lab's file is correct for.
4. Try `יש לי שאלה על המרשם שלי`, or the late sample: the message goes to **פניות לצוות** with a summary, where you mark it done.

It answers only when the message is clearly a status question from the phone on the order. Everything else goes to a person: a delay, a complaint, an eyesight or prescription question (to an optometrist, never answered), an unknown phone or order, an unknown lab stage. An order number sent from another phone reveals nothing. Rules R-36 to R-41; sample questions in [evals/order_questions.json](evals/order_questions.json).

Limits:

- "Clearly a status question" means every word is on a short list. **Many ordinary wordings will go to staff.** That is the safe direction, and how often it happens with real customers is unknown.
- Nobody is notified of a new handoff; staff have to open the page.
- The chat lets a logged-in manager type any phone, so it can show an order of another store. A real channel would take the phone from WhatsApp, not from a form.
- An old lab file is still answered from, with its date. There is no age limit yet.
- Handoffs hold the phone number and the message text, and are never deleted.
- `lab_orders.csv` needs a `last_update` column; without it the whole import stops. A database from an earlier version gets the date at start-up for orders that still match the file.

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
pip install -r requirements.txt
ant auth login   # or set ANTHROPIC_API_KEY, ant CLI: https://platform.claude.com/docs/en/cli-sdks-libraries/cli/quickstart
python3 evals/run_evals.py --generate --real
python3 -m app.main --as-of 2026-12-29 --real --db var/real.db
```

Use a new database (`var/real.db`), because a saved weekly list is not drafted again. The model is `claude-sonnet-5-6`; set `CLEAR_OPTICS_MODEL` to change it. **This path has so far run only against a test stand-in, never against the real service.**

## Frame transfer agent (request 3)

An internal chat for staff. Nothing is sent from it.

1. Log in as a store, open **העברות** and write what you need, for example `צוקית 102 כסף`.
2. The agent asks for what is missing (`54`), then lists the other branches with stock, nearest first.
3. Press a branch to open a task.
4. Log in as that branch: **יש, על המדף** or **אין על המדף**. After "not there", the asking store is offered the next branch.

Rules R-47 to R-53. Stock is `data/inventory.csv`, less open and confirmed tasks.

**Who reads the message.** By default, fixed rules: no network, no cost. With `ANTHROPIC_API_KEY` in `.env` (or your shell), Claude `claude-sonnet-5-6` reads it, **and every message is billed**; the page says which is in use. It gets the message with phone numbers, dates, prescription-like values and known customer names removed, and returns only model, colour and size. **This path has run only against a test stand-in, never against the real service.**

Score on the 30 sample messages:

```bash
python3 evals/run_evals.py --transfers          # fixed rules: 30/30
python3 evals/run_evals.py --transfers --real   # Claude, costs money, not run yet
```

The rules were written after reading those messages, so 30/30 is **not** a measure of how they do on new ones. Numbers written as words (`חמישים וארבע`) are read as digits; an unknown colour or a misspelled brand with no model number gets a question. "Not" is understood only right before the value (`לא כסף`); other phrasings can be read the wrong way round, so the employee checks the frame name on the screen before pressing a branch.

**Voice notes (optional).** Speech is turned into text on your computer with faster-whisper, and the text waits in the box for you to check. Until it is set up, the page says voice is unavailable. The `small` model can misspell brand names, so check the text. It was tried with a computer-made Hebrew voice only, not with people speaking in a store.

With Python:

```bash
pip install -r requirements-voice.txt
python3 -m app.voice --fetch
```

With Docker, put `VOICE=1` in `.env`, then:

```bash
docker compose up --build -d
docker compose exec app python -m app.voice --fetch
docker compose restart app
```

The model is `small` unless `WHISPER_MODEL` says otherwise. Recordings up to 5 MB; they are not kept.

Limits:

- The removal before Claude is pattern matching. A name that is not in the customer file, or a prescription value said without a sign or the word מינוס or פלוס, would still reach it. The page asks staff not to write customer names.
- Anyone with a store's login code can confirm for that store; managers have no separate login.
- The listed stock is inaccurate at colour and size level, which is why the sending branch must confirm.
- A transfer is not tracked after confirmation (shipping, arrival, cancelling).
- A new stock file replaces the deductions of tasks decided before it was written (its file date).
- The chat is kept in memory: it is lost on restart.

## WhatsApp with official Meta credentials (optional)

Put the settings in `.env` and start the app as usual. With no `.env`, or empty values, everything stays simulated. **Nothing here has run with real Meta credentials:** the tests replace the network. Formats follow Meta's Cloud API documentation as read on 2026-12-29.

| `WHATSAPP_MODE` | Who gets an approved message |
|---|---|
| empty or `off` | Nobody. Simulated |
| `test` | Your own phone only, as free text |
| `live` | The customer, as a template Meta approved |

Credentials alone switch nothing on. A missing or badly formed setting stops start-up and is named.

```bash
cp .env.example .env
```

```bash
docker compose up --build
```

With Python (after installing the requirements), `python3 -m app.main --as-of 2026-12-29` reads the same `.env`. Keep secrets only there: git and Docker ignore it.

### Client setup list

1. Meta business portfolio, developer account and an app with the WhatsApp product.
2. **Test first.** In WhatsApp > API Setup, add your phone as a recipient (otherwise error 131030). Set `WHATSAPP_MODE=test`, `WHATSAPP_TOKEN`, `WHATSAPP_PHONE_NUMBER_ID` and `WHATSAPP_TEST_RECIPIENT` (country code, no leading zero). Send any message from your phone to the test number: free text is delivered only within 24 hours of that (error 131047).
3. For live: register the business phone number, add a payment method (templates are billed) and create a permanent system-user token with `whatsapp_business_messaging` and `whatsapp_business_management`.
4. Submit the eight templates exactly as written in [docs/whatsapp-templates.md](docs/whatsapp-templates.md) and wait for approval.
5. Set `WHATSAPP_MODE=live`, `WHATSAPP_BUSINESS_ACCOUNT_ID`, `WHATSAPP_TEMPLATE_GLASSES`, `WHATSAPP_TEMPLATE_LENSES` and `WHATSAPP_TEMPLATE_LANGUAGE`. At start-up the app asks Meta for all eight and stops if one is missing, unapproved or worded differently.
6. Incoming messages (optional): set `WHATSAPP_VERIFY_TOKEN` (any phrase), `WHATSAPP_APP_SECRET` and `WHATSAPP_FALLBACK_STORE` (for example `S01`). Give Meta a public HTTPS address that forwards **only** `/webhook/whatsapp` to port 8000. In the app dashboard, under WhatsApp > Configuration, enter that address and the phrase, and subscribe to `messages`.

**Automatic replies.** With the webhook configured and `WHATSAPP_MODE` test or live, a customer's own message is answered at once, to the number it came from. Test mode answers only `WHATSAPP_TEST_RECIPIENT`; off sends nothing. The app never starts a conversation this way. These are all the texts a customer can get, for the client to read in advance:

```
ההזמנה <מספר>: <שלב>. מועד צפוי: <מועד>. המידע נכון ל-<תאריך הקובץ>.

ההזמנה <מספר> מוכנה לאיסוף. אוספים מ: <סניף>. המידע נכון ל-<תאריך הקובץ>.

העברנו את הפנייה לצוות, ויחזרו אליך.

שאלה על הראייה או על המרשם עוברת לאופטומטריסט. העברנו את הפנייה לצוות, ויחזרו אליך.

מצטערים לשמוע. העברנו את הפנייה לצוות, ויחזרו אליך.

קיבלנו את בקשת ההסרה. העברנו את הפנייה לצוות, ויחזרו אליך.
```

The first two answer a clear status question (one line per open order). The rest acknowledge a case that goes to staff. A case already waiting is not acknowledged again, and reactions get no reply.

### What `.env` cannot solve

- **Template approval.** Meta may reject a template, especially the variable holding the free sentence.
- **Public HTTPS** for the webhook. The app serves plain HTTP on this computer only.
- **Real data.** The app reads CSV exports in our invented layout, and imports them only into an empty database. The Docker image carries the sample files; loading real ones needs work. Never put real exports in this repository.
- **The sample date.** Docker and the commands here fix the date at 2026-12-29. Live mode ignores it and uses today, so the sample data will not give a sensible list. Its fictional numbers are refused.
- **User accounts.** Login is a code per store, printed at start-up. Do not expose the screens to the internet.

### Limits

- **"Sent" means Meta accepted the message, not that it arrived.** Delivery reports are ignored.
- **The lab file is read once, into an empty database.** There is no daily refresh, so automatic answers grow stale. Each gives the file's date. Build the refresh before answering real customers.
- A message that gets no automatic reply (off mode, another phone in test mode) waits in **פניות לצוות**, a status question with a suggested answer. Staff reply from their own WhatsApp.
- A reply that fails is not retried. It is logged, and a status question goes to staff.
- "הסר" is recorded at once.
- A sender whose number WhatsApp hides reaches staff without a phone number.
- In live mode, a send with no answer is not offered again, so that nobody gets it twice. The action log shows it; check whether it arrived.
- In test mode an unanswered send stays pending, and a test send counts as contact in later lists. With Docker the database is shared with the demo; `docker compose down -v` deletes it, with the action log.

## What works

Request 1, end to end:

exported CSV files → validation → who is due (rules in code) → a sentence inside a fixed template → checks → the manager approves on a phone → simulated send (or, if set in `.env`, a real one) → action log

- Only customers with recorded consent and no removal request. Consent is checked again at the moment of sending.
- Exam reminders after 24 months, lens reminders around the day supply runs out, limits on how often.
- A 15% control group, so the effect can be measured.
- A suggested exam time from that store's free calendar slots.
- A manager sees only their own store's list, log and handoffs. A second tap does not send twice.
- The model never gets a name, phone, date or prescription. Prescriptions are not even loaded.

Request 2 runs as a simulated chat and request 3 as an internal chat (see above). The rules are in [qa/business-rules.md](qa/business-rules.md).

## What does not work (yet)

**Not built**
- A WhatsApp connection for request 2 that has been run against Meta, and transfer requests taken from a real WhatsApp group. The plan is in [docs/rollout-90.md](docs/rollout-90.md).
- A metrics screen for the chain manager.
- Reading replies to renewal messages, or booking the slot. A removal request is recorded by hand, except `הסר` typed in the order chat or received by the webhook.

**Simulated, not connected**

| System | In the prototype |
|---|---|
| Comax, appointment calendar, lab file | CSV files in a layout we invented |
| WhatsApp | Nothing is sent unless `.env` says so; test and live modes are built but never run against Meta. Templates are **not approved by Meta** |
| Claude | Drafts: a stand-in unless you pass `--real`. Transfers: fixed rules unless a key is set |

**Known limits**
- **The sentence checks are a first filter, not a safety net.** On new sentences they missed 8 of 10 unsafe ones. The manager's approval is the real control.
- Demo login only: printed codes, sessions in memory, no HTTPS.
- The webhook has not been through a security review ([docs/security-check.md](docs/security-check.md) predates it).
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
| `app/` | Import, eligibility, drafting, approval, order status, transfers and the web screens |
| `tests/`, `evals/` | Tests and the sentence-check evals |
| `Dockerfile`, `compose.yaml` | Run the demo in a container |
| `.env.example`, [docs/whatsapp-templates.md](docs/whatsapp-templates.md) | WhatsApp settings and the templates to submit |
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
- Inside the product: Claude, for one sentence per message and, with a key, for reading transfer requests (see above).
- Inside the product, optional: a Whisper speech model through faster-whisper.

The author directed the work, approved each step and ran checks.
