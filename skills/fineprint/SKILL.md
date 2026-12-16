---
name: fine-print
description: Read a contract or terms document page by page and flag eight kinds of clauses to check (automatic renewal, cancellation requirements, early termination fees, deposit deductions, unilateral price increases, data sharing or sale, arbitration or class-action waivers, liability waivers), each with the exact original quote, its page, line and character range, what triggers it, what happens, and what to ask next. Use when someone asks what a contract, membership, lease, service plan or terms page commits them to, how to cancel, or what to ask before signing. It only flags; it never says a contract or clause is valid, invalid or enforceable, and signing or disputing is the person's decision.
---

# Fine Print

Fine Print reads a document page by page. A model proposes a clause type and a location;
the program then checks that the quote is in the original text at that place, keeps the page,
line, column and character range, and reads amounts, periods and units from the original
sentence. A proposal whose quote is not in the text is dropped and counted, so every quote
you relay is verbatim.

Offline, the model is **simulated** (`decisionkit.core.simmodel`) and scanned pages are read by
**simulated recognition** (`decisionkit.core.simocr`, text embedded in demo images). Say so
when you relay a result. All sample documents, companies and addresses are fictional.

## Statuses

| status | meaning |
|---|---|
| `partial` | at least one page was not read (missing or unreadable scan); `unread_pages` lists them first |
| `to_verify` | more than one reading of a value, an addendum that replaces a section, conflicting clauses, or a missing attachment; both passages are shown |
| `to_confirm` | something must come from the person, such as the renewal date, before a reminder or a firm deadline |
| `to_check` | clauses were found and located; read each card |
| `no_flags` | none of the eight kinds was found in the pages read (this says nothing about pages not read) |

Card statuses use the same words; `negated` passages ("does not apply") are listed apart. A sentence that
says a clause does not apply and then makes an exception ("We do not sell your personal information, except to
our advertising partners.") is a card marked `to_verify`, never `negated`: the exception is the term to check,
and the card's `negation_exception` field quotes it. Amounts written as "250 dollars" or "USD 250" are read;
an amount written only in words ("two hundred fifty dollars") is shown with its reading and marked `to_verify`.

## Rules you must keep when you relay a result

- Never say a contract or clause is valid, invalid, legal, illegal, enforceable or fair. Say
  what the clause says, where it is, and what to ask. Signing, cancelling and disputes are the
  person's decision; relay `data.disclaimer`.
- List unread pages first (`data.unread_pages`) and ask the person to upload them and run again.
- Quote the original (`cards[].quote`) with its page and section; never paraphrase a quote.
- When a card's `ask_next` includes a date question, do not state a deadline or create a
  reminder until the person gives the date. A reminder needs sign-in; an `.ics` file is always offered.
- When a value has more than one reading (`to_verify`), ask which one is meant; do not pick.
- When a card cites an addendum, a definition or another passage, mention both places.

## Scripts

Every script runs the toolkit in-process with `decisionkit.sdk.Client()` (falling back to Fine
Print alone if another product cannot load) and prints JSON: `skill_output` holds the cards with
quote locations, unread pages, questions, billing and the envelope (`result_id`, `status`,
`rule_version`, `checked_at`, `missing`).

```bash
python3 skills/fineprint/scripts/demo.py                                   # page-4 demo, no key
python3 skills/fineprint/scripts/review.py --sample gym --export markdown  # review + questions to ask
python3 skills/fineprint/scripts/review.py --file contract.txt --pages 1-10 --full
python3 skills/fineprint/scripts/compare.py --a-sample service-plan-v1 --b-sample service-plan-v2
```

`--file` accepts .txt, .md, .html and the demo .png scans. Form feeds in a text file separate
pages; without them, pages are simulated at 3,000 characters each and labeled so. One document
of up to 50 pages is one review unit (`skill_output.billing`). Exit code 0 means the call ran;
read `status` for the outcome; 2 is an input problem (including a `--file` or `--text-file` that does not exist
or cannot be read, printed as `{"error": "input", "message": ...}`), 3 another refusal.
