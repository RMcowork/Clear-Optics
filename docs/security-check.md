# Evals, security and privacy check

Done on 2026-12-29 on synthetic data, on one computer. This is a developer's review, not a penetration test or legal advice.

## Evals: the sentence checks

| Set | When | Correct | Unsafe sentences let through |
|---|---|---|---|
| `evals/cases.json` | before fixes | 29 of 42 | 13 |
| `evals/cases.json` | after fixes | 42 of 42 | 0 |
| `evals/holdout.json` | after fixes | 6 of 14 | 8 of 10 |

- The 42 of 42 is not proof: the checks were fixed against those sentences.
- The holdout was written before the fixes and not tuned to. It is the honest figure: **a word list does not stop new phrasings** ("your appointment is already booked", "buy one get one"). Four further known gaps (pressure, invented history, names) are also not caught.
- So the store manager's approval is the real control, for drafted and edited text alike. The list is only a first filter.
- **Real Claude has barely been run.** Drafting on 2026-12-30: 24 of 24 sample sentences and then 16 of 16 drafts passed the checks; the transfer chat: 5 messages. Neither shows how often the model writes such sentences. Simulated drafts pass 24 of 24, which only shows the pipeline works.

**Open decision before a pilot:** add a second Claude check of each sentence, or replace free sentences with a list approved in advance. The list is safer and cheaper but less personal.

## Found and fixed

| Finding | Severity | Fix |
|---|---|---|
| A customer name from the export could put a link into the message | High | Names limited to letters, spaces, hyphens, apostrophes (R-32) |
| Parallel guesses bypassed the login lock (20 of 20 checked) | High | Counting is done one request at a time |
| A saved lens message stayed sendable after only the exam was due | Medium | Reason rechecked at approval (R-33) |
| Health claims, disguised offers and invented time spans passed | Medium | More patterns, new `time_claim` check; see limits above |
| Logins and lockouts were not logged | Low | Added to the audit log (R-34) |
| Made-up store names were remembered by the login | Low | Ignored |
| No pinned dependency versions | Low | `requirements.txt` |

Trade-off of R-32: a real export with notes inside name fields ("Dana (mother)") rejects that row. It appears in the rejects file.

## Checked, no change needed

- A scan of the project files found no API keys, private keys, email addresses, local paths or phones outside the fictional `050-000` range.
- Drafting requests hold only reminder type, store name and, for glasses, frame brand and colour (tests in `tests/test_drafting.py`). No name, phone, ID, date or prescription. The transfer agent sends more (below).
- Prescription columns are never imported.
- SQL values are passed as parameters; names built into SQL come from the code.
- Pages escape all text; CSP allows only our own script files (nothing inline or from other sites, no `connect-src`) and `Permissions-Policy` gives the microphone to our own pages only (`tests/test_headers.py`); form token, strict cookie, store isolation and double-send are tested.
- Known advisories for the five pinned web packages at api.osv.dev: none on 2026-12-29. Their sub-dependencies were not checked.

## Added later, not reviewed

The check above predates the webhook, the order chat and the transfer agent. Their behaviour is covered by tests (`tests/test_whatsapp.py`, `tests/test_orders.py`, `tests/test_transfers.py`), but no security review was done on them. Known points for request 3:

- With `ANTHROPIC_API_KEY` set, the employee's own words go to Anthropic after phones, dates, values that look like a prescription and names in the customer file are removed. This is pattern matching: another name, or an unusual way of saying a value, can pass. A microphone recording is sent without the employee reading the transcript (owner's choice, 2026-12-30), so the filter is all that stands between speech and Anthropic. It was extended for phones, ID digits, dates and values as speech-to-text writes them, and tested on typed stand-ins, not on real recordings.
- Claude holds a free conversation with four read-only tools: find frames, check stock, this store's transfer requests, and show buttons. It gets catalog, stock counts, branch names and task status, no customer data. It cannot open a task, move a frame or send anything; those stay buttons. Daily limit 300 calls, at most 6 for one message.
- Its answer is free text shown to staff and is **not checked by code**. A wrong or clinical sentence is prevented only by instructions to the model. Stock on the buttons comes from the system.
- Earlier lines of the chat go with each message, after the same removal.
- Voice uploads are limited to 5 MB and not kept. The web server receives the whole upload before that limit is applied, and the audio is decoded by third-party libraries (`av`, `faster-whisper`).
- Message text is not written to the action log.
- Advisories for `anthropic`, `faster-whisper` and `av` were not checked.

The admin area was added later too (tests in `tests/test_admin.py`, no security review):

- Every route is checked in the server; a path without a rule is refused. A test walks all routes with each role.
- The admin code is printed to the terminal (with Docker, kept in the container's log) at the first start and on recovery. Change it by recovery if the log was shared. Whoever can run commands on the server can take over the admin account.
- Upload: only nine fixed names, 20 MB, imported in one transaction, temporary copies deleted. The web server receives the whole upload before the files are checked. The stored rejects hold file, line and reason, not the row.
- An admin upload replaces customer data. There is no undo and no backup.

## Accepted for the demo, required before real data

1. HTTPS. Accounts are now personal (8-digit codes, scrypt hashes), but sessions are in memory, there is no second factor, and anyone who can reach the login can lock a shop's or the admin's sign-in for a minute.
2. Encryption of the database file and restricted file access; the audit log can be edited by whoever can open the file.
3. A retention period and deletion job: lists, drafts and the log, including message text with first names, are kept forever. So are order-chat handoffs, with a phone number and the customer's own words (added after this check).
4. A way to delete or export one customer's records on request.
5. The model provider's data terms (training, retention, region) confirmed in writing.
6. A lawyer on consent wording, database registration and the security level; an external penetration test.
7. Meta approval of the templates.
8. A security review of the webhook, the order chat, the transfer agent, audio recording and upload, and the admin area.
