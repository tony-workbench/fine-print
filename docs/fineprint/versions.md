# Fine Print version record

| Item | Version | Where |
|---|---|---|
| Rules | `fineprint-rules-1.1.1` | `decisionkit/fineprint/engine.py` `RULE_VERSION`; every result carries it |
| Proposal cache key | `sim-1` | `decisionkit/fineprint/service.py` `_cache_key`; changing the model version invalidates cached page proposals |
| Synthetic dataset | `dataset_version` in `eval/fineprint/data/dataset-v1.json` and in every evidence file (`fineprint-eval-1-<digest>`) | `eval/fineprint/gen.py`, seed 20261213, templates in `eval/fineprint/spec.py` (5 planted templates per type, 2 documents each; 40 clean documents with hard negatives) |
| Real documents | `commonpaper-20-2026-12-13` | `eval/fineprint/real/` (20 unmodified files, sha256 in `manifest.json`, CC BY 4.0) |
| Real-document labels | sha256 recorded in `evidence/fineprint/real-v1.json` `labels` | `eval/fineprint/real/labels.json` (one annotator, method recorded in the file) |
| Held-out set | `fineprint-heldout-1-<digest>` | `eval/fineprint/heldout/sentences.json` (51 planted, 24 clean), frozen in `freeze.json` with the rule-file digests; scored with the copies in `frozen_rules/` |
| Regression set | append-only, `locked_count` and `locked_sha256` in the file | `eval/fineprint/regression.json`, replayed by `tests/test_fineprint_regression.py` |
| Long document | `sample-long-48-pages` | `decisionkit/fineprint/samples.py` (`long`) |
| Samples | page4-demo, page4-demo-page6, gym, service-plan-v1, service-plan-v2, long | `decisionkit/fineprint/samples.py` (all fictional) |
| Simulated model | local SimModel with the injected error rates printed in `docs/fineprint/test-report.md`; evaluation adds a seeded 3% timeout | `decisionkit/core/simmodel.py` (shared), `decisionkit/fineprint/engine.py` `DEFAULT_ERROR_RATES` |
| Simulated recognition | shared simocr (text embedded in demo images) | `decisionkit/core/simocr.py` |

## Changes

- 1.0.0: first version. Eight clause types; per-page processing with a proposal cache; every proposal
  checked against the original text (relocation, page from offset, type words, negation and exceptions
  across page breaks, values read from the sentence); rule scan for missed clauses; page register and
  unread pages first; missing attachments as to-dos; corrections with rules-only rerun; version comparison;
  batch review; question export; reminders with `.ics` only on a user date; one-action purge; optional
  consent-based subscription link; per-document pricing up to 50 pages; per-type rule switches, model
  switch and forged-quote stop condition.
- 1.1.0: a negation followed by an exception in the same sentence is a card "to verify" (P4.7), never "does
  not apply"; amounts with a suffix or prefix currency ("250 dollars", "USD 250") are read and amounts written
  only in words are shown "to verify". Frozen for the held-out set and the real-document labels.
- 1.1.1: negated price sentences ("will not increase") are classified, so a following exception is shown;
  added after held-out scoring because a development injection case failed. The held-out numbers stay those of
  1.1.0 (scored with the frozen copies).
- Before 1.0.0 was frozen, the first evaluation run found misses that led to four general rule fixes
  (recorded in `evidence/fineprint/planted-clean-v1.json` `notes` and in [failures.md](failures.md)).

Rule changes bump `RULE_VERSION`; the evaluation is re-run and `test-report.md` regenerated.
