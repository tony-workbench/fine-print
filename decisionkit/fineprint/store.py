"""Private document storage for Fine Print: originals and their derived page text layers in core.blobs.

Each document has one record (kind "document") listing its versions. The first upload's bundle is the root blob;
later uploads (for example a missing page) and every page text layer are stored as blobs derived from it, so
deleting the root deletes everything derived from the document (core.blobs delete cascade).
"""
from __future__ import annotations

import base64
import json

from ..core import ledger, simocr
from ..core.ids import digest, new_id, now_iso
from ..core.kit import InputError
from . import samples, textdoc

MAX_PAGES = 500
KIND = "document"


def _page_inputs(payload: dict) -> list:
    """Normalize what the user sent into page entries: text, scan (PNG) or missing."""
    if payload.get("sample"):
        try:
            payload = {**samples.build(payload["sample"]), **{k: v for k, v in payload.items() if k != "sample"}}
        except KeyError as exc:
            raise InputError(str(exc).strip("'\"")) from exc
    pages = payload.get("pages")
    if pages is None and payload.get("file_base64"):
        try:
            data = base64.b64decode(payload["file_base64"], validate=True)
        except Exception:
            raise InputError("file data is not valid base64") from None
        name = (payload.get("filename") or "").lower()
        if data.startswith(simocr.SIGNATURE):
            pages = [{"page": 1, "kind": "scan", "png_base64": payload["file_base64"]}]
        else:
            text = data.decode("utf-8", "replace")
            if name.endswith((".md", ".html", ".htm")):
                text = textdoc.plain_text_from_markup(text)
            payload = {**payload, "text": text}
    if pages is None and payload.get("text"):
        text = payload["text"]
        if "\f" in text:
            pages = [{"page": i + 1, "kind": "text", "text": t.strip("\n")} for i, t in enumerate(text.split("\f"))]
        else:
            pages = textdoc.paginate(text, int(payload.get("chars_per_page") or 3000))
    if not pages:
        raise InputError("send pages, text, a file or a sample name")
    if len(pages) > MAX_PAGES:
        raise InputError(f"at most {MAX_PAGES} pages per upload")
    out = []
    for i, p in enumerate(pages):
        if not isinstance(p, dict):
            raise InputError("each page must be an object")
        n = int(p.get("page") or i + 1)
        kind = p.get("kind") or ("scan" if p.get("png_base64") else ("text" if p.get("text") else "missing"))
        if kind not in textdoc.PAGE_KINDS:
            raise InputError(f"page kind must be one of {', '.join(textdoc.PAGE_KINDS)}")
        out.append({"page": n, "kind": kind, "text": p.get("text") or "", "png_base64": p.get("png_base64"), "note": p.get("note", "")})
    nums = [p["page"] for p in out]
    if len(set(nums)) != len(nums):
        raise InputError("two pages have the same number")
    return out, payload


def _recognize(page: dict) -> dict:
    if page["kind"] != "scan":
        return {"text": page["text"], "read": page["kind"] == "text" and bool(page["text"].strip()), "simulated": False, "note": page.get("note", "")}
    if not page.get("png_base64"):
        return {"text": "", "read": False, "simulated": True, "note": "scan without an image"}
    try:
        data = base64.b64decode(page["png_base64"], validate=True)
    except Exception:
        raise InputError(f"page {page['page']}: image data is not valid base64") from None
    r = simocr.read_png(data)
    if r["status"] != "ok":
        return {"text": "", "read": False, "simulated": True, "note": "Simulated recognition could not read this scan: " + r.get("reason", ""), "image": data}
    return {"text": r["text"], "read": True, "simulated": True, "note": r.get("label", "Simulated recognition"), "image": data}


def register(ctx, payload: dict) -> dict:
    """Store a new document, or a new version of an existing one with added or replaced pages."""
    pages, payload = _page_inputs(payload)
    ws = ctx.workspace_id
    existing = None
    if payload.get("document_ref"):
        existing = load_record(ctx, payload["document_ref"])
    bundle = json.dumps({"title": payload.get("title"), "pages": pages, "uploaded_at": now_iso()}, sort_keys=True).encode()
    root = existing["body"]["versions"][0]["original_blob"] if existing else None
    orig = ctx.blobs.put(ctx.db, ws, bundle, (payload.get("title") or "document")[:80] + ".bundle.json", "application/json", derived_from=root)
    prev_pages = {p["page"]: p for p in existing["body"]["versions"][-1]["pages"]} if existing else {}
    recognized = 0
    new_pages = dict(prev_pages)
    for p in pages:
        r = _recognize(p)
        if p["kind"] == "scan" and r["read"]:
            recognized += 1
        text_blob = None
        image_blob = None
        if r.get("image"):
            image_blob = ctx.blobs.put(ctx.db, ws, r["image"], f"page-{p['page']}.png", "image/png", derived_from=orig)
        if r["read"]:
            text_blob = ctx.blobs.put(ctx.db, ws, r["text"].encode("utf-8"), f"page-{p['page']}.txt", "text/plain", derived_from=orig)
        new_pages[p["page"]] = {"page": p["page"], "kind": p["kind"], "read": r["read"], "simulated": r["simulated"], "chars": len(r["text"]),
                                "note": r["note"], "text_blob": text_blob, "image_blob": image_blob, "digest": digest(r["text"]) if r["read"] else None}
    total = payload.get("total_pages")
    if total:
        for n in range(1, int(total) + 1):
            new_pages.setdefault(n, {"page": n, "kind": "missing", "read": False, "simulated": False, "chars": 0,
                                     "note": "not supplied", "text_blob": None, "image_blob": None, "digest": None})
    plist = [new_pages[k] for k in sorted(new_pages)]
    if plist:
        for n in range(1, max(p["page"] for p in plist) + 1):
            if n not in new_pages:
                plist.append({"page": n, "kind": "missing", "read": False, "simulated": False, "chars": 0, "note": "not supplied",
                              "text_blob": None, "image_blob": None, "digest": None})
        plist.sort(key=lambda p: p["page"])
    vdigest = digest([p["digest"] for p in plist])
    ref = existing["body"]["document_ref"] if existing else new_id("doc")
    version = {"version": (len(existing["body"]["versions"]) + 1) if existing else 1, "label": payload.get("version_label") or "",
               "digest": vdigest, "created_at": now_iso(), "pages": plist, "original_blob": orig}
    body = existing["body"] if existing else {"document_ref": ref, "title": (payload.get("title") or "Untitled document")[:160],
                                              "fictional": bool(payload.get("fictional")), "doc_type": payload.get("doc_type") or "contract",
                                              "permitted_use": payload.get("permitted_use") or ("fictional_demo" if payload.get("fictional") else "user_private"),
                                              "versions": [], "sample": payload.get("sample")}
    body["versions"].append(version)
    with ctx.db.tx() as c:
        rid, _ = ctx.save_record(c, KIND, body, dedup_key=ref)
        if recognized:
            ledger.record_cost(c, ws, ctx.product.name, "recognition", recognized, None)
    return view(body, rid)


def view(body: dict, record_id: str | None = None) -> dict:
    v = body["versions"][-1]
    reg = [{k: p[k] for k in ("page", "kind", "read", "simulated", "chars", "note")} for p in v["pages"]]
    return {"document_ref": body["document_ref"], "record_id": record_id, "title": body["title"], "version": v["version"],
            "version_id": f"{body['document_ref']}@v{v['version']}", "version_digest": v["digest"], "page_count": len(reg),
            "page_register": reg, "unread_pages": [p["page"] for p in reg if not p["read"]],
            "scanned_pages": [p["page"] for p in reg if p["kind"] == "scan"],
            "simulated_note": "Scanned pages are read by simulated recognition (text embedded in demo images)." if any(p["kind"] == "scan" for p in reg) else "",
            "fictional": body.get("fictional", False), "doc_type": body.get("doc_type")}


def load_record(ctx, ref: str) -> dict:
    row = ctx.db.one("SELECT * FROM records WHERE workspace_id=? AND product=? AND kind=? AND dedup_key=?",
                     (ctx.workspace_id, ctx.product.name, KIND, ref))
    if row is None:
        raise PermissionError("no such document in this workspace")
    return {**dict(row), "body": json.loads(row["body_json"])}


def load_doc(ctx, ref: str, version: int | None = None, text_overrides: dict | None = None) -> tuple:
    """(record, version entry, textdoc.Doc). text_overrides: {page: corrected text} from a user correction."""
    rec = load_record(ctx, ref)
    versions = rec["body"]["versions"]
    v = versions[-1] if not version else next((x for x in versions if x["version"] == int(version)), None)
    if v is None:
        raise InputError(f"document {ref} has no version {version}")
    pages = []
    for p in v["pages"]:
        text = ""
        if p.get("text_blob"):
            text = ctx.blobs.get(ctx.db, ctx.workspace_id, p["text_blob"]).decode("utf-8")
        over = (text_overrides or {}).get(str(p["page"])) if text_overrides else None
        if over is not None:
            pages.append({"page": p["page"], "kind": p["kind"], "text": over, "read": bool(over.strip()), "simulated": False,
                          "note": "text corrected by the user"})
        else:
            pages.append({"page": p["page"], "kind": p["kind"], "text": text, "read": p["read"], "simulated": p["simulated"], "note": p["note"]})
    return rec, v, textdoc.build(pages)
