#!/usr/bin/env python3
"""Compare two versions of a contract clause by clause (POST /fineprint/compare, purpose compare_versions).

  python3 skills/fineprint/scripts/compare.py --a-sample service-plan-v1 --b-sample service-plan-v2
  python3 skills/fineprint/scripts/compare.py --a-file old.txt --b-file new.txt
"""
from __future__ import annotations

import argparse
import types

from _client import call, client, document_payload, run


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--a-sample", default=None)
    ap.add_argument("--b-sample", default=None)
    ap.add_argument("--a-file")
    ap.add_argument("--b-file")
    a = ap.parse_args()
    c = client()

    def go():
        side_a = document_payload(types.SimpleNamespace(sample=a.a_sample or "service-plan-v1", file=a.a_file, text_file=None))
        side_b = document_payload(types.SimpleNamespace(sample=a.b_sample or "service-plan-v2", file=a.b_file, text_file=None))
        r = call(c, "POST", "/fineprint/compare", {"a": side_a, "b": side_b}, "compare_versions")
        d = r["data"]
        return {"skill_output": {"status": r["status"], "headline": d["headline"], "summary": d["summary"],
                                 "clauses": [{"change": x["change"], "type": x["type"], "detail": x["detail"],
                                              "a": x["a"] and {"page": x["a"]["page"], "quote": x["a"]["quote"]},
                                              "b": x["b"] and {"page": x["b"]["page"], "quote": x["b"]["quote"]}} for x in d["clauses"]],
                                 "next_step": d["next_step"], "disclaimer": d["disclaimer"],
                                 "envelope": {k: r[k] for k in ("result_id", "status", "rule_version", "checked_at", "missing")}}}
    return run(go)


if __name__ == "__main__":
    raise SystemExit(main())
