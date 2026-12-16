# Plan verification

One row per plan item in `docs/checklist.md` (55 items: page 4, Fine Print, and the shared pages 1, 2 and 8 to 13), each checked against the code in this repository.
Statuses:

- **Met**: built, and checked here by reading the code and running the tests or commands named in the row.
- **Simulated**: built and tested against a local stand-in, because the real service needs a key, an account, network
  access, real people or real stores.
- **Not doable here**: the part that is left needs something this environment cannot provide (the reason is given).
- **In another repository**: the item belongs to another of the five tools and is checked in that tool's repository;
  the row says which and how this repository handles its side.
- **Gap**: not met by the current code; the row says what is missing.

Date checked: 2026-12-14.

The plan's numbers are targets, not results. Every measured number below is copied from `evidence/fineprint/claims.json` (and the evidence file it points to); where a measured result falls short of a plan target, the row says so.

How it was checked: `./verify.sh` on a fresh copy of this repository (six steps: 183 tests, `eval/fineprint/check.sh` rerun with the result compared byte for byte against the committed evidence, `python3 -m decisionkit validate` (38 claims, 6 evidence files, 7 marked doc lines in `docs/fineprint/*.md`, 7 markers in `README.md`), the demo, the drills that apply, and an English-only scan), on Python 3.13 and on Python 3.9. Pages in a browser: `scripts/screens.py` opens all 7 pages of this repository at a 1440 x 900 page with the rules listed in the README; the cloud dry run (`tests/mac_dry_run.py`, see `evidence/mac-dry-run.json`) runs `run_on_mac.sh` against a stand-in browser and puts back every kind of fault the earlier real-browser rounds found. Real Chrome on the Mac (round 5, 2026-12-14) passed for this repository: every page, with each screenshot looked at; the repository was made public after it. The fixes since then (price table, simulated parts named per tool) were checked by the cloud dry run and go to the next Mac round.

Page 4 rows are carried over from the five-tool repository, where they were checked on the same code; their tests are in this repository and run in step 1.

**Counts: Met 39, Simulated 13, Not doable here 1, In another repository 2, Gap 0.**

## Page 1 · Portfolio

| ID | Status | Where built | How checked |
|---|---|---|---|
| P1.1 | Met | `decisionkit/fineprint/` (`service.py`, `cli.py`, `__main__.py`), page `site/fineprint/`, `skills/fineprint/SKILL.md`; the other four tools are their own repositories | `python3 -m decisionkit.fineprint demo` exits 0 and `test_fineprint_service` passes (step 1 of `./verify.sh`); the four other tools are checked in their repositories. |
| P1.2 | Met | `decisionkit/cases.py:case_a`; `core/dossier.py` hand-offs; `core/handoff_file.py`; committed files in `handoffs/`; `site/dossier/` download and open | The five-tool path runs across five repositories through hand-off files: `test_integration.LinkedCases.test_case_a_five_handoffs` checks the part this tool does, that its written files equal the committed ones and that the files it reads are taken; `test_handoff_file` checks export, import, digest and the second yes. |
| P1.3 | Met | Case A step 02 in `decisionkit/cases.py` | `python3 -m decisionkit.cases` prints step 02; the other steps run in their own repositories from the committed hand-off files. |
| P1.4 | Met | Fine Print: cards with page, trigger, consequence, exceptions and what to ask next | `test_fineprint_service` passes. |
| P1.5 | Met | `site/assets/app.js` (`PRODUCTS`, `header()`), called by every page | Every page script calls `header(...)`; the header names this tool and links the other four to their repositories. |
| P1.6 | Met | This repository holds only Fine Print plus the shared `core/` and `shared/` packages | `./verify.sh` passes on a fresh copy with no other tool present; `python3 -m decisionkit.fineprint demo` exits 0. |
| P1.7 | Met | Footer and `site/status.html` list simulated parts; `decisionkit/validate.py` ties claims to evidence | `test_server` passes; every evidence file names its simulated model and sample source; `python3 -m decisionkit validate` passes. |

## Page 2 · User experience

| ID | Status | Where built | How checked |
|---|---|---|---|
| P2.1 | Met | `site/index.html` ("What do you have?", Take a photo, Choose a file, Paste text), `server.py`, `router.py` | `test_core.Routing` passes; recognition is the simulated `simocr`; input for another tool is routed to that tool's repository (`installed: false`). |
| P2.2 | Met | `core/accounts.py`, `POST /session/open`, `/session/trial` | `test_platform_accounts.DeviceSyncHttp` and `test_core.Workspaces` pass; an anonymous call returns the full result and asks for sign-in only to save. |
| P2.3 | Met | `router.py` and the page hand-off through `sessionStorage` | `test_core.Routing` passes; a route to a tool that is not installed returns its repository address. |
| P2.4 | Met | `site/index.html` ("To handle today", "Already handled"), `core/reminders.py` | `test_core.Jobs` and `test_fineprint_service` pass. |
| P2.5 | Met | `core/dossier.py`, `site/dossier/` (attach a saved result, download and open hand-off files) | `test_core.Handoffs` and `test_handoff_file.RoundTrip` pass. |
| P2.6 | Met | `core/dossier.py` (`HANDOFF_FIELDS`, propose, accept), `core/handoff_file.py` (import asks again) | `test_core.Handoffs` and `test_handoff_file.Import` pass: only listed fields, only after yes, declined files pass nothing, changed files refused. |
| P2.7 | Met | `site/assets/app.css` (mobile first, wider grids from 900 px), exports of the tool's results | `scripts/screens.py` rules and `tests/test_screens_layout.py`; the cloud dry run checks every page at 1440 x 900 with a stand-in browser. |
| P2.8 | Met | Badges carry text (`app.js` `badge()`), `:focus-visible`, skip link, `.sr-file` inputs | `tests/test_site_style.py` passes. |
| P2.9 | Met | `site/assets/app.js` `drafts`, bound on home and the tool's page | `tests/test_site_style.py` passes; the error text says the draft is kept. |
| P2.10 | Met | `core/kit.py:Toolkit.correct`; change list on the tool's page | `test_fineprint_service` correction tests pass. |

## Page 4 · Fine Print

| ID | Status | Where built | How checked |
|---|---|---|---|
| P4.1 | Met | `site/fineprint/index.html`, `fineprint.js` (original left, cards right; card shows trigger, consequence, ask next) | `test_fineprint_cli.PageTest.test_page_has_required_parts` OK; page fetched over HTTP (200). No browser. |
| P4.2 | Met | `fineprint/samples.py` (`page4-demo`), `cli.py demo` | `test_fineprint_engine.DemoTest.test_page4_written_cancellation_card` OK (page 4, section 6, card text and both questions; no reminder without a date). |
| P4.3 | Met | `fineprint/rules.py` (`CLAUSE_TYPES`, `CHECKS`, `DETECT`, parse functions) | `test_fineprint_engine.ValuesTest` (deposit trigger and cap, fee formula) and planted set: lowest recall per type 1.0 on the synthetic set (claim fineprint#2). |
| P4.4 | Met | `fineprint/textdoc.py` (page register: text, scan, missing; cross-page paragraphs joined) | `test_fineprint_engine.NegationAndCrossPageTest.test_cross_page_exception_keeps_the_paragraph_whole`, `test_fineprint_service.test_scanned_page_is_labeled_simulated` OK. |
| P4.5 | Simulated | `engine.propose`/`verify` (verbatim check, page from character offset), `textdoc.locate` (page, line, column, character range) | `test_fineprint_engine.VerificationTest` OK; claim fineprint#8 (36 non-verbatim proposals dropped). The model is `SimModel`; scanned pages have line and character offsets, not image coordinates. |
| P4.6 | Met | `rules.parse_values`, `parse_money`, periods; ambiguous readings to `to_verify` | `test_fineprint_engine.ValuesTest`, `test_fineprint_negation.AmountWordingTest` (suffix currency, words-only amount flagged) OK. Measured: 38 of 38 values on the synthetic set, but 8 of 18 on the held-out set and 5 of 14 notice periods on real documents (see P10.1). |
| P4.7 | Met | `rules.definitions`, `engine._cross_check_sections` (addenda), `rules.classify_sentence` (negation followed by an exception becomes a card to verify) | `test_fineprint_negation.NegationExceptionTest` (the three negation-plus-exception sentences), `test_fineprint_engine.CrossCheckTest` OK. |
| P4.8 | Met | `engine._missing_attachments`, `_cross_check_sections` (conflict pairs with both passages) | `test_fineprint_engine.CrossCheckTest.test_long_document_definitions_addendum_missing_exhibit` OK. |
| P4.9 | Met | `engine.assemble` (unread pages first), `/fineprint/documents` add pages, page cache | `test_fineprint_service.test_upload_missing_page_and_run_again_reuses_pages` OK. |
| P4.10 | Met | Locators on every card, `engine.compare` + `/fineprint/compare`, `/fineprint/questions/export`, `skills/fineprint/scripts/` | `test_fineprint_engine.CompareAndExportTest`, `test_fineprint_cli.SkillTest` (incl. missing `--file` returns a JSON input error) OK. |
| P4.11 | Met | `engine.DISCLAIMER` on every result, SKILL.md relay rules | `test_fineprint_cli.ContentRulesTest.test_english_only_and_no_validity_claims` OK. |
| P4.12 | Met | `service.h_purge`, `remaining_traces` (linked subscription records and notice proofs removed by default); page "Delete document and all derived data" with a report | `test_fineprint_service.PurgeTest`, `PurgeLinkedTest` (default purge removes links and notice proof; restored backup does not bring them back) OK. |

## Page 8 · Linked cases

| ID | Status | Where built | How checked |
|---|---|---|---|
| P8.1 | Met | `decisionkit/cases.py:case_a`, `handoffs/` | `python3 -m decisionkit.cases`: step 02 renewal clause found and removed in version B, approval advice-only; reads the Haggle hand-off file; `test_integration.LinkedCases.test_case_a_five_handoffs` passes. The other steps run in their repositories from the same committed files. The model and text recognition are stand-ins inside a fictional case. |
| P8.2 | Simulated | `fineprint/cases.py:case_b`; `/fineprint/reminders`, `/fineprint/subscriptions/import|link|confirm`, `/fineprint/notice-proof` | `python3 -m decisionkit.cases` case B: anniversary reminder, contract version kept, 1 notice proof; `test_integration.LinkedCases.test_case_b_contract_on_its_own` passes. Subscription Finder is a local stand-in record. |
| P8.3 | In another repository | Return By and Recall Check | The interruption case concerns Return By's outage and Recall Check's remedy; `python3 -m decisionkit.cases` reports it as not this tool's part. |

## Page 9 · Engineering

| ID | Status | Where built | How checked |
|---|---|---|---|
| P9.1 | Met | `core/kit.py` (Toolkit, Product, Endpoint), `decisionkit/fineprint/`, shared `core/`, outbox worker in `server.py`, `core/db.py` | `docs/architecture.md` read against the code; `test_core` passes. |
| P9.2 | Met | `Toolkit.call` gateway, `server.py`, `chat.py`, `sdk.py`, `skills/fineprint/scripts/_client.py` | `test_core.Workspaces` and `test_server` pass. |
| P9.3 | Met | `POST /clauses/review` in `decisionkit/fineprint/service.py`; the other four interfaces are in their repositories | `test_server` and `test_fineprint_service` pass. |
| P9.4 | Met | `core/envelope.py` | `test_core.Envelope` passes. |
| P9.5 | Met | `Toolkit.correct`, `reminders.revoke_for_result`, `on_superseded` handlers | `test_fineprint_service` passes. |
| P9.6 | Simulated | `core/db.py` (SQLite for PostgreSQL), `core/blobs.py` (folder for object storage), `core/outbox.py` | `test_core.Jobs` and `test_core.ChatAndSdk` pass. PostgreSQL and a real object store are not used (standard library only). |
| P9.7 | Met | `core/ledger.py` (`record_cost`, `cost_report`); `GET /costs`, `/usage`, `ops costs` | `test_platform_ops.CostsAndMetrics` passes. Unit prices are placeholders for the simulated stand-ins. |

## Page 10 · Quality and evaluation

| ID | Status | Where built | How checked |
|---|---|---|---|
| P10.1 | Simulated | `eval/fineprint/`, `evidence/fineprint/` (each batch names sample source, dataset version and denominator) | `sh eval/fineprint/check.sh` reruns byte for byte (step 2 of `./verify.sh`). Measured on synthetic data with the simulated model: 80 of 80 planted and 0 of 40 clean false alarms on the synthetic set, but short of the plan targets on the held-out set (17 of 51) and on 20 real documents (43 of 49 labelled pairs, notice periods 5 of 14); reported, not gated. |
| P10.2 | Simulated | Two arms on the same inputs and seeded simulated model | `evidence/fineprint/comparison-v1.json`: planted 59 vs 80 of 80. The prompt-only arm is a simulated error rate, not a real model. |
| P10.3 | Simulated | Rule and dataset versions per batch; truth specs apart from the product code (`eval/fineprint/`); pending-evaluation text on the tool's page | `test_fineprint_eval` passes. Truth labels are written apart from the product but by the same builder (an independent labeller needs real people). |
| P10.4 | Simulated | Five-stage traces in the tool's comparison evidence; injected faults | `test_fineprint_eval` passes. The model is simulated. |

## Page 11 · Business

| ID | Status | Where built | How checked |
|---|---|---|---|
| P11.1 | Simulated | `core/ledger.py` (`PRICE_PLANS`, `meter`, `quota`), `GET /usage`, `site/help.html` | `test_platform_ops.CostsAndMetrics` passes; failures and replays are not billed. No payment is taken. |
| P11.2 | Met | Sample on the home page (Fine Print's sample button) and anonymous calls | `test_server` passes; an anonymous call returns the full result with an invitation to save. |
| P11.3 | Simulated | No-key examples: `skills/fineprint/`, `python3 -m decisionkit.fineprint demo` | `test_fineprint_service` passes. Real customer orders and review time need real customers and people. |
| P11.4 | Simulated | `ledger.record_metric`, `metrics_report` at `GET /metrics` and `ops metrics` | `test_fineprint_service` and `test_core.Money` pass. Payments are sandbox only. |
| P11.5 | Simulated | `ledger.contribution`, `contribution_report` at `GET /metrics` | `test_core.Money.test_contribution_formula` passes. Revenue is sandbox only. |

## Page 12 · Delivery route

| ID | Status | Where built | How checked |
|---|---|---|---|
| P12.1 | Not doable here | A: anonymous trial, workspaces, evidence, `/me/delete`, outbox retry, correct and recompute, `samples_only`; B: `decisionkit/fineprint/` with its coverage limits; C: `decisionkit/cases.py`; E: `site/help.html`, `/support`, `site/status.html` | `test_platform_ops.SamplesOnlyAndJobs` and `test_server` pass. D (an outside pilot) and E's blind tests need outside people. |
| P12.2 | Met | `decisionkit/drills.py`, `core/lifecycle.py` | `python3 -m decisionkit.drills` runs the drills that apply here: user exit (the stale-source and concurrent-approval drills belong to the tools that hold sources and payments); `test_integration.Drills` and `test_platform_ops.RestoreWithTombstones` pass. |
| P12.3 | Met | Delivery pack `docs/fineprint/`, `skills/fineprint/`, `decisionkit/validate.py`, `README.md` with claim markers | `python3 -m decisionkit validate` returns PASS (38 claims, 6 evidence files, 7 marked doc lines in `docs/fineprint/*.md`, 7 markers in `README.md`); `test_integration.Validator` passes. |
| P12.4 | Met | `core/controls.py` (`STOP_CONDITIONS`, `stop`, `resume`), `Toolkit._guard_egress` | `test_core.Controls`, `test_platform_accounts.CrossAccountEgress` and `test_fineprint_service` pass. |

## Page 13 · Sources and limits

| ID | Status | Where built | How checked |
|---|---|---|---|
| P13.1 | Simulated | `core/integrations.py` (off by default, consent per request) | `test_platform_ops.Integrations` passes. All are local stand-ins. |
| P13.2 | In another repository | Recall Check (official recall sources) and Store Policy Book (schema.org) | Official sources and the policy schema are used by those two tools; checked in their repositories. |
| P13.3 | Simulated | US-only region and holidays; `site/help.html`; `chat.py`; `decisionkit/agentverse.py` (offline manifest, not registered) | `test_platform_ops.AgentAdapter` and `test_core.ChatAndSdk` pass. Registering on an agent network needs an account. |

## Extras beyond the plan

| Extra | Where |
|---|---|
| Households with owner, member and viewer roles, invite codes, per-result or per-product sharing, shared to-dos | `decisionkit/core/household.py`, `core/accounts.py` (`ROLE_CAN`), `site/household/`, `tests/test_platform_accounts.py` |
| Device trial workspaces kept apart and merged only on a yes | `core/accounts.py`, `POST /session/trial`, `tests/test_platform_accounts.py` |
| Cross-account egress guard as a second check before any row leaves | `core/kit.py:_guard_egress`, `tests/test_platform_accounts.py` (`CrossAccountEgress`) |
| Metrics, usage and cost endpoints | `decisionkit/server.py` (`GET /metrics`, `/usage`, `/costs`), `core/ledger.py` |
| Backup and restore with a tombstone log (restore refuses a home without the log) | `decisionkit/core/lifecycle.py`, `ops backup` / `ops restore`, `tests/test_platform_ops.py` (`RestoreWithTombstones`) |
| Operator commands: status, jobs, retry, costs, metrics, off, on, resume, samples-only mode | `decisionkit/__main__.py` (`_ops`), `docs/runbook.md` |
| Support requests kept per workspace | `decisionkit/server.py` (`/support`), `tests/test_server.py` |
| Fine Print held-out set and labelled real documents | `eval/fineprint/heldout/`, `eval/fineprint/real/`, `evidence/fineprint/heldout-v1.json`, `real-v1.json` |
| Offline agent manifest and chat-protocol adapter | `decisionkit/agentverse.py`, `GET /agent/manifest`, `POST /agent/chat` |
| Python SDK and structured chat messages on the same gateway | `decisionkit/sdk.py`, `decisionkit/chat.py` |
| Hand-off files between the five repositories, with digest check and a second yes | `decisionkit/core/handoff_file.py`, `GET /links/<id>/export`, `POST /handoffs/import`, `site/dossier/`, `handoffs/`, `tests/test_handoff_file.py` |
