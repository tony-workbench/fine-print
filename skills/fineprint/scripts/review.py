#!/usr/bin/env python3
"""Review a contract (POST /clauses/review, purpose review_clauses) and print the structured Skill output.

Examples:
  python3 skills/fineprint/scripts/review.py --sample page4-demo
  python3 skills/fineprint/scripts/review.py --file contract.txt --pages 1-10 --export markdown
"""
from __future__ import annotations

import argparse

from _client import call, client, document_payload, run, skill_view


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--sample", help="page4-demo, gym, service-plan-v1, service-plan-v2 or long (all fictional)")
    ap.add_argument("--file", help=".txt, .md, .html or a demo .png scan")
    ap.add_argument("--text-file", help="plain text; form feeds separate pages")
    ap.add_argument("--pages", help="page range such as 1-10")
    ap.add_argument("--renewal-date", help="YYYY-MM-DD, only if the person gave it")
    ap.add_argument("--export", choices=("markdown", "json"), help="also export the questions to ask before signing")
    ap.add_argument("--full", action="store_true", help="include the full result envelope with evidence")
    a = ap.parse_args()
    c = client()

    def go():
        body = document_payload(a)   # inside run(): an unreadable --file is a JSON input error, exit 2
        if a.pages:
            body["page_range"] = a.pages
        if a.renewal_date:
            body["renewal_date"] = a.renewal_date
        r = call(c, "POST", "/clauses/review", body, "review_clauses")
        out = {"skill_output": skill_view(r)}
        if a.export:
            out["export"] = call(c, "POST", "/fineprint/questions/export", {"result_id": r["result_id"], "format": a.export}, "export_questions")
        if a.full:
            out["result"] = r
        return out
    return run(go)


if __name__ == "__main__":
    raise SystemExit(main())
