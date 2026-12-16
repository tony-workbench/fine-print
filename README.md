# Fine Print

**Reads a contract page by page and flags renewals, fees, notice periods and waivers, each with its exact quote.**

| You give it | It gives back |
|---|---|
| a contract or terms (PDF, photo or text) | page-by-page cards for renewals, fees, notice periods and exceptions, each with its quote, and questions to ask before signing |

Fine Print is one of five small tools that check a purchase before and after you buy. Each tool is its own repository and runs on its own; this one needs none of the others. They pass a purchase along only as a hand-off file that you download from one tool and open in the next, after saying yes in both (see "Works with the other tools").

Everything in this repository runs offline with the Python standard library. The model is a seeded local stand-in, the stores, sellers and products are fictional (`.example` domains), and every number below comes from a stored run that `python3 -m decisionkit validate` checks.

---

## Quick start

Requirements: Python 3.9 or newer and a web browser. No account, no API key, no network, nothing to install.

```bash
python3 -m decisionkit.fineprint demo   # the tool's own demo
python3 -m decisionkit demo      # the shared purchase case, the part this tool does
python3 -m decisionkit serve     # web app at http://127.0.0.1:8765/ ("What do you have?")
```

In the web app, the sample at /fineprint/?sample=page4-demo (a service contract) gives a full result without signing in.

Fine Print has a command line (`python3 -m decisionkit.fineprint --help`), a web page, an HTTP API, a Python SDK call (`decisionkit.sdk.Client`) and an agent Skill (`skills/fineprint/SKILL.md`). Data is kept in `./.dk-data` unless `DK_HOME` points elsewhere. More: `docs/fineprint/README.md` and the rest of the delivery pack in `docs/fineprint/`.

## How it works

1. **The model proposes, the program decides.** Every suggestion must quote the source text exactly; the program re-reads that range, recomputes the value with fixed rules and drops anything it cannot find.
2. **Uncertain means "to confirm", never a guess.** Missing or ambiguous facts give the earliest safe answer or a question, not a confident one.
3. **One purchase, one record.** Results are kept in a purchase record (`/dossier/`, "Your purchases and links"). Moving fields to another tool needs your yes, carries only the fields you saw, and unlinking leaves the originals alone.
4. **You stay in charge.** Results come first; sign-in is asked for only to save, sync or set reminders.
5. **Deletion holds.** Deleting a document removes the original and everything derived from it, and writes a tombstone so a restored backup does not bring it back.

More: `docs/architecture.md`.

## Works with the other tools

The five tools were planned as one path for one purchase: Haggle checks the quote, Fine Print reads its terms, Store Policy Book finds the store's rules, Return By sets the return dates and Recall Check checks the label. Here each tool is its own program, and what one tool hands to the next travels as a hand-off file (`decisionkit-handoff/1`): the fields you confirmed, the tool they came from, and a digest of the fields. Nothing of that path is lost by the split.

What Fine Print can hand on, and only after you accept the link:

| To | Fields carried | So that you can |
|---|---|---|
| [Return By](https://github.com/tony-workbench/return-by) | `document_ref`, `renewal_clause_page`, `cancel_notice_days` | keep the contract's notice period next to the order |
| a subscription record (Subscription Finder, a local stand-in) | `document_ref`, `document_version`, `notice_method`, `cancel_notice_days` | keep the contract version and notice proof with the subscription |

What Fine Print can take from another tool's hand-off file:

| From | Fields read | Used for |
|---|---|---|
| [Haggle](https://github.com/tony-workbench/haggle) | `seller_id`, `item_title`, `quote_version`, `contract_ref` | read the service terms that come with the quote |

How: on "Your purchases and links" (`/dossier/`), an accepted link has a **Download hand-off file** button (`GET /links/<id>/export`). In the receiving tool, open that page's **Bring a hand-off from another tool** form (`POST /handoffs/import`), choose the file and say yes again: the receiver reads only the listed fields, checks the digest, and starts or extends a purchase record there. A file whose fields were changed, or that names another tool, is refused (`tests/test_handoff_file.py`).

The shared purchase case (a fictional coffee machine with a service plan, the plan's case A) runs across the five repositories this way. The files it passes are committed in `handoffs/`: the file this repository writes is checked byte for byte against the committed copy, and the files it reads are the ones the sending repository writes (`tests/test_integration.py`, step 4 of `./verify.sh`). The home page's router still knows the other four tools and links to their repositories.

The other tools: [Haggle](https://github.com/tony-workbench/haggle), [Store Policy Book](https://github.com/tony-workbench/store-policy-book), [Return By](https://github.com/tony-workbench/return-by), [Recall Check](https://github.com/tony-workbench/recall-check). All five in one program, as first built: [consumer-decision-toolkit](https://github.com/tony-workbench/consumer-decision-toolkit).

## Measured results

All on synthetic data with the simulated model unless the row says otherwise. The evaluation is `sh eval/fineprint/check.sh`; two runs write byte-identical evidence.

| Check | Result | Evidence |
|---|---|---|
| Planted clauses on synthetic contracts | 80 of 80 found, 0 of 40 clean documents with a false alarm <!-- claim:fineprint#0 value:80 --> <!-- claim:fineprint#3 value:0 --> | `evidence/fineprint/planted-clean-v1.json` |
| Held-out synthetic set written after the rules | 17 of 51 found, 0 of 24 false alarms <!-- claim:fineprint#33 value:17 --> <!-- claim:fineprint#35 value:0 --> | `evidence/fineprint/heldout-v1.json` |
| 20 real public agreements (CC BY 4.0), one annotator | 43 of 49 labeled clause types found; notice periods read right 5 of 14 <!-- claim:fineprint#29 value:43 --> <!-- claim:fineprint#32 value:5 --> | `evidence/fineprint/real-v1.json` |
| Invented quotes shown on real documents | 0 <!-- claim:fineprint#21 value:0 --> | `evidence/fineprint/real-v1.json` |

The plan's thresholds are targets, not results. Fine Print falls short of its recall target on the held-out set and on real documents; the misses are listed in `docs/fineprint/failures.md` and are reported, not hidden.

Simulated, and labelled so wherever it appears: the model and the OCR step (local stand-ins), official sources and store pages (recorded or generated), payments (sandbox ledger), notifications (local outbox), PostgreSQL and object storage (SQLite and a folder). `docs/verification.md` lists every plan item that applies here as Met, Simulated or Not doable here.

## Development

```bash
./verify.sh                                        # everything below, with a PASS/FAIL summary; exits non-zero on any failure
PYTHONPATH=. python3 -m unittest discover -s tests # unit and integration tests
sh eval/fineprint/check.sh     # the evaluation
python3 -m decisionkit validate                    # every claimed number against its evidence file
python3 -m decisionkit drills                      # the launch drills that apply to this tool
python3 -m decisionkit ops --help                  # status, switches, jobs, backup and restore
```

Pages in a real browser (macOS with Google Chrome; other systems: set `CHROME`): `./run_on_mac.sh` checks the checkout, runs `./verify.sh`, then `scripts/screens.py` opens all 7 pages at a 1440 x 900 page and fails a page on any script error, failed request, error box, leftover "Loading", broken text (including a stray "null"), missing part, overflow, cut-off text, text under 12 px, text or labels drawn over other text or boxes, values cut off in their inputs, text squeezed to a word or two per line, dates or codes split across lines, tables sticking out of their panel, a page that scrolls by itself while loading, or a blank screenshot. Pictures and the report land in `.mac-run/screens/` (`.mac-run/screens/report.json`). Without Chrome, `tests/mac_dry_run.py` runs that whole script against a stand-in browser built on jsdom (needs Node 18+ and `FAKE_CHROME_NODE_PATH` pointing at a `node_modules` folder with jsdom 25; development only) and writes `evidence/mac-dry-run.json`. Real-browser results are recorded in `docs/verification.md`.

Tech stack: Python standard library (3.9+), plain HTML, CSS and JavaScript, no dependencies. Layout: `decisionkit/` (shared `core/` and `shared/`, the `fineprint/` package), `site/` pages, `skills/fineprint/`, `eval/fineprint/`, `evidence/fineprint/`, `handoffs/`, `tests/`, `docs/`.

## Limits

- Fine Print does not reach its recall target outside the synthetic set it was tuned on (see the table above).
- Its real-document set is 20 public agreements (CC BY 4.0); no other real data is used.
- It only flags clauses to check; it never says a contract is valid, and signing is your decision.
- All stores, sellers, products, quotes and orders are fictional.
- Nothing is sent to a store, a seller, a payment provider or an official service.
- US market only.
- Advice, not legal, financial or safety advice.

More: `docs/verification.md` (every plan item that applies and how it was checked), `docs/decisions.md`, `docs/checklist.md`, `docs/plugin-check.md`, `CHANGELOG.md`.

## Contributing

Open an issue before a larger change, run `./verify.sh` before a pull request, keep every on-screen text in English, and add a claim marker to any new number in the docs.

## License

MIT. See [LICENSE](LICENSE).

Last reviewed: 2026-12-14.
