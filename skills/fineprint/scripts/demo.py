#!/usr/bin/env python3
"""The page-4 demo with no key: the written-cancellation clause, its card, and what to confirm."""
from __future__ import annotations

from _client import call, client, run, skill_view


def main() -> int:
    c = client()

    def go():
        r = call(c, "POST", "/clauses/review", {"sample": "page4-demo"}, "review_clauses")
        v = skill_view(r)
        v["demo_card"] = next(x for x in v["cards"] if x["type"] == "cancellation")
        return {"skill_output": v}
    return run(go)


if __name__ == "__main__":
    raise SystemExit(main())
