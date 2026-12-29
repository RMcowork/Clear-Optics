# Phase 1: analysis and plan

Status: approved (2026-12-29); subtasks 1 to 8 are done. The text below is the Phase 1 plan as written then; current state is in `PROJECT_STATUS.md`.
Source of truth: the assignment PDF (kept outside this repo). This file summarizes it.

## 1. Requirements

**Client (fictional):** Optica Tzalul, 14 optical stores with eye exams, 120 employees, about ₪68M turnover. Systems: Comax, Excel, WhatsApp, appointment calendar. Contact: Noa Friedman, branch network manager.

**Requests**
1. Weekly renewal list per store: 2-year-old prescriptions and contact lenses running out, from exam and purchase dates, with a personal draft and a suggested exam slot. The store manager approves before sending.
2. WhatsApp order-status assistant from the lab's status file, by phone or order number. Delays, complaints and prescription questions go to staff with a summary.
3. Transfer assistant: written or recorded message to a structured request (model, color, size), nearest branch with stock, a task. The sending branch manager confirms the frame is on the shelf.

**Constraints:** Comax stays (exported files only). Manager approval for every renewal message and transfer in year one. Phone-only use, learnable in ten minutes. Tools and models up to ₪7,000 a month. No clinical advice. Medical data never goes to a service that trains on it. Marketing only with consent. Synthetic data: 150 customers, 60 open orders, 120 frames with stock in five branches, 30 transfer messages.

**Deliverables:** specification (course structure, with architecture, model and tool choice, monthly cost, risks, privacy, success measurement); GitHub prototype implementing at least one request end to end; README (run, works, does not work, assumptions, AI tools used); 90-day plan for all requests with client needs per stage; demo video up to 5 minutes.

**Grading:** prototype 35%, full specification 20%, solution design 20%, rollout and measurement 15%, clarity to the client 10%. Deadline: 72 hours from receipt; individual work.

## 2. Ambiguities, assumptions, risks

| Open question (not in the PDF) | Working assumption |
|---|---|
| Exact deadline | Unknown; needed from the owner |
| Where exam dates and consent are recorded, and whether they export | CSV export holds both |
| Comax, calendar and lab file formats | We define CSV columns and document them |
| "Approve the list": as a whole or per message | Per message, no "approve all" |
| Sample data covers five branches, the chain has 14 | All synthetic data uses five stores |
| Is our retainer inside the ₪7,000 cap | No. If it is, the extended option's retainer must drop to ₪5,900 or less |
| Message language | Hebrew only |
| List size | Up to 40 per store per week |

**Risks:** few customers with recorded consent; unsubscribes as with the earlier SMS attempt; Meta may reject a template whose variable is a full sentence; lens customers are identifiable as such to the model provider only as a category, without identity; dirty Comax data; managers approving without reading.

**External dependencies:** Claude API credential (without it the prototype runs in simulated mode); Meta business number and approved templates (production only); legal review of the privacy level; the owner records the video.

## 3. Which workflow first

| | Feasibility | Value (estimate) | Data dependency | Safety | End-to-end demo |
|---|---|---|---|---|---|
| 1. Renewals | High | ~₪800K a year | Consent, exam dates | Human approves each message | Complete without any live integration |
| 2. Order status | High | ~₪130K a year of staff time | Lab file, once a day | Talks to customers with no prior review | Needs a simulated chat |
| 3. Transfers | Low to medium | ₪0.9M to 3.6M a year | Inaccurate Comax stock | Manager confirms | Voice and free text add work |

**Recommendation: 1.** Transfers may be worth more, but rest on stock data the client says is wrong. Renewals match the stated core problem, can be run by a store manager alone, and demonstrate fully.

## 4. Architecture and stack

Exported CSV files → import and validation → SQLite → deterministic eligibility and ranking → drafting (Claude Sonnet 5.6 or a fake adapter) → code validation → phone web page in Hebrew → manager approval → simulated send → audit log.

Python, FastAPI, server-rendered HTML (right to left), SQLite, pytest. One process, no queue, no front-end framework.

**Message design:** an approved-style template per contact reason. Code fills name, store and slot. The model adds at most one sentence from non-clinical facts. If it fails validation, or Meta refuses sentence variables, the plain template or pre-approved variants are used. The prototype labels templates as not approved by Meta.

| Alternative | Why not |
|---|---|
| Make and Airtable | Harder to test and to submit as a repo; more places holding customer data |
| React or Next.js | A build step and more code for one screen |
| Streamlit | Weak control of phone layout and right to left |
| AI selects customers | Eligibility must be exact and explainable |

## 5. Subtasks (one per session)

Effort is Claude's working time, roughly, excluding your review. Every subtask can run in a separate session once its dependencies are done; each ends by updating `PROJECT_STATUS.md`.

| # | Goal and scope | Files | Depends on | Done when | Effort |
|---|---|---|---|---|---|
| 1 | Synthetic data: the four required sets plus consent and calendar slots | `scripts/generate_data.py`, `data/`, `tests/test_data.py` | Approval | Exact counts; same output on every run; obviously fake phones; edge cases present (exactly 24 months, no consent, open order, broken rows) | 5 min |
| 2 | Import and validation into SQLite | `app/db.py`, `app/importer.py`, `tests/test_import.py` | 1 | Rows in = loaded + rejected, each rejection with a reason (R-24) | 5 min |
| 3 | Eligibility, ranking, exclusions, slot suggestion | `app/eligibility.py`, `app/slots.py`, tests | 2 | Tests pass for R-01 to R-10, R-20, including boundaries | 5 min |
| 4 | Templates, drafting, output validation, fake and real adapters | `app/drafting.py`, `app/templates.py`, tests | 3 | R-17 to R-22, R-26, R-27; a test proves no name, date or prescription leaves | 8 min |
| 5 | Phone screen, approve, edit, skip, unsubscribe, simulated send, audit | `app/main.py`, `app/web/`, tests | 4 | R-11 to R-16, R-23, R-25; nothing sends without approval; a manager sees only their store; checked at phone width | 10 min |
| 6 | Evals, security and privacy check, fixes | `evals/`, `docs/security-check.md` | 5 | Draft eval set passes; no secrets or personal data in repo or logs | 8 min |
| 7 | README and submission checklist | `README.md`, `docs/checklist.md` | 6 | A clean clone runs from the README; every requirement maps to evidence | 5 min |
| 8 | Final Hebrew spec, 90-day plan, demo script | `docs/spec.md`, `docs/rollout-90.md`, `docs/demo-script.md` | 7 | Numbers match the code; script fits 5 minutes | 8 min |

## 6. 90-day outline

| Days | Renewals | Order status | Transfers | Needed from client | Gate |
|---|---|---|---|---|---|
| 1-30 | Export, cleaning, consent audit, Meta templates | Get sample lab files | Start collecting real messages | Export access, business WhatsApp number, legal adviser | Enough consented customers; legal approval |
| 31-60 | Pilot in two stores with a control group | Specify; build on the lab file | Stock count on a sample | Two store managers, lab contact | Unsubscribes under 2%; approval under 10 minutes a week; no clinical content |
| 61-90 | All 14 stores | Pilot in two stores, escalation to staff | Specify and test offline | Store training time, staff escalation owner | Go or no-go on transfers by stock accuracy |

## 7. Cost estimates (not vendor quotes)

| Monthly | Request 1 | All three |
|---|---|---|
| Tools, models, messaging, hosting | about ₪600 | about ₪1,100 |

Assumes ₪3.2 per dollar, 2,400 marketing and 11,000 service messages, Sonnet 5.6 at $2 / $10 per million tokens, and WhatsApp rates taken from third-party sites (unverified). Breakdown: `spec.md` section 7. Setup and retainer prices in section 13 are a proposal.

## 8. Public repository

The repo is public and nothing has been pushed. Before the first push, inspect every file: no secrets, no course material, and decide whether the price proposal should be public.
