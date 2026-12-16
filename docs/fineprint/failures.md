# Fine Print failures and limits

Failures found while building and evaluating Fine Print, what was done, and what is still open. Counts
come from `evidence/fineprint/*.json`; this page does not add numbers of its own.

## Found by the evaluation and fixed

The first run of `eval/fineprint/run.py` on the synthetic set missed some targets. The causes, all in the
rules (stage `rule` or `extraction` in the evidence failure list), and the general fixes:

| Cause | Fix (general, not per sample) |
|---|---|
| "release ... claims" with more than a few words between the verbs was not read as a liability waiver, and a waiver sentence broken by a page break lost its match | the release pattern allows a gap of up to 10 words; whitespace (including the line break of a page boundary) is normalized before a sentence is classified |
| "Nothing in this agreement requires arbitration" raised an arbitration card | added that negation form to the arbitration negations |
| "60 days' written notice" and "30 days in advance" were not read as notice periods | the period pattern accepts a possessive suffix and "in advance" / "notice" anchors |
| a sentence with a cap and a fee, or two periods, kept only the first value | every amount and period of the sentence is kept, with a role (`mentioned` for the ones that are not the main value) |
| "business days" and "working days" were compared as different units by the runner | both are compared as the qualifier `business day` |

After these fixes the runner reports every development target met; see [test-report.md](test-report.md). The
first run's evidence was overwritten and is not republished. Because the same builder wrote the templates
and the rules, the synthetic set is a development set, not a held-out test.

## Found by the audit and fixed (rules 1.1.x)

| Problem | Fix |
|---|---|
| A negation followed by an exception in the same sentence ("We do not sell your personal information, except to our advertising partners.") was filed as "does not apply" | when an exception word (except, unless, other than, excluding, save for, but for, apart from) follows the negation, the clause is shown as a card marked "to verify", with the exception quoted and asked about first; injection cases and regression entries replay it |
| "250 dollars", "USD 250" and amounts written only in words were not read | suffix and prefix currency are read; an amount written only in words is shown with its reading and marked "to verify" |
| "The monthly price will not increase ..., other than ..." never reached the classifier (found by a development injection case after held-out scoring) | negated price sentences are classified, so the exception rule applies; held-out numbers stay those of the frozen rules |
| Purge left the subscription link, the notice-proof file and the purchase folder made for the link | purge deletes them, or keeps them only on `keep_linked: true` and then lists and counts them |
| `review.py --file` with a missing file printed a traceback (exit 1) | it prints `{"error": "input", ...}` and exits 2, as SKILL.md says |
| Published evidence held wall-clock times, so two runs differed | times are printed to stdout only |

## Found in the code and fixed

| Problem | Fix |
|---|---|
| Reading a page range as a list gave the engine a list it could not parse | ranges are passed as text (`"1-10"`, `"3,5"`) or a two-number list |
| The "page 6 added" sample came in a different shape from uploads | it uses the same `{"pages": [...]}` shape |
| A model answer that could not be read raised a plain `ValueError` and stopped the review | it raises `ModelMalformed`, counted with timeouts: up to 2 attempts, then the rule scan alone with a note |
| After sign-in the old token was used and calls failed | the token returned by sign-in is used |

## Comparison failures (by design)

`evidence/fineprint/comparison-v1.json` lists every planted clause the prompt-only side did not show, with a
trace (redacted input, model extraction, evidence location, rule decision, final display). They are the
measured cost of showing the model's proposals unchecked, not defects of Fine Print.

## Known limits (not fixed here)

- **Simulated model and recognition.** No real model or OCR runs. The numbers measure how well the checks
  catch injected errors; a real model's errors may differ.
- **The rules match the wordings they were written for.** On the held-out synthetic set (new wordings,
  scored with the rules as frozen) 17 of 51 planted clauses are found; on the 20 real agreements 43 of 49
  labeled clause types are found, with 4 false alarms on 111 types labeled absent and 5 of 14 labeled <!-- claim:fineprint#32 value:5 -->
  notice periods read. Misses include renewal wording such as "rolls over" or "extended automatically",
  deposits phrased as "taken out of" or "hold back from", sharing phrased as "passed to" or "sold to ...
  brokers", liability limits on the real service-level and data-processing agreements, and notice periods
  such as "following 30 days notice". Each miss is listed in the test report and the open ones are in the
  regression set; none was tuned away, because a fix would make the held-out set no longer held-out.
- **Real-document labels have one annotator.** No second annotator, so agreement is not measured. The
  templates are business-to-business forms, only 13 of the 20 files are distinct documents, four clause
  types never occur in them, and page numbers on them are simulated (3,000 characters per page).
- **English only, pattern rules.** Clauses phrased in ways the patterns do not know are found only if the
  model proposes them with a verbatim quote; a clause both miss is not shown. The rule scan is a floor, not
  a guarantee.
- **No legal judgement.** Fine Print never says whether a clause is valid or enforceable; a flagged clause
  may be harmless and an unflagged one may matter.
- **Dates.** A reminder needs a date the user enters and confirms; dates written in words or as a rule
  ("the anniversary of the start date") are shown as questions, not computed.
- **Web page.** Checked with `node --check` and served over HTTP by the toolkit server; not driven in a real
  browser in this build.
- **Purge.** The shared purge helper leaves search-index, idempotency, handoff and event rows, and knows
  nothing of subscription links, notice-proof files or purchase folders; Fine Print deletes them directly
  and reports `remaining_traces`. The purchase-folder row it deletes is not written to the tombstone log,
  so a restored backup could bring an empty folder back (a core change is requested).
