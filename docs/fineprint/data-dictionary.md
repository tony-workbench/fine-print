# Fine Print data dictionary

All results use the shared Result envelope (`decisionkit/core/envelope.py`): `result_id`, `product`
(`fineprint`), `status`, `data`, `evidence`, `missing`, `rule_version`, `checked_at`, `input_digest`,
`supersedes`, `stale`, `sources`. This page lists what Fine Print puts in `data` and how it fills the
shared fields.

## Statuses

| Status | Meaning |
|---|---|
| `partial` | at least one requested page was not read (missing page or unreadable scan) |
| `to_verify` | a value has more than one reading, an addendum replaces a section, clauses conflict, or an attachment is missing |
| `to_confirm` | something must come from the user (for example the renewal date) before a reminder or a firm deadline |
| `to_check` | clauses were found and located; read each card |
| `no_flags` | none of the eight types was found in the pages read; says nothing about pages not read |
| `needs_input` | (reminders) the reminder needs sign-in to be saved; the `.ics` file is still returned |
| `ok` | (reminders, links) the confirmed action was saved |

Card statuses use `to_check`, `to_verify` and `to_confirm`. Colored statuses on the web page always carry text.

## Review result `data`

| Field | Type | Meaning |
|---|---|---|
| `document_ref`, `document_title`, `document_version`, `document_version_id` | str/int | the stored document and the version reviewed (`ref@vN`) |
| `fictional` | bool | true for the built-in samples |
| `doc_type` | str | for example `service_contract`, `gym_membership`, `service_plan`, `software_subscription`, `lease`, `contract` (used for labels and to-do titles) |
| `summary` | str | one line: cards, pages, pages not read, missing attachments |
| `unread_pages` | int[] | pages not read; also one blocking `missing` entry each |
| `page_register[]` | obj | `page`, `kind` (`text`, `scan`, `missing`), `read`, `simulated` (recognition), `chars`, `note` |
| `pages_reviewed`, `pages_not_requested` | int[] | pages inside and outside `page_range` |
| `cards[]` | obj | one flagged clause (below) |
| `negated[]` | obj | passages that name a clause type but say it does not apply ("does not renew automatically") |
| `conflicts[]` | obj | two passages that disagree (for example an addendum replacing a section); both quotes are evidence |
| `missing_attachments[]` | obj | `label` (for example `Exhibit B`), `status`, `references[]` (`page`, `evidence`, `text`), `note` |
| `questions[]` | obj | `question`, `card_id`, `type`, `page`, `section`: what to ask before signing |
| `counts_by_type` | obj | cards per clause type |
| `verification` | obj | counters of the checks: `proposed`, `accepted_as_is`, `relocated`, `page_corrected`, `type_corrected`, `negation_corrected`, `dropped_not_verbatim`, `dropped_ambiguous_location`, `dropped_no_clause_words`, `added_from_rule_scan`, `model_values_ignored`, `dropped[]`, `dropped_unverified_evidence`, `quotes_shown_not_verbatim` (always 0; a non-zero value pauses the capability) |
| `processing` | obj | `pages_requested`, `pages_sent_to_model`, `pages_reused_from_cache`, `model_calls`, `retries`, `model_note`, `rules_only_rerun`, `note` |
| `billing` | obj | `plan` (`per_document`), `trial_price_usd`, `unit` (one document up to 50 pages), `pages`, `units`, `trial_total_usd`, `over_limit`, `note` (nothing is charged in this build) |
| `disclaimer` | str | flags only; no judgement of validity; signing and disputes are the user's decision |
| `simulated` | obj | labels for the simulated model and recognition |
| `inputs` | obj | user inputs that shaped the result (`renewal_date`, `page_range`) |

### Card

| Field | Meaning |
|---|---|
| `card_id` | stable within a result (`c1`, `c2`, ...) |
| `type`, `type_label` | one of the eight clause types and its label |
| `status` | `to_check`, `to_verify`, `to_confirm` |
| `summary` | plain restatement built from the quote's own words and values |
| `trigger`, `consequence` | what sets it off and what happens |
| `ask_next[]` | questions to confirm (for example "Which page has the renewal date?", "Does email count as writing?") |
| `checks` | type-specific checks; renewal and cancellation: `cycle`, `notice_method`, `recipient`, `days_ahead`, `exception_window`; fees and deposits: `amount_or_formula`, `trigger`, `cap`, `refundable_part`; price increase and data sharing: `notice_period`, `user_choice`, `data_types`, `recipients`; arbitration and liability: `who_covered`, `exclusions`, `opt_out`, `referenced_documents`. A check is `null` when the text does not say it |
| `values.amounts[]`, `values.periods[]` | each `value`, `readings[]` (more than one reading makes the card `to_verify`), `unit`, `qualifier` (for example business day), `text`, `range`, `role`, `from` (`sentence` or a neighbouring sentence) |
| `quote`, `locator` | the verbatim original and its `page`, `line`, `col`, `page_end`, `line_end`, `col_end`, `section`, `section_title`, `page_char_start` |
| `page`, `page_end`, `section`, `section_title`, `attachment` | where the clause is |
| `evidence[]` | indexes into the envelope `evidence` list (first one is the clause itself) |
| `exceptions[]` | exceptions or conditions read with the clause, also across a page break (`text`, `page`, `evidence`) |
| `definitions[]`, `related[]` | defined terms and related passages used to read the clause |
| `reasons[]`, `origin` | why the card is `to_verify`/`to_confirm`; `model, checked` or `rule scan (the model missed it)` |
| `negation_exception` | present when the sentence says the clause does not apply and then makes an exception: the exception text (the card is then `to_verify` and asks about it first) |
| `reminder_plan` | `status` (`needs_date`, `needs_confirmation` with `candidate_dates`, `ready_to_confirm`, `invalid_date`), `why`; never a firm reminder without a date basis |

## Evidence

Every document evidence item has `source` `fineprint:<document_ref>`, `kind` `document`, the verbatim
`quote`, `version` `<ref>@v<N>:<digest prefix>`, `text_range` (character offsets in the stored text),
`digest`, `permitted_use` `user_private`, and a `locator` (page, line, column, section, `role`). Text from a
scanned page carries the note "text from simulated recognition of a scanned page". User inputs are
evidence with `kind` `user_input` (for example the renewal date the user entered).

## Missing

`page_<n>` (page not read, blocking), the attachment label (blocking), `<card_id>.anchor_date` (date
needed for a reminder), `rule.<type>` (a clause-type check switched off by the operator), and for
reminders `anchor_date`, `confirm`, `sign_in`.

## Stored records

| Kind | Body |
|---|---|
| `document` | `document_ref`, `title`, `doc_type`, `fictional`, `permitted_use`, `versions[]` (version, digest, blob, pages, label, page blobs) |
| `page_proposals` | per page and page-text digest: the checked model proposals with page-relative offsets (cache; key `<ref>:<digest>:sim-1`) |
| `subscription_record` | the local stand-in for a Subscription Finder record (consent only) |
| `subscription_link` | accepted link: subscription, document reference, `contract_version_kept`, notice method and days, `dossier_id` (the purchase folder made by the link), `notice_proofs[]` (each with the `blob_id` of the notice-proof file) |

Blobs: the original bundle, each page's text or image, and notice-proof files. One purge deletes all of them
(the notice-proof files stay only with `keep_linked: true`).

## Purge response

`deleted` (counts: `blobs`, `results`, `records`, `linked_records`, `notice_proof_files`, `reminders`, `todos`,
`search_index`, `handoffs`, `dossiers`, `idempotency`, `events`), `kept_linked_records[]` (`record_id`, `kind`,
`contract_fields`, `notice_proof_files`, `purchase_folders`, `why`), `kept_not_from_contract[]` (the imported
subscription record), `remaining_traces` (counts: `blobs`, `results`, `evidence`, `search_index`, `records`,
`linked_records`, `notice_proof_files`, `dossiers`, `todos`), `complete` (true only when every count is 0),
`summary`, `note`.

## Metrics

Written with the ledger's standard kinds (`decisionkit/core/ledger.py`): `task_completed` (`kind` review,
batch or reminder, `status`, `pages`), `next_use` (`kind`, `earlier_results`), `payment` (`plan`, `units`,
`amount_minor`, `currency`, `simulated: true`, `note`; first review of a document only, nothing charged).
No document reference or contract text is stored in a metric.

## Evaluation files

`eval/fineprint/data/dataset-v1.json`: `dataset_version`, `seed`, `documents[]` with `id`, `set`
(`planted`, `clean` or `injection`), `title`, `pages[]`, `truth` (clause type, quote, page, amounts and periods).
`eval/fineprint/heldout/sentences.json`: the held-out planted sentences with their truth, hard negatives, filler
and providers; `freeze.json`: digests of the held-out file, the rule files and the real labels, and the order of
work. `eval/fineprint/real/labels.json`: per file and clause type, `present` and `instances[]` (`section`,
`fragment` of the plain text, optional `periods`), plus the labeling `method`. `eval/fineprint/regression.json`:
append-only `entries[]` (`n`, `source`, `state` fixed or open, `sentence`, `expect`).
`evidence/fineprint/<batch>.json` follows the shared evidence shape; `claims.json` lists every published
number with the file and path it comes from.
