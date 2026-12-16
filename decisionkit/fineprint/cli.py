"""Command line for Fine Print. Runs locally with no key and no network: the model and recognition are simulated.

  python3 -m decisionkit.fineprint demo                  the page-4 demo: one clause card and what to confirm
  python3 -m decisionkit.fineprint review --sample gym   review a sample (or --file contract.txt / --text-file)
  python3 -m decisionkit.fineprint compare --a service-plan-v1 --b service-plan-v2
  python3 -m decisionkit.fineprint export --sample page4-demo --format markdown
  python3 -m decisionkit.fineprint case-b --anniversary 2027-06-15
  python3 -m decisionkit.fineprint samples
"""
from __future__ import annotations

import argparse
import base64
import json
import sys
import tempfile
from pathlib import Path

from ..core.kit import Toolkit
from . import cases, samples, service


def _kit(home: str | None):
    kit = Toolkit(home or tempfile.mkdtemp(prefix="fineprint-"))
    kit.register(service.PRODUCT)
    return kit, kit.anonymous()["token"]


def _doc_payload(args) -> dict:
    if getattr(args, "file", None):
        p = Path(args.file)
        return {"file_base64": base64.b64encode(p.read_bytes()).decode(), "filename": p.name, "title": p.name}
    if getattr(args, "text_file", None):
        p = Path(args.text_file)
        return {"text": p.read_text(encoding="utf-8"), "title": p.name}
    return {"sample": args.sample}


def _print(obj, as_json: bool):
    if as_json:
        print(json.dumps(obj, indent=2, default=str))


def _show_review(r: dict):
    d = r["data"]
    print(f"{d['document_title']}  [status: {r['status']}]")
    if d["unread_pages"]:
        print(f"Pages not read: {', '.join(map(str, d['unread_pages']))}. Upload them and run the review again.")
    for m in d["missing_attachments"]:
        print(f"Missing: {m['note']}")
    for c in d["cards"]:
        where = f"page {c['page']}" + (f"-{c['page_end']}" if c["page_end"] != c["page"] else "") + (f", section {c['section']}" if c["section"] else "")
        print(f"\n[{c['type_label']}] ({c['status'].replace('_', ' ')}) {where}")
        print(f"  Original: \"{c['quote']}\"")
        print(f"  Card: {c['summary']}")
        for q in c["ask_next"]:
            print(f"  To confirm: {q}")
    for c in d["conflicts"]:
        print(f"\nBoth passages shown: {c['detail']} (pages {', '.join(map(str, c['pages']))})")
    print(f"\n{d['disclaimer']}")
    print("Simulated: " + d["simulated"]["model"])
    print(f"result {r['result_id']} | rules {r['rule_version']}")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python3 -m decisionkit.fineprint", description="Fine Print: flags contract clauses to check, with exact quote locations. "
                                 "It does not judge validity; signing and disputes are your decision.")
    ap.add_argument("--home", help="data folder (default: a new temporary folder)")
    ap.add_argument("--json", action="store_true", help="print the full result envelope as JSON")
    sub = ap.add_subparsers(dest="cmd")
    sub.add_parser("demo", help="page-4 demo with no key: the written-cancellation card")
    sub.add_parser("samples", help="list the fictional samples")
    rv = sub.add_parser("review", help="review a document")
    rv.add_argument("--sample", default="page4-demo", choices=samples.SAMPLES)
    rv.add_argument("--file", help="a .txt, .md, .html or demo .png file")
    rv.add_argument("--text-file", help="a plain-text file; form feeds separate pages")
    rv.add_argument("--pages", help="page range, e.g. 1-10")
    rv.add_argument("--renewal-date", help="YYYY-MM-DD, if you know it")
    cp = sub.add_parser("compare", help="compare two versions clause by clause")
    cp.add_argument("--a", default="service-plan-v1", choices=samples.SAMPLES)
    cp.add_argument("--b", default="service-plan-v2", choices=samples.SAMPLES)
    ex = sub.add_parser("export", help="export the questions to ask before signing")
    ex.add_argument("--sample", default="page4-demo", choices=samples.SAMPLES)
    ex.add_argument("--format", default="markdown", choices=("markdown", "json"))
    cb = sub.add_parser("case-b", help="gym contract: cancellation rule, anniversary, reminder (.ics), optional link")
    cb.add_argument("--anniversary", default="2027-06-15")
    args = ap.parse_args(argv)
    if not args.cmd:
        ap.print_help()
        return 0
    kit, tok = _kit(args.home)
    if args.cmd == "samples":
        for s in samples.SAMPLES:
            print(s)
        return 0
    if args.cmd == "demo":
        r = kit.call(tok, "POST", "/clauses/review", {"sample": "page4-demo"}, "review_clauses")
        if args.json:
            _print(r, True)
            return 0
        c = next(c for c in r["data"]["cards"] if c["type"] == "cancellation")
        print("Fine Print demo (fictional contract, simulated model, no key)\n")
        print(f"Pages not read: {', '.join(map(str, r['data']['unread_pages'])) or 'none'}")
        print(f"Page {c['page']}, section {c['section']}, line {c['locator']['line']}:")
        print(f"  Original: \"{c['quote']}\"")
        print(f"  Card: {c['summary']}")
        print(f"  Status: {c['status'].replace('_', ' ')} (no firm reminder without a date basis)")
        for q in c["ask_next"]:
            print(f"  To confirm: {q}")
        print(f"\n{r['data']['disclaimer']}")
        return 0
    if args.cmd == "review":
        payload = _doc_payload(args)
        if args.pages:
            payload["page_range"] = args.pages
        if args.renewal_date:
            payload["renewal_date"] = args.renewal_date
        r = kit.call(tok, "POST", "/clauses/review", payload, "review_clauses")
        _print(r, True) if args.json else _show_review(r)
        return 0
    if args.cmd == "compare":
        r = kit.call(tok, "POST", "/fineprint/compare", {"sample_a": args.a, "sample_b": args.b}, "compare_versions")
        if args.json:
            _print(r, True)
        else:
            for row in r["data"]["clauses"]:
                print(f"- {row['change']}: {row['detail']}")
            print(r["data"]["next_step"])
        return 0
    if args.cmd == "export":
        r = kit.call(tok, "POST", "/clauses/review", {"sample": args.sample}, "review_clauses")
        e = kit.call(tok, "POST", "/fineprint/questions/export", {"result_id": r["result_id"], "format": args.format}, "export_questions")
        print(e["markdown"] if args.format == "markdown" else json.dumps(e["json"], indent=2))
        return 0
    if args.cmd == "case-b":
        tok = kit.sign_in(tok, "case-b-demo")["token"]
        out = cases.case_b(kit, tok, anniversary=args.anniversary, confirm=True)
        if args.json:
            _print({k: v for k, v in out.items()}, True)
            return 0
        c = out["cancellation_card"]
        print(f"Found on page {c['page']}: \"{c['quote']}\"")
        print(f"Card: {c['summary']}")
        rem = out["reminder"]["data"]
        print(f"Anniversary {args.anniversary} (entered and confirmed by you): send notice by {rem['plan']['due_date']}, reminder on {rem['plan']['remind_on']}.")
        print(f"Reminder: {rem['reminder']['status']}. An .ics file is also available ({rem['ics_filename']}).")
        return 0
    return 1


if __name__ == "__main__":
    sys.exit(main())
