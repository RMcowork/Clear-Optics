# Clear-Optics: AI tools for an optics chain

A prototype for a course assignment. The client, Optica Tzalul, its people and all data are **fictional**.

**[Demo video](https://drive.google.com/file/d/1Bt2wmj30277eHxzEPchLtFnGkAVBtHOP/view?usp=sharing)** (1:48, Hebrew, computer voice): the weekly renewal list and the frame transfer agent.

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

The first start prints the admin's code, once. Open <http://127.0.0.1:8000> and sign in as in [Users and chain management](#users-and-chain-management). Ctrl+C stops the container.

- The port is published on this computer only. If 8000 is taken: `PORT=8010 docker compose up --build`, then open port 8010 (the printed address still says 8000).
- Times on screen are Israel time. Entries saved by an earlier build stay in UTC, 2 or 3 hours behind.
- The database and action log are kept between runs. `docker compose down -v` deletes them.
- Started with `-d`? Read the admin code with `docker compose logs app`.
- Tests: `docker compose run --rm app python -m unittest discover -s tests`
- Drafts are simulated unless `CLEAR_OPTICS_REAL_DRAFTS=1` (see [Drafts from Claude](#drafts-from-claude-optional-costs-money)). The transfer agent calls Claude (billed) only if `ANTHROPIC_API_KEY` is set in `.env` or your shell.

### With Python

Needs Python 3.12 or newer (tested on 3.12 and 3.13, on macOS only). The `python3` that comes with Apple's developer tools is 3.9 and fails at `pip install`: check `python3 --version` first, and if it is older, create the environment with a newer one, for example `python3.13 -m venv .venv`, or use Docker.

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python3 -m app.main --as-of 2026-12-29
```

The first start prints the admin's code, once. Open <http://127.0.0.1:8000> and sign in as below. Ctrl+C stops the server.

- `--as-of 2026-12-29` matters: the sample data is dated around that day. Without it the lists change with the real date.
- The database is created in `var/` on first run. For a fresh start add `--db var/another.db`.
- `--port 8001` if 8000 is taken.
- From a phone on the same Wi-Fi: add `--host 0.0.0.0` and browse to the computer's IP address. **There is no HTTPS**, so use this only with the sample data.

## Users and chain management

Everyone signs in with a shop (or **הנהלת הרשת**) and a personal 8-digit code.

| Level | Shops | Can |
|---|---|---|
| הנהלת הרשת (admin) | All | Status of every shop, stock search, users, shops, data upload, log of admin actions. Approves nothing and sees no customer names |
| מנהלת סניף (manager) | Own | Renewal list, order chat, transfers including "on the shelf", staff cases, log |
| מוכרת (seller) | Own | Order chat, transfer requests, staff cases |

1. Choose **הנהלת הרשת** and enter the code printed at the first start.
2. In **משתמשים** add a manager for a shop. The code is shown once: copy it.
3. Sign out, choose that shop and enter the code.

Codes are stored only as hashes and survive restarts. A new code or a disabled user is signed out at once. The admin code is lost:

```bash
docker compose exec app python -m app.users --new-admin-code
```

With Python: `python3 -m app.users --new-admin-code`.

**Data upload (נתונים).** Upload the nine exported files together, with the names in [data/README.md](data/README.md), or the daily `lab_orders.csv` on its own, up to 20 MB. All or nothing; the uploaded copies are deleted; removal requests are only ever added. This reads files: **there is no live connection to Comax**.

- The lab file on its own replaces only the orders. It is refused if it has no usable row or is older than the loaded one. No other file is accepted on its own.
- An uploaded file does not say when it was exported: a transfer confirmed between the export and the upload is taken to be in the stock figures already.
- A shop added or edited on the screen wins over later exports. Shops cannot be deleted.

### Try this

1. Sign in as a shop's manager. Each card shows why the customer is listed, their consent date and the exact message.
2. **אישור ושליחה** sends that one message (simulated). There is no "approve all".
3. Open **עריכת ההודעה**, type `יש הנחה השבוע` and save: it is refused. There you can also pick another of the fixed wordings, another free time from the shop's calendar, or no time.
4. **הלקוח ביקש הסרה** records a removal, immediately and for good.
5. Open the action log to see who did what, and when.
6. At the bottom of the list, see how many customers were left out and why.

## Order status assistant (request 2, simulated)

A chat page where you play the customer asking where their glasses are. Rules in code, no model, and nothing is sent from this page. Real incoming messages are described under WhatsApp below.

1. Sign in as a manager or seller and open **מצב הזמנה**.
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

Use a new database (`var/real.db`), because a saved weekly list is not drafted again. The model is `claude-sonnet-5-6`; set `CLEAR_OPTICS_MODEL` to change it.

`ANTHROPIC_API_KEY`, `CLEAR_OPTICS_MODEL` and `CLEAR_OPTICS_REAL_DRAFTS` can be set in `.env` or in your shell (the shell wins), with Python as with Docker. So with `CLEAR_OPTICS_REAL_DRAFTS=1` in `.env`, `python3 -m app.main` drafts with Claude, and bills, even without `--real`.

With Docker, set `ANTHROPIC_API_KEY` and `CLEAR_OPTICS_REAL_DRAFTS=1` in `.env`, then `docker compose up --build -d`. Lists already opened keep their sentences: delete the database first (`docker compose exec app sh -c 'rm -f var/clear_optics.db*'`, then `docker compose restart app`; this also deletes users and the log).

**Tried against the real service once** (2026-12-30): 24 of 24 sample sentences passed the checks. Reading them showed plural address and a repeated branch name, so the instruction to the model was changed; then 16 of 16 drafts for two branches passed, in the singular, about 5 US cents. That is not a measure of how often it writes something unsuitable.

## Frame transfer agent (request 3)

An internal chat for staff. Nothing is sent from it.

1. Log in as a store, open **העברות** and write what you need, for example `צוקית 102 כסף`.
2. The agent asks for what is missing (`54`), then lists the other branches with stock, nearest first.
3. Press a branch to open a task. You can also ask which there are (`איזה דגמים יש?`, or colours, or sizes): the catalog's answer is listed, without any model.
4. Log in as that branch: **יש, על המדף** or **אין על המדף**. After "not there", the asking store is offered the next branch.

Rules R-47 to R-53. Stock is `data/inventory.csv`, less open and confirmed tasks.

**Who answers.** With `ANTHROPIC_API_KEY` in `.env` (or your shell), the chat is a free conversation with Claude `claude-sonnet-5-6`: write anything about frames, stock or your requests (`יש משהו כסוף ועדין במידה 52?`, `מה קורה עם הבקשה שלנו?`). It looks things up with read-only tools and puts buttons under its answer; only your press opens a request. **Every message is billed**, usually as a few calls, up to 300 calls a day. It gets your messages with phone numbers, dates, prescription-like values and known customer names removed, plus catalog, stock counts and branch names. Its wording is not checked by code. **Tried against the real service once** (2026-12-30, 5 messages in a Docker container): about 1 US cent and 1-5 seconds a message; stock figures matched the data, a lens question was referred to the optometrist, and it did not claim to open a request. Five messages are a smoke test, not a measure of accuracy.

Without a key, or when Claude cannot answer, fixed rules read the message: no network, no cost. The page says which is in use.

Score on the 30 sample messages:

```bash
python3 evals/run_evals.py --transfers          # fixed rules: 30/30
python3 evals/run_evals.py --transfers --real   # Claude, scores the buttons only; costs money, not run yet
```

The fixed rules were written after reading those messages, so 30/30 is **not** a measure of how they do on new ones. Numbers written as words (`חמישים וארבע`) are read as digits; an unknown colour or a misspelled brand with no model number gets a question. "Not" is understood only right before the value (`לא כסף`); other phrasings can be read the wrong way round, so the employee checks the frame name on the screen before pressing a branch.

**Voice notes (optional).** Press the microphone to record up to 60 seconds (or upload a file). The speech is turned into text on your computer with faster-whisper. **A microphone recording is sent to the agent as soon as you finish, without a check**; an uploaded file waits in the box for you to check. A one-minute note can take about half a minute. The microphone works only on `127.0.0.1`/`localhost` or over HTTPS. Until it is set up, the page says voice is unavailable. The `small` model can misspell brand names, so read what was understood. It was tried with a computer-made Hebrew voice only, not with people speaking in a store.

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

The model is `small` unless `WHISPER_MODEL` (in `.env` or your shell) says otherwise. Recordings up to 5 MB; they are not kept.

Limits:

- The removal before Claude is pattern matching. A name that is not in the customer file, or a prescription value given as a bare number without a sign, a word such as מינוס or צילינדר, or a fraction, would still reach it. A microphone recording is sent without anyone reading it first, so this is the only filter for what is said aloud, and a name the speech model spells differently gets past it. The page asks staff not to write or say customer names.
- Only a manager of the sending branch can confirm; a seller cannot.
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
4. Submit the eight templates of the standard wording exactly as written in [docs/whatsapp-templates.md](docs/whatsapp-templates.md) and wait for approval. Each further wording you want the manager to be able to pick needs four more.
5. Set `WHATSAPP_MODE=live`, `WHATSAPP_BUSINESS_ACCOUNT_ID`, `WHATSAPP_TEMPLATE_GLASSES`, `WHATSAPP_TEMPLATE_LENSES` and `WHATSAPP_TEMPLATE_LANGUAGE`. For a further wording also set its name (`WHATSAPP_TEMPLATE_GLASSES_SHORT`, `_GLASSES_WARM`, `_LENSES_SHORT`, `_LENSES_ORDER`); without it that wording is not offered. At start-up the app asks Meta for every configured template and stops if one is missing, unapproved or worded differently.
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
- **Real data.** The app reads CSV exports in our invented layout: the sample files into an empty database, later ones through the admin's upload screen. Real Comax exports need their layout mapped first. Never put real exports in this repository.
- **The sample date.** Docker and the commands here fix the date at 2026-12-29. Live mode ignores it and uses today, so the sample data will not give a sensible list. Its fictional numbers are refused.
- **HTTPS.** Accounts are personal, but codes and cookies travel unencrypted. Do not expose the screens to the internet.

### Limits

- **"Sent" means Meta accepted the message, not that it arrived.** Delivery reports are ignored.
- **The lab file is refreshed only by hand,** on the upload screen. There is no daily feed, so automatic answers grow stale. Each gives the file's date. Build the feed before answering real customers.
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
- Before approving, the manager can edit the sentence, pick another fixed wording, another free time or none.
- A manager sees only their own store's list, log and handoffs. A second tap does not send twice.
- The model never gets a name, phone, date or prescription. Prescriptions are not even loaded.

Request 2 runs as a simulated chat and request 3 as an internal chat (see above). The rules are in [qa/business-rules.md](qa/business-rules.md).

## What does not work (yet)

### By request: why, and how to close it

| Request | Gap | Why | What is missing | How to solve |
|---|---|---|---|---|
| 1 | Nothing reaches the customer | No business WhatsApp account; the sample numbers are invented | Meta account and number, payment method, approved templates | [Client setup list](#client-setup-list): test on your own phone, submit templates, switch to `live` |
| 1 | The sentence is not AI-written by default | So that nothing is billed without a decision | The decision, and a stronger check of the sentence | Set `CLEAR_OPTICS_REAL_DRAFTS=1`; add and measure a second check, or allow only pre-approved sentences |
| 1 | Sample files instead of the client's data | No access to the client's systems | A real Comax and calendar export | Map its columns in the importer and export daily |
| 2 | No answers on WhatsApp | The webhook was never run against Meta; the app has no public HTTPS address | Meta account, HTTPS hosting, verify token and app secret | Host it, expose only `/webhook/whatsapp`, test from your own phone first |
| 2 | The lab file is loaded by hand | No automatic channel from the lab | A daily file | Scheduled import, and no answers from an old file |
| 2 | Many wordings go to staff, who are not notified | A deliberately cautious word list | Real sample messages; a notification | Widen the list from the pilot; add the notification |
| 3 | Claude's accuracy is unknown | Tried on a few messages; its text is not checked by code | A measurement and a stock check on the answer | Run the 30 samples and pilot messages; compare quantities and branches with stock |
| 3 | Voice is unproven in a store | Tried with a computer-made voice only | Recordings of staff in a noisy shop | Test in two shops; use a larger model if needed |
| 3 | Stock is inaccurate by colour and size | A limit of the Comax data | A count | Count before the pilot; keep the sending branch's confirmation |

Before production, all three need HTTPS, encryption and backups, two-step sign-in for the admin, and a security review of the newer screens. The same table is in Hebrew in [the specification](docs/spec.md), section 10.

**Not built**
- A WhatsApp connection for request 2 that has been run against Meta, and transfer requests taken from a real WhatsApp group. The plan is in [docs/rollout-90.md](docs/rollout-90.md).
- A results screen for the chain manager (bookings against the control group). The admin overview shows work status only.
- Reading replies to renewal messages, or booking the slot. A removal request is recorded by hand, except `הסר` typed in the order chat or received by the webhook.

**Simulated, not connected**

| System | In the prototype |
|---|---|
| Comax, appointment calendar, lab file | CSV files in a layout we invented |
| WhatsApp | Nothing is sent unless `.env` says so; test and live modes are built but never run against Meta. Templates are **not approved by Meta** |
| Claude | Drafts: a stand-in unless you pass `--real` or switch it on in `.env`. Transfers: fixed rules unless a key is set |

**Known limits**
- **The sentence checks are a first filter, not a safety net.** On new sentences they missed 8 of 10 unsafe ones. The manager's approval is the real control.
- Demo login only: no HTTPS, sessions in memory (a restart signs everyone out), and anyone who reaches the login page can lock a shop's (or the admin's) sign-in for a minute.
- The webhook, order chat, transfer agent, mic recording and admin area have not been through a security review ([docs/security-check.md](docs/security-check.md) predates them).
- A suggested time is not reserved, so lists from different weeks could offer it again. A time the manager picks can also be on another customer's card.
- Lists and logs are never deleted; the database is not encrypted.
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
| `app/` | Import, eligibility, drafting, approval, order status, transfers, users, the admin area and the web screens |
| `tests/`, `evals/` | Tests and the sentence-check evals |
| `Dockerfile`, `compose.yaml` | Run the demo in a container |
| `.env.example`, [docs/whatsapp-templates.md](docs/whatsapp-templates.md) | WhatsApp settings and the templates to submit |
| [docs/spec.md](docs/spec.md) | Specification, Hebrew |
| [docs/rollout-90.md](docs/rollout-90.md) | 90-day plan, Hebrew |
| `docs/plan.md` | Phase 1 analysis and subtasks |
| `docs/checklist.md` | Each requirement and where it is met |
| `PROJECT_STATUS.md` | Handoff notes for the next work session |

## What was used

### Libraries, tools and services

| What | For |
|---|---|
| Python 3.13, with SQLite and `unittest` from its standard library | The application, database and tests |
| FastAPI 0.170.1, Starlette 1.11.2, Uvicorn 0.58.0 | Web server |
| Jinja2 3.1.6, python-multipart 0.0.37 | Hebrew pages and file upload |
| `anthropic` 2.25.0 (Claude SDK) | Drafts and the transfer chat |
| faster-whisper 1.2.1 and `av` below 19, optional | Speech to text on your computer |
| Node.js, optional | Only the tests of the recording script |
| Docker with Compose, image `python:3.13-slim` | Running the demo |
| Git and GitHub, with a GitHub Actions workflow | The repository; tests on each push |
| Playwright 1.66.1 driving Google Chrome, ffmpeg through `imageio-ffmpeg` 0.8.2 | Recording and assembling the demo video |
| `edge-tts` 7.4.3 (unofficial), Microsoft voice `he-IL-HilaNeural` | The video's Hebrew narration |
| WhatsApp Cloud API (Meta) | Code written from its documentation, never connected |

Page styles, icons and the recording script are written for this project: no front-end framework.

### AI tools used

- **Claude Code** in the Claude desktop app, mainly with **Claude Sonnet 5.6**: analysis, documents, sample-data generator, code, tests and reviews.
- **Claude Haiku 5.5**: a few helper calls inside Claude Code.
- Claude Code's web search and page reading (Comax and WhatsApp pricing research) and the Claude API documentation.
- graphify, a Claude Code skill, to map the code (its output is not in the repository).
- Inside the product: Claude, for one sentence per message and, with a key, for the transfer chat (see above).
- Inside the product, optional: a Whisper speech model through faster-whisper.
- Demo video: Claude Code wrote the narration and the recording script and assembled the video; the voice is a Microsoft neural voice (above). The sentences and the transfer answer on screen are from Claude.

The author directed the work, approved each step and ran checks.
