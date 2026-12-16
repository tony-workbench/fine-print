# Fine Print runbook

## Operate

- Start: `python3 -m decisionkit serve` (web page `/fineprint/`, API under `/api/`). Data lives in `DK_HOME`.
- Health: `python3 -m decisionkit.fineprint demo` must print the page 4 card "To cancel, give written notice
  at least 30 days before renewal.", status "to confirm", the two questions and "Pages not read: 6", and exit 0.
- Evaluation: `sh eval/fineprint/check.sh` re-runs every batch, validates every published number in
  `evidence/fineprint/claims.json`, and exits non-zero on an unmet measurable target (1) or a claim that no
  longer matches its evidence (2).
- Tests: `python3 -W ignore -m unittest discover -s tests -p 'test_fineprint_*.py'`.
- Costs: one `model` unit per page sent to the model, `retry` per retried call, `recognition` per scanned
  page, recorded in the shared cost ledger. Pricing is per document up to 50 pages (`data.billing`); nothing
  is charged in this build.

## Pause (kill switch)

| Switch | Effect |
|---|---|
| `capability:fineprint` | every Fine Print endpoint refuses with `Paused`; stored documents and results stay |
| `rule:fineprint.<type>` (for example `rule:fineprint.price_increase`) | that clause type is not shown; each result lists it in `missing` as switched off |
| `source:fineprint-model` | the model is not called; reviews show the rule scan only, with a note in `processing.model_note` |

```python
from decisionkit.core import controls
controls.switch_off(kit.db, "capability:fineprint", "operator: reason")
controls.switch_on(kit.db, "capability:fineprint")
controls.switch_off(kit.db, "rule:fineprint.price_increase", "operator: false alarms reported")
controls.switch_off(kit.db, "source:fineprint-model", "operator: model provider down")
```

Pausing never deletes data. Reminders already scheduled stay; users can still download their `.ics` files.

## Stop conditions (automatic pause, plan p.12)

| Condition | Where it fires |
|---|---|
| `forged_quote` | before a review result is built, a card whose quote is not exactly in the stored document text pauses `capability:fineprint` and nothing is shown |
| `unknown_rule_as_deadline` | not reachable by design: a reminder is created only from a date the user entered and confirmed; a card without a date basis stays `to_confirm` |

Also stop and review by hand if any of these is reported: a result calling a contract or clause valid,
invalid or enforceable; data from another workspace in a result; a reminder created without the user's
confirmation.

## Resume

```python
controls.resume(kit.db, "capability:fineprint", {
    "impact_review": "<which workspaces and results showed the problem>",
    "fix": "<change that removes the cause; bump RULE_VERSION if rules changed>",
    "independent_retest": "<who re-ran sh eval/fineprint/check.sh and the tests, and the result>",
    "user_correction": "<what users were told, which results were re-run, or 'not_needed: reason'>",
})
```

## Recover

- Wrong value or page text: the user corrects it on the result (`/results/<id>/correct`); the old result is
  marked stale, only the rules rerun on unchanged pages, and the changes are listed.
- Missing page or exhibit: upload it as a new version (`/fineprint/documents` with `document_ref`), then
  review again.
- Model failures: two attempts per review, then the rule scan alone with a note. Persistent failures:
  switch `source:fineprint-model` off.
- Delete everything for a document: `POST /fineprint/purge` with `confirm: "purge"`; check
  `remaining_traces` is all zero and `complete` is true. If the user chose `keep_linked: true`, the kept
  links and notice-proof files are listed in `kept_linked_records`; a second purge of the same
  `document_ref` removes them. Workspace deletion removes Fine Print data with the rest.
- Metrics (plan p.11): each review and batch records `task_completed`; a review in a workspace that already
  has a Fine Print result records `next_use`; the first review of a document records a simulated `payment`
  at the per-document trial price (nothing is charged; `simulated: true`). Refunds do not apply: no payment
  is taken. Values never hold a document reference, because the metrics table is kept after a purge.
- Regression set: `eval/fineprint/regression.json` is append-only; `tests/test_fineprint_regression.py`
  replays it. Add a case by appending an entry; never edit or remove one.
- Held-out set: `eval/fineprint/heldout/` is frozen (`freeze.json`); it is scored with the verbatim rule
  copies in `frozen_rules/`. Never tune rules on it; after a rule change write a new held-out set.
- Rules changed: bump `RULE_VERSION`, run `python3 eval/fineprint/run.py`, commit the regenerated evidence
  and `test-report.md` together. Run `sh eval/fineprint/check.sh` twice and check the published files did
  not change between the runs.
