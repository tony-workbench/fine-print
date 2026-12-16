"""Shared helper for the Fine Print skill scripts: an in-process client and structured JSON output."""
from __future__ import annotations

import base64
import json
import os
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".."))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)


def client():
    """decisionkit.sdk.Client() in-process; falls back to Fine Print alone if another product cannot load."""
    from decisionkit.sdk import Client
    try:
        return Client()
    except (ImportError, AttributeError, ValueError) as exc:
        from decisionkit.core.kit import Toolkit
        import decisionkit.fineprint.service as service
        c = Client.__new__(Client)
        c.base_url, c.kit = None, Toolkit(os.environ.get("DK_HOME")).register(service.PRODUCT)
        c.token = c.kit.anonymous()["token"]
        sys.stderr.write(f"note: only Fine Print registered ({exc})\n")
        return c


def call(c, method: str, path: str, payload: dict, purpose: str) -> dict:
    if c.kit:
        return c.kit.call(c.token, method, path, payload, purpose=purpose)
    return c._http(method, path, payload, {"X-Purpose": purpose})


def document_payload(args) -> dict:
    """--sample NAME, --file PATH (.txt/.md/.html/.png) or --text-file PATH (form feeds separate pages)."""
    from decisionkit.core.kit import InputError
    try:
        if getattr(args, "file", None):
            with open(args.file, "rb") as fh:
                return {"file_base64": base64.b64encode(fh.read()).decode(), "filename": os.path.basename(args.file),
                        "title": os.path.basename(args.file)}
        if getattr(args, "text_file", None):
            with open(args.text_file, encoding="utf-8") as fh:
                return {"text": fh.read(), "title": os.path.basename(args.text_file)}
    except FileNotFoundError:
        raise InputError(f"file not found: {getattr(args, 'file', None) or args.text_file}") from None
    except (OSError, UnicodeDecodeError) as exc:
        raise InputError(f"cannot read {getattr(args, 'file', None) or args.text_file}: {type(exc).__name__}") from None
    return {"sample": getattr(args, "sample", None) or "page4-demo"}


def skill_view(r: dict) -> dict:
    """Structured Skill output: every card with its exact quote location, plus the envelope fields."""
    d = r["data"]
    ev = r["evidence"]
    cards = []
    for c in d["cards"]:
        e = ev[c["evidence"][0]] if c["evidence"] else {}
        cards.append({"card_id": c["card_id"], "type": c["type"], "status": c["status"], "page": c["page"], "page_end": c["page_end"],
                      "section": c["section"], "line": (c.get("locator") or {}).get("line"), "char_range": e.get("text_range"),
                      "quote": c["quote"], "summary": c["summary"], "trigger": c["trigger"], "consequence": c["consequence"],
                      "ask_next": c["ask_next"], "values": c["values"], "reasons": c["reasons"]})
    return {"document_ref": d["document_ref"], "document_version": d["document_version_id"], "title": d["document_title"],
            "status": r["status"], "unread_pages": d["unread_pages"], "missing_attachments": [m["label"] for m in d["missing_attachments"]],
            "conflicts": [c["detail"] for c in d["conflicts"]], "cards": cards, "questions": [q["question"] for q in d["questions"]],
            "billing": d["billing"], "disclaimer": d["disclaimer"], "simulated": d["simulated"],
            "envelope": {k: r[k] for k in ("result_id", "status", "rule_version", "checked_at", "missing")}}


def emit(obj) -> None:
    print(json.dumps(obj, indent=2, default=str, ensure_ascii=True))


def run(fn) -> int:
    from decisionkit.core.kit import InputError
    try:
        emit(fn())
        return 0
    except InputError as exc:
        emit({"error": "input", "message": str(exc)})
        return 2
    except Exception as exc:   # refusals (paused, sign-in needed, model failure) as JSON
        emit({"error": type(exc).__name__, "message": str(exc)})
        return 3
