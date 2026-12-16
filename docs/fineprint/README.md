# Fine Print

Fine Print reads a contract or terms document page by page and flags eight kinds of clauses to check.
Each card shows the exact original quote with its page, line and character range, what triggers it, what
happens, and what to ask next. It only flags: it never says a contract or a clause is valid, invalid or
enforceable, and signing, cancelling or disputing is the user's decision.

Clause types: automatic renewal; cancellation requirement; early termination fee; deposit deduction;
unilateral price increase; data sharing or sale; arbitration or class-action waiver; liability waiver.

In this build the clause model is **simulated** (`decisionkit.core.simmodel.SimModel`) and scanned pages are
read by **simulated recognition** (`decisionkit.core.simocr`). No key, account or network is needed. All
sample documents, companies and addresses are fictional and use `.example` domains. The 20 real documents
in the evaluation are unmodified Common Paper templates (CC BY 4.0, see `eval/fineprint/real/LICENSE-SOURCES.md`).

## How a review works

1. The document is stored as one bundle with a version (`store.register`). Each page is a text page, a
   scanned page (simulated recognition) or a missing page; the page register lists every page and whether
   it was read. Unread pages are listed first and the status becomes `partial`.
2. Pages already processed are reused from a per-page cache keyed by the page text digest; only new or
   changed pages go to the model, one call per page (`ctx.cost("model", n)`).
3. The model proposes a clause type and a location. The program checks every proposal: the quote must be in
   the original text at that place (otherwise it is relocated if the quote is found once, or dropped and
   counted), the page comes from the character offset, the type must have its clause words, a negation or
   exception is read with its clause even across a page break, and amounts, periods and units are read
   from the original sentence (model values are ignored). A rule scan adds clauses the model missed.
4. Every evidence quote is verified against the stored text again before the envelope is built.
5. After a correction (a renewal date, an anchor date, a corrected page text) the old result is marked
   stale, only the rules rerun on unchanged pages, and the changes are shown.

## The page 4 demo (no key)

```bash
python3 -m decisionkit.fineprint demo
```

prints, for page 4 section 6 "Cancel in writing at least 30 days before renewal.", the card "To cancel,
give written notice at least 30 days before renewal.", status `to_confirm`, and the questions "Which page
has the renewal date?" and "Does email count as writing?". No firm reminder is set without a date basis.

## Interfaces

| Path | Purpose | What it does |
|---|---|---|
| `POST /clauses/review` | `review_clauses` | Review a sample, an inline document (`document.pages`) or a stored `document_ref`; optional `page_range`, `renewal_date`, `anchor_dates`, `page_text_corrections`, `version` |
| `POST /fineprint/documents` | `register_document` | Store a document (or a new version of one) without reviewing it |
| `POST /fineprint/document` | `read_document` | Read the stored text and page ranges (for the side-by-side reader) |
| `POST /fineprint/compare` | `compare_versions` | Compare two versions clause by clause (added, removed, changed, unchanged) |
| `POST /fineprint/batch` | `batch_review` | Review up to 20 documents at once (`document_refs` of documents you registered, or `samples`); the page sends your own files or pasted texts this way |
| `POST /fineprint/evaluation` | `view_evaluation` | The evaluation numerators and denominators read from `evidence/fineprint/*.json` ("Pending evaluation" when a file is missing) |
| `POST /fineprint/questions/export` | `export_questions` | Questions to ask before signing, as Markdown or JSON |
| `POST /fineprint/reminders` | `set_contract_reminder` | Needs the user's date and confirmation; saved only when signed in; an `.ics` file is always offered |
| `POST /fineprint/purge` | `purge_document` | One action deletes the original, every version, page text, snippets, results, reminders, to-dos, subscription links, notice-proof files and the purchase folder made for the link (`confirm: "purge"`). With `keep_linked: true` the links and notice proofs stay, are listed with the contract fields they hold, are counted in `remaining_traces`, and `complete` is false until a second purge of the same `document_ref` removes them. The imported subscription record is not taken from the contract and is kept (listed under `kept_not_from_contract`) |
| `POST /fineprint/subscriptions/import` | `import_subscription_record` | Local stand-in for a Subscription Finder record (signed in, `consent: true`) |
| `POST /fineprint/subscriptions/link` | `link_subscription` | Propose a link that carries only the document reference, version, notice method and notice days |
| `POST /fineprint/subscriptions/confirm` | `confirm_subscription_link` | The user accepts or declines; nothing is shared by default |
| `POST /fineprint/notice-proof` | `add_notice_proof` | Keep proof that notice was sent with a linked subscription |

Every channel (HTTP via `python3 -m decisionkit serve`, the SDK, the chat interface, the Skill scripts)
goes through `Toolkit.call` and returns the shared Result envelope.

## Other entry points

- Web page: `/fineprint/` (two-pane reader: tap a card to highlight its quote; page register with upload of a
  missing page; corrections and the list of changes; export; purge; reminder and `.ics`; version comparison;
  batch table; optional subscription link).
- CLI: `python3 -m decisionkit.fineprint {demo,samples,review,compare,export,case-b} [--json] [--home DIR]`.
- Skill: `skills/fineprint/SKILL.md` with `scripts/review.py`, `scripts/compare.py`, `scripts/demo.py`.
- Cases: `decisionkit/fineprint/cases.py` (`case_a_step02` renewal clause removed in the seller's version;
  `case_b` gym contract with written cancellation, anniversary, reminder and optional link).

## Results

All numbers are produced by `eval/fineprint/run.py` and stored in `evidence/fineprint/`; the published
values are listed in `evidence/fineprint/claims.json` and the full tables in [test-report.md](test-report.md).
In short (from `claims.json`): planted clauses found 80 of 80, false alarms on clean documents 0 of 40, <!-- claim:fineprint#0 value:80 -->
invented quotes shown 0, amounts and periods read correctly 38 of 38; prompt only on the same documents <!-- claim:fineprint#6 value:38 -->
found 59 of 80 with 46 quotes not verbatim. These measure the program's checks against a simulated model
with injected errors on a development set written by the same builder; they are not a real model's
accuracy.

Two sets were not used to write the rules, and they show that the development numbers do not carry over:

- **Held-out synthetic set** (`eval/fineprint/heldout/`, new wordings written after the rules were frozen):
  planted clauses found 17 of 51, false alarms on clean documents 0 of 24, amounts and periods read <!-- claim:fineprint#33 value:17 -->
  correctly 8 of 18, invented quotes shown 0. The recall and value targets are not met; the misses are <!-- claim:fineprint#36 value:8 -->
  listed in the test report and were not tuned away.
- **20 real agreements** (Common Paper, CC BY 4.0; 13 distinct documents, the rest are versions), labeled by
  one annotator in `eval/fineprint/real/labels.json`: labeled clause types found 43 of 49 (document and <!-- claim:fineprint#29 value:43 -->
  type), false alarms on types labeled absent 4 of 111, labeled notice periods read correctly 5 of 14. <!-- claim:fineprint#31 value:4 -->
  Four of the eight clause types do not occur in these agreements, so their recall cannot be judged there.

`check.sh` gates the development set, the injections, the long document and invented quotes everywhere; the
held-out and real-document recall and value targets are reported, never gated (`REPORTED_NOT_GATED` in
`run.py`), so a miss there stays published as a miss. Wall-clock times are printed by `run.py` and never
written to the published files, so two runs leave them byte-identical. The page's first screen shows these
numerators and denominators, read from the evidence files (`POST /fineprint/evaluation`), or "Pending
evaluation" when a file is missing.

## Run

```bash
python3 -W ignore -m unittest discover -s tests -p 'test_fineprint_*.py'
python3 eval/fineprint/gen.py          # regenerate the synthetic set (seeded)
python3 eval/fineprint/run.py          # run every batch, write evidence and test-report.md
sh eval/fineprint/check.sh             # exits non-zero if a measurable target is not met
```

See also [data-dictionary.md](data-dictionary.md), [versions.md](versions.md), [failures.md](failures.md)
and [runbook.md](runbook.md).
