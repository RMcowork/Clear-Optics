# Submission checklist

Status on 2026-12-30. **Done** = there is evidence in the repo. **Partial** = something is missing. **Open** = not there yet.

## 1. What to submit

| Item | Status | Evidence, and what is missing |
|---|---|---|
| Full specification, course structure, with architecture, model and tool choice, monthly cost, risks, privacy, success measurement | Done | [spec.md](spec.md) 1.5 (Hebrew): diagnosis §1, one-page spec §2, 18 questions §3, stakeholders §4, process §5, architecture and models §6, cost §7, privacy §8, risks §9, measurement §12, price §13. The diagnosis score waits for interviews |
| GitHub prototype, at least one request end to end | Done | [Public repository](https://github.com/RMcowork/Clear-Optics). The three requests run locally, see [README](../README.md). All three are pushed, with the admin area and user levels (our design); a fresh clone passed the tests. **The mic button, its privacy filter and headers, and the latest document updates are not pushed** |
| README: run, what works, what does not, assumptions | Done | [README.md](../README.md) |
| 90-day plan for all requests, with client needs per stage | Done | [rollout-90.md](rollout-90.md) |
| Demo video, up to 5 minutes | Open | Script for all three requests and the admin screens in [demo-script.md](demo-script.md) (planned 4:50, not timed aloud); the owner records |
| On the personal page: repo link, other links, files | Open | Owner |

## 2. Grading

| Weight | Criterion | Where | Status |
|---|---|---|---|
| 35% | Working prototype | `app/`, `tests/` | Works locally; real Claude: transfer chat and drafting each tried once |
| 20% | Full specification | `docs/spec.md` | Done |
| 20% | Architecture, cost, risks | spec §6, §7, §9 | Done; WhatsApp rates unverified |
| 15% | Rollout and measurement | `docs/rollout-90.md`, spec §12 | Done |
| 10% | Clarity to the client | Hebrew screen, spec summary, demo script | Demo video open |

## 3. The client's requests

| Request | Status |
|---|---|
| 1. Weekly renewal list, draft, suggested slot, manager approves | Done, with simulated sending. Drafting is simulated unless switched on; tried once with real Claude. The manager can edit the sentence and pick a fixed wording and a free time. Optional WhatsApp test and live modes, never run against Meta |
| 2. WhatsApp order status | Prototype: simulated chat with rules only, handoff to staff. Incoming webhook with fixed-text replies built, never connected to Meta. `tests/test_orders.py`, `tests/test_whatsapp.py` |
| 3. Transfers between branches | Prototype: internal chat by text or voice (mic button or file), stock by branch nearest first, task, sending branch confirms. Fixed rules by default (30/30 on sample messages read beforehand); with a key, a free-text Claude agent with read-only tools, tried once against the real service (5 messages), accuracy not measured. Voice tried with a computer-made voice only. No WhatsApp group intake. `tests/test_transfers.py` |

## 4. Constraints

| Constraint | Status | Evidence |
|---|---|---|
| Comax stays; work from exported files | Done | `app/importer.py`, `tests/test_import.py`. The column layout is ours |
| Manager approves every proactive message | Done | R-11, `tests/test_review.py`: `test_nothing_is_sent_by_opening_the_list` |
| Manager approves every frame transfer | Partly | Nothing moves without the sending store's confirmation (`test_only_the_sending_store_decides_and_only_once`); only a manager of the sending branch can, a seller cannot (`test_a_seller_asks_for_a_frame_but_cannot_answer_for_the_shelf`) |
| Running cost up to ₪7,000 a month | Partial | Estimate of about ₪600 (request 1) and ₪1,150 (all three), spec §7. WhatsApp rates unverified |
| Phone only, learnable in 10 minutes | Partial | Checked in a browser at phone width. Not tried by a store manager or on a real phone |
| No advice on number, lens or treatment | Partial | System prompt and checks (`evals/`). The checks miss new phrasings, so approval is the control. In the simulated order chat such a question is handed to staff for the optometrist; replies to renewal messages are not read |
| Prescriptions never go to a service that trains on them | Done | Never loaded: `test_no_prescription_is_stored`, `test_no_personal_field_is_in_any_request` |
| Messages only with consent | Done | R-01, R-14: `test_listed_customers_have_documented_consent`, `test_consent_removal_and_open_order_are_checked_again_at_send` |

## 5. Data and rules of the assignment

| Requirement | Status | Evidence |
|---|---|---|
| 150 customers with exam date, prescription, purchases | Done | `data/`, `tests/test_data.py`: `test_counts_from_the_assignment` |
| 60 open orders with stage and expected date | Done | same |
| 120 frames with stock in five branches | Done | `test_stock_for_every_frame_in_five_stores` |
| 30 transfer messages | Done | `data/transfer_messages.csv` |
| No real people or companies | Done | Generated data, `test_phones_are_obviously_fake` |
| AI tools listed in the README | Done | README, last section. Add any tool used outside Claude Code |
| Individual work, within 72 hours | Owner | Exact deadline is on the personal page |

## 6. Project safety requirements

| Requirement | Status | Evidence |
|---|---|---|
| Prescription data out of model calls; dates and eligibility by rules | Done | R-21, `app/eligibility.py` |
| Model output validated before use | Done | `app/drafting.py`, `tests/test_drafting.py`; limits in [security-check.md](security-check.md) |
| Nothing sent or transferred automatically | Done | `test_drafting_sends_nothing` |
| Audit record of drafts and approvals | Done | Tables `draft_attempts`, `audit_log` |
| Consent status visible, exclusions explained | Done | R-25, list screen |
| WhatsApp templates, no free text shown as ready | Done | `test_templates_are_marked_as_not_approved`. Test mode sends free text to the tester's own phone only (R-35); live mode sends only templates Meta approved (R-43) |
| Clinical questions go to an optometrist | Partial | Order chat only: `test_eyesight_question_is_never_answered`. Replies to renewal messages are not read |
| Data protection: minimisation, access, logging, retention | Partial | Retention and deletion not built; spec §8 proposes 24 months |
| Personal data kept out of staff messages to Claude | Partial | Pattern matching removes phones, dates, values and known names (`test_phones_dates_values_and_names_are_removed`, `test_more_ways_speech_is_written_are_removed`); other names can pass, and a mic recording is sent unread |
| Mock integrations documented | Done | README, "Simulated, not connected" |
| Validation, error handling, edge-case tests | Done | `tests/`, `data/edge_cases.csv` |
| No secrets or personal data in the repo | Done | Scan in security-check.md; repeat before pushing |

## 7. First public push (done 2026-12-29, owner approved)

- [x] Read the list of files that will be committed: `git status --short --untracked-files=all`
- [x] No keys, passwords, real data or screenshots of them
- [x] No course material or the assignment PDF (they are kept outside this folder)
- [x] Decide whether the price proposal (spec §13) should be public
- [x] `CLAUDE.md` and `PROJECT_STATUS.md` will be public too
- [x] The commit author's email is visible to everyone; use the GitHub no-reply address if that matters
- [x] After pushing: cloned into a new folder and ran the tests (the other README steps were not repeated there)

## 8. Open items

| Item | Who |
|---|---|
| Run the real Claude drafting path once | Owner signs in |
| Choose: second Claude check, or pre-approved sentences | Owner |
| Read the Hebrew documents and confirm the assumptions | Owner |
| Say yes to pushing the latest changes | Owner |
| Record the video, submit | Owner |
| Verify WhatsApp rates and template limits with Meta; privacy level with a lawyer | Before a pilot |
