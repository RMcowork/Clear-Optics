# Submission checklist

Status on 2026-12-29. **Done** = there is evidence in the repo. **Partial** = something is missing. **Open** = not there yet.

## 1. What to submit

| Item | Status | Evidence, and what is missing |
|---|---|---|
| Full specification, course structure, with architecture, model and tool choice, monthly cost, risks, privacy, success measurement | Done | [spec.md](spec.md) 1.0 (Hebrew): diagnosis §1, one-page spec §2, 18 questions §3, stakeholders §4, process §5, architecture and models §6, cost §7, privacy §8, risks §9, measurement §12, price §13. The diagnosis score waits for interviews |
| GitHub prototype, at least one request end to end | Done | [Public repository](https://github.com/RMcowork/Clear-Optics). Request 1 runs, see [README](../README.md); a fresh clone passed the tests |
| README: run, what works, what does not, assumptions | Done | [README.md](../README.md) |
| 90-day plan for all requests, with client needs per stage | Done | [rollout-90.md](rollout-90.md) |
| Demo video, up to 5 minutes | Open | Script ready in [demo-script.md](demo-script.md) (planned 4:30, not timed aloud); the owner records |
| On the personal page: repo link, other links, files | Open | Owner |

## 2. Grading

| Weight | Criterion | Where | Status |
|---|---|---|---|
| 35% | Working prototype | `app/`, `tests/` | Works locally; real Claude not run |
| 20% | Full specification | `docs/spec.md` | Done |
| 20% | Architecture, cost, risks | spec §6, §7, §9 | Done; WhatsApp rates unverified |
| 15% | Rollout and measurement | `docs/rollout-90.md`, spec §12 | Done |
| 10% | Clarity to the client | Hebrew screen, spec summary, demo script | Demo video open |

## 3. The client's requests

| Request | Status |
|---|---|
| 1. Weekly renewal list, draft, suggested slot, manager approves | Done, with simulated sending and drafting |
| 2. WhatsApp order status | Not built; planned |
| 3. Transfers between branches | Not built; planned |

## 4. Constraints

| Constraint | Status | Evidence |
|---|---|---|
| Comax stays; work from exported files | Done | `app/importer.py`, `tests/test_import.py`. The column layout is ours |
| Manager approves every proactive message | Done | R-11, `tests/test_review.py`: `test_nothing_is_sent_by_opening_the_list` |
| Manager approves every frame transfer | Open | Request 3 not built |
| Running cost up to ₪7,000 a month | Partial | Estimate of about ₪600 (request 1), spec §7. WhatsApp rates unverified |
| Phone only, learnable in 10 minutes | Partial | Checked in a browser at phone width. Not tried by a store manager or on a real phone |
| No advice on number, lens or treatment | Partial | System prompt and checks (`evals/`). The checks miss new phrasings, so approval is the control. No automatic hand-over to the optometrist: nothing reads customer replies yet |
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
| WhatsApp templates, no free text shown as ready | Done | `test_templates_are_marked_as_not_approved` |
| Clinical questions go to an optometrist | Partial | Stated in the design; no reply handling yet |
| Data protection: minimisation, access, logging, retention | Partial | Retention and deletion not built; spec §8 proposes 24 months |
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
| Run the real Claude path once | Owner signs in |
| Choose: second Claude check, or pre-approved sentences | Owner |
| Read the Hebrew documents and confirm the assumptions | Owner |
| Record the video, submit | Owner |
| Verify WhatsApp rates and template limits with Meta; privacy level with a lawyer | Before a pilot |
