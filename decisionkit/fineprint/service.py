"""Fine Print service: endpoints behind the toolkit gateway (plan p.4, p.9).

Main interface: POST /clauses/review, purpose "review_clauses"
  input:  {"document_ref": "doc_...", "page_range": "1-10"}  (or "document": {...pages...} / "sample": "page4-demo")
  output: a Result whose data lists unread pages first, then clause cards with exact quote locations (page, line,
          column, character range), conditions, exceptions, conflicts, missing attachments and questions.

Other endpoints: register or add pages, compare two versions, batch review, export questions (Markdown and JSON),
purge a document and everything derived from it, contract reminder with .ics export, and the optional
Subscription Finder link (local stand-in record, nothing shared by default).
"""
from __future__ import annotations

import json

from ..core import dossier, ledger
from ..core.envelope import Evidence, Missing, Result, verify_quote
from ..core.ids import now_iso
from ..core.kit import Endpoint, InputError, Product
from ..core.simmodel import ModelMalformed, ModelTimeout
from . import engine, rules, store, textdoc

NAME = "fineprint"
RULE_VERSION = engine.RULE_VERSION
SIMULATED = {"model": "Clause proposals come from a local simulated model (SimModel); the program checks every proposal against the original text.",
             "recognition": "Scanned pages are read by simulated recognition: the text is embedded in demo images."}
DOC_TYPE_LABEL = {"service_contract": "Service contract", "gym_membership": "Gym membership", "service_plan": "Service plan",
                  "software_subscription": "Software subscription", "lease": "Lease", "contract": "Contract"}


# ---------------------------------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------------------------------

def _ensure_doc(ctx, payload: dict) -> str:
    if payload.get("document_ref"):
        return payload["document_ref"]
    if payload.get("document") or payload.get("sample") or payload.get("pages") or payload.get("text") or payload.get("file_base64"):
        src = dict(payload.get("document") or {})
        for k in ("sample", "pages", "text", "file_base64", "filename", "title", "fictional", "doc_type", "version_label"):
            if k in payload and k not in src:
                src[k] = payload[k]
        return store.register(ctx, src)["document_ref"]
    raise InputError("missing input: document_ref (or a document, text or sample)")


def _cache_key(page_digest: str) -> str:
    return f"{page_digest}:{_model_version()}"


def _model_version():
    return "sim-1"


MODEL_SWITCH = "source:fineprint-model"


def rule_switch(clause_type: str) -> str:
    """Switch name that turns one clause-type check off on its own (plan p.12)."""
    return f"rule:fineprint.{clause_type}"


def _load_cache(ctx, ref: str, doc: textdoc.Doc, pages: list) -> dict:
    out = {}
    for n in pages:
        pg = next((p for p in doc.pages if p.number == n and p.read), None)
        if pg is None:
            continue
        from ..core.ids import digest
        key = _cache_key(digest(pg.text))
        row = ctx.db.one("SELECT body_json FROM records WHERE workspace_id=? AND product=? AND kind='page_proposals' AND dedup_key=?",
                         (ctx.workspace_id, NAME, f"{ref}:{key}"))
        if row is None:
            continue
        base = doc.spans[n][0]
        props = []
        for p in json.loads(row["body_json"])["proposals"]:
            q = dict(p)
            if isinstance(q.get("start"), int) and isinstance(q.get("end"), int):
                q["start"] += base
                q["end"] += base
            props.append(q)
        out[n] = props
    return out


def _save_cache(conn, ctx, ref: str, doc: textdoc.Doc, by_page: dict, reused: list):
    from ..core.ids import digest
    for n, props in by_page.items():
        if n in reused or n not in doc.spans:
            continue
        base = doc.spans[n][0]
        rel = []
        for p in props:
            q = {k: v for k, v in p.items() if k != "_sim"}
            if isinstance(q.get("start"), int) and isinstance(q.get("end"), int):
                q["start"] -= base
                q["end"] -= base
            rel.append(q)
        pg = next(p for p in doc.pages if p.number == n)
        ctx.save_record(conn, "page_proposals", {"document_ref": ref, "page": n, "proposals": rel}, dedup_key=f"{ref}:{_cache_key(digest(pg.text))}")


def _evidence(rec: dict, version: dict, doc: textdoc.Doc, items: list, scanned: set) -> tuple:
    """Turn engine evidence into envelope Evidence. Every quote is re-verified against the document text."""
    body = rec["body"]
    out, remap, dropped = [], {}, 0
    for i, e in enumerate(items):
        loc = dict(e["locator"])
        loc["role"] = e["role"]
        note = e.get("note") or ""
        if loc.get("page") in scanned:
            note = (note + "; " if note else "") + "text from simulated recognition of a scanned page"
        ev = Evidence(source=f"fineprint:{body['document_ref']}", kind="document", quote=e["quote"],
                      version=f"{body['document_ref']}@v{version['version']}:{version['digest'][:19]}",
                      text_range=list(e["text_range"]), permitted_use=body.get("permitted_use", "user_private"), locator=loc, note=note)
        if verify_quote(ev, doc.text):
            remap[i] = len(out)
            out.append(ev)
        else:
            dropped += 1
    return out, remap, dropped


def _remap(obj, remap):
    if isinstance(obj, dict):
        for k, v in list(obj.items()):
            if k == "evidence":
                if isinstance(v, list):
                    obj[k] = [remap[i] for i in v if i in remap]
                elif isinstance(v, int):
                    obj[k] = remap.get(v, -1)
            else:
                _remap(v, remap)
    elif isinstance(obj, list):
        for x in obj:
            _remap(x, remap)


def _run_review(ctx, ref: str, payload: dict, persist_cache: bool = True) -> dict:
    """Shared review pipeline: load pages, reuse cached per-page proposals, call the model for new pages, check."""
    rec, version, doc = store.load_doc(ctx, ref, payload.get("version"), payload.get("page_text_corrections"))
    try:
        pages = textdoc.parse_page_range(payload.get("page_range"), doc.page_count())
    except ValueError as exc:
        raise InputError(str(exc)) from exc
    cache = _load_cache(ctx, ref, doc, pages)
    retries, model_note = 0, ""
    rev = None
    spec = ",".join(map(str, pages))
    model_on = ctx.enabled(MODEL_SWITCH)
    for attempt in range(2 if model_on else 0):
        try:
            rev = engine.review(doc, spec, model=ctx.model, inputs=payload, cached_proposals=cache)
            break
        except (ModelTimeout, ModelMalformed) as exc:
            retries += 1
            model_note += ("; " if model_note else "") + f"model attempt {attempt + 1} failed ({type(exc).__name__})"
    if rev is None:
        rev = engine.review(doc, spec, model=None, inputs=payload)
        model_note += ("; " if model_note else "") + ("showing the rule scan only (the model was unavailable)" if model_on
                                                       else f"showing the rule scan only (the model is switched off: {MODEL_SWITCH})")
    new_pages = [p for p in rev["model"]["proposals"] if p not in rev["model"]["pages_reused"]]
    return {"rec": rec, "version": version, "doc": doc, "rev": rev, "pages": pages, "retries": retries, "model_note": model_note,
            "new_pages": new_pages, "persist_cache": persist_cache}


def _result_from_review(ctx, run: dict, payload: dict) -> Result:
    rec, version, doc, rev = run["rec"], run["version"], run["doc"], run["rev"]
    body = rec["body"]
    scanned = {p.number for p in doc.pages if p.kind == "scan"}
    evidence, remap, dropped = _evidence(rec, version, doc, rev["evidence"], scanned)
    cards, negated = rev["cards"], rev["negated"]
    for coll in (cards, negated, rev["conflicts"], rev["missing_attachments"]):
        _remap(coll, remap)
    missing = []
    # Stop condition: a card whose quote is not exactly in the stored text is a forged quote. The checks above
    # should make this impossible; if it ever happens the capability is paused and nothing is shown.
    for c in cards:
        if not c.get("evidence") or not c.get("quote") or c["quote"] not in doc.text:
            ctx.stop(NAME, "forged_quote", {"document_ref": body["document_ref"], "card_id": c.get("card_id"), "type": c.get("type")})
            raise InputError("a clause quote could not be matched to the document text; Fine Print is paused for review")
    switched_off = [t for t in rules.CLAUSE_TYPES if not ctx.enabled(rule_switch(t))]
    if switched_off:
        off_ids = {c["card_id"] for c in cards if c["type"] in switched_off}
        cards = [c for c in cards if c["card_id"] not in off_ids]
        negated = [c for c in negated if c.get("type") not in switched_off]
        rev["questions"] = [q for q in rev["questions"] if q.get("card_id") not in off_ids]
        for t in switched_off:
            missing.append(Missing(f"rule.{t}", f"the {rules.TYPE_LABELS.get(t, t)} check is switched off by the operator",
                                   "This clause type was not checked; read the document yourself or try again later", False))
    reg = [p.register_row() for p in doc.pages]
    for p in rev["unread_pages"]:
        row = next(r for r in reg if r["page"] == p)
        why = "the page was not supplied" if row["kind"] == "missing" else "the scan could not be recognized"
        missing.append(Missing(f"page_{p}", f"page {p} was not read: {why}", f"Upload page {p} and run the review again", True))
    for m in rev["missing_attachments"]:
        missing.append(Missing(m["label"], m["note"], f"Add {m['label']} as a file and run the review again", True))
    for c in cards:
        rp = c.get("reminder_plan") or {}
        if rp.get("status") == "needs_date":
            anchor = ((c["checks"].get("days_ahead") or {}).get("anchor") or "renewal")
            missing.append(Missing(f"{c['card_id']}.anchor_date", rp["why"], f"Enter the date of the {anchor} so a reminder can be set", False))
    user_ev = []
    if payload.get("renewal_date"):
        user_ev.append(Evidence(source="user", kind="user_input", quote=f"renewal_date={payload['renewal_date']}", version="user-entered",
                                text_range=None, permitted_use="user_private", locator={"field": "renewal_date"}, note="date entered by the user"))
    for pg, txt in (payload.get("page_text_corrections") or {}).items():
        user_ev.append(Evidence(source="user", kind="user_input", quote=f"page {pg} text corrected", version="user-entered",
                                text_range=None, permitted_use="user_private", locator={"page": int(pg), "field": "page_text"},
                                note="the user corrected the recognized text of this page"))
    ver_log = dict(rev["verification"])
    ver_log["dropped_unverified_evidence"] = dropped
    ver_log["quotes_shown_not_verbatim"] = 0
    processing = {"pages_requested": run["pages"], "pages_sent_to_model": run["new_pages"], "pages_reused_from_cache": rev["model"]["pages_reused"],
                  "model_calls": rev["model"]["calls"], "retries": run["retries"], "model_note": run["model_note"],
                  "rules_only_rerun": rev["model"]["calls"] == 0 and bool(rev["model"]["pages_reused"]),
                  "note": "Contracts are processed by page; pages already processed are reused, so after a correction only the rules rerun."}
    ctx.cost("model", rev["model"]["calls"])
    if run["retries"]:
        ctx.cost("retry", run["retries"])
    if run["persist_cache"]:
        by_page = rev["model"]["proposals"]
        reused = rev["model"]["pages_reused"]
        ctx.after(lambda conn, res: _save_cache(conn, ctx, body["document_ref"], doc, by_page, reused))
    label = DOC_TYPE_LABEL.get(body.get("doc_type"), "Contract")
    if ctx.signed_in:
        for m in rev["missing_attachments"]:
            ctx.todo(f"fp:{body['document_ref']}:att:{m['label']}", f"{label} · missing {m['label']}", m["note"], "Add file",
                     f"/fineprint/?doc={body['document_ref']}&add=1")
        for p in rev["unread_pages"]:
            ctx.todo(f"fp:{body['document_ref']}:page:{p}", f"{label} · page {p} not read", f"Upload page {p} and run the review again.",
                     "Upload page", f"/fineprint/?doc={body['document_ref']}&add=1")
    by_type = {t: sum(1 for c in cards if c["type"] == t) for t in rules.CLAUSE_TYPES}
    summary = (f"{len(cards)} clause(s) to check in {len(run['pages'])} page(s)"
               + (f"; pages not read: {', '.join(map(str, rev['unread_pages']))}" if rev["unread_pages"] else "")
               + (f"; missing: {', '.join(m['label'] for m in rev['missing_attachments'])}" if rev["missing_attachments"] else "") + ".")
    data = {"document_ref": body["document_ref"], "document_title": body["title"], "document_version": version["version"],
            "document_version_id": f"{body['document_ref']}@v{version['version']}", "fictional": body.get("fictional", False),
            "doc_type": body.get("doc_type"), "summary": summary, "unread_pages": rev["unread_pages"], "page_register": reg,
            "pages_reviewed": rev["pages_reviewed"], "pages_not_requested": rev["pages_not_requested"],
            "cards": cards, "negated": negated, "conflicts": rev["conflicts"], "missing_attachments": rev["missing_attachments"],
            "questions": rev["questions"], "counts_by_type": by_type, "verification": ver_log, "processing": processing,
            "billing": engine.billing(doc.page_count()), "disclaimer": engine.DISCLAIMER, "simulated": SIMULATED,
            "inputs": {k: payload[k] for k in ("renewal_date", "page_range") if payload.get(k)}}
    res = Result(NAME, rev["status"], data, RULE_VERSION, evidence=evidence + user_ev, missing=missing,
                 sources=[("fineprint-rules", RULE_VERSION), (f"document:{body['document_ref']}", f"v{version['version']}:{version['digest'][:19]}")],
                 solved=bool(cards) and not rev["unread_pages"])
    _review_metrics(ctx, body["document_ref"], rev["status"], len(run["pages"]), data["billing"])
    return res


def record_metric(ctx, kind: str, value: dict):
    """Plan p.11 metrics with the shared ledger's standard kinds (completion, next_use, payment, refund; the names of
    decisionkit.core.ledger.record_metric), written in this result's transaction by ctx.metric, the in-handler form of
    record_metric. Values never hold a document reference or contract text: the metrics table is kept after a purge."""
    ctx.metric(ledger.METRIC_ALIASES.get(kind, kind), value)


def _review_metrics(ctx, ref: str, status: str, pages: int, billing: dict):
    record_metric(ctx, "completion", {"kind": "review", "status": status, "pages": pages})
    if getattr(ctx, "supersedes", None):
        return   # a correction re-runs the rules on the same document: neither a new use nor a new document
    earlier = ctx.db.one("SELECT COUNT(*) n FROM results WHERE workspace_id=? AND product=?", (ctx.workspace_id, NAME))["n"]
    if earlier:
        record_metric(ctx, "next_use", {"kind": "review", "earlier_results": earlier})
    seen = ctx.db.one("SELECT COUNT(*) n FROM results WHERE workspace_id=? AND product=? AND (input_json LIKE ? OR body_json LIKE ?)",
                      (ctx.workspace_id, NAME, f"%{ref}%", f"%{ref}%"))["n"]
    if not seen:   # first review of this document: the per-document trial price, simulated (nothing is charged)
        record_metric(ctx, "payment", {"plan": billing["plan"], "units": billing["units"],
                                       "amount_minor": round(float(billing["trial_total_usd"]) * 100), "currency": "USD",
                                       "simulated": True, "note": "sandbox: trial price from the plan; nothing is charged in this build"})


# ---------------------------------------------------------------------------------------------------
# handlers
# ---------------------------------------------------------------------------------------------------

def h_register(ctx, payload: dict) -> dict:
    return store.register(ctx, payload)


def h_review(ctx, payload: dict) -> Result:
    ref = _ensure_doc(ctx, payload)
    # store the reference, not the inline document, so a correction reruns on the same stored pages
    payload["document_ref"] = ref
    for k in ("document", "sample", "pages", "text", "file_base64", "filename"):
        payload.pop(k, None)
    run = _run_review(ctx, ref, payload)
    return _result_from_review(ctx, run, payload)


def h_document(ctx, payload: dict) -> dict:
    rec = store.load_record(ctx, payload["document_ref"])
    out = store.view(rec["body"], rec["record_id"])
    rec2, v, doc = store.load_doc(ctx, payload["document_ref"], payload.get("version"))
    out["pages"] = [{"page": p.number, "kind": p.kind, "read": p.read, "simulated": p.simulated,
                     "range": doc.spans.get(p.number), "note": p.note} for p in doc.pages]
    out["text"] = doc.text
    out["versions"] = [{"version": x["version"], "label": x["label"], "created_at": x["created_at"]} for x in rec["body"]["versions"]]
    out["_no_meter"] = True
    return out


def h_compare(ctx, payload: dict) -> Result:
    a = payload.get("a") or {}
    b = payload.get("b") or {}
    if isinstance(a, str):
        a = {"document_ref": a}
    if isinstance(b, str):
        b = {"document_ref": b}
    if payload.get("document_ref_a"):
        a = {"document_ref": payload["document_ref_a"], "version": payload.get("version_a")}
    if payload.get("document_ref_b"):
        b = {"document_ref": payload["document_ref_b"], "version": payload.get("version_b")}
    if payload.get("sample_a"):
        a = {"sample": payload["sample_a"]}
    if payload.get("sample_b"):
        b = {"sample": payload["sample_b"]}
    if not (a and b):
        raise InputError("send two versions: a and b (document_ref and optional version, or a sample)")
    ref_a, ref_b = _ensure_doc(ctx, dict(a)), _ensure_doc(ctx, dict(b))
    run_a = _run_review(ctx, ref_a, {"version": a.get("version")})
    run_b = _run_review(ctx, ref_b, {"version": b.get("version")})
    cmp = engine.compare(run_a["doc"], run_a["rev"], run_b["doc"], run_b["rev"])
    ev_a, remap_a, d_a = _evidence(run_a["rec"], run_a["version"], run_a["doc"], run_a["rev"]["evidence"], set())
    ev_b, remap_b, d_b = _evidence(run_b["rec"], run_b["version"], run_b["doc"], run_b["rev"]["evidence"], set())
    off = len(ev_a)
    for row in cmp["clauses"]:
        if row["a"]:
            row["a"]["evidence"] = remap_a.get(row["a"]["evidence"], -1)
        if row["b"]:
            row["b"]["evidence"] = remap_b.get(row["b"]["evidence"], -1) + off if row["b"]["evidence"] in remap_b else -1
    used = sorted({row["a"]["evidence"] for row in cmp["clauses"] if row["a"] and row["a"]["evidence"] >= 0} |
                  {row["b"]["evidence"] for row in cmp["clauses"] if row["b"] and row["b"]["evidence"] >= 0})
    allev = ev_a + ev_b
    keep = {old: i for i, old in enumerate(used)}
    for row in cmp["clauses"]:
        for side in ("a", "b"):
            if row[side]:
                row[side]["evidence"] = keep.get(row[side]["evidence"], -1)
    for tc in cmp["text_changes"]:
        for side, doc in (("a", run_a["doc"]), ("b", run_b["doc"])):
            for item in tc[side]:
                item["locator"] = doc.locate(item["range"][0], item["range"][1])
    changed = [r for r in cmp["clauses"] if r["change"] != "unchanged"]
    status = "to_verify" if changed else "to_check"
    for coll in ("cards",):
        pass
    data = {"a": {"document_ref": ref_a, "title": run_a["rec"]["body"]["title"], "version": run_a["version"]["version"],
                  "unread_pages": run_a["rev"]["unread_pages"]},
            "b": {"document_ref": ref_b, "title": run_b["rec"]["body"]["title"], "version": run_b["version"]["version"],
                  "unread_pages": run_b["rev"]["unread_pages"]},
            "clauses": cmp["clauses"], "text_changes": cmp["text_changes"], "summary": cmp["summary"],
            "headline": " ".join(r["detail"] if r["detail"].endswith(".") else r["detail"] + "." for r in changed) or "No clause changed between the two versions.",
            "next_step": "Check the changed clauses yourself before you rely on the new version. Paying and signing are your decision.",
            "disclaimer": engine.DISCLAIMER, "simulated": SIMULATED}
    ctx.cost("model", run_a["rev"]["model"]["calls"] + run_b["rev"]["model"]["calls"])
    return Result(NAME, status, data, RULE_VERSION, evidence=[allev[i] for i in used], missing=[],
                  sources=[("fineprint-rules", RULE_VERSION), (f"document:{ref_a}", f"v{run_a['version']['version']}"),
                           (f"document:{ref_b}", f"v{run_b['version']['version']}")], solved=True)


def h_batch(ctx, payload: dict) -> Result:
    refs = list(payload.get("document_refs") or [])
    for s in payload.get("samples") or []:
        refs.append(_ensure_doc(ctx, {"sample": s}))
    if not refs:
        raise InputError("send document_refs or samples to review several documents")
    if len(refs) > 20:
        raise InputError("at most 20 documents per batch")
    rows, evidence, missing = [], [], []
    for ref in refs:
        run = _run_review(ctx, ref, {})
        rev = run["rev"]
        ev, remap, _ = _evidence(run["rec"], run["version"], run["doc"], rev["evidence"], {p.number for p in run["doc"].pages if p.kind == "scan"})
        cards = []
        for c in rev["cards"]:
            idx = remap.get(c["evidence"][0])
            if idx is None:
                continue
            evidence.append(ev[idx])
            cards.append({"card_id": c["card_id"], "type": c["type"], "type_label": c["type_label"], "status": c["status"], "page": c["page"],
                          "summary": c["summary"], "ask_next": c["ask_next"], "evidence": len(evidence) - 1})
        for p in rev["unread_pages"]:
            missing.append(Missing(f"{ref}.page_{p}", f"page {p} of {run['rec']['body']['title']} was not read", f"Upload page {p}", True))
        rows.append({"document_ref": ref, "title": run["rec"]["body"]["title"], "status": rev["status"], "pages": run["doc"].page_count(),
                     "unread_pages": rev["unread_pages"], "missing_attachments": [m["label"] for m in rev["missing_attachments"]],
                     "counts_by_type": {t: sum(1 for c in rev["cards"] if c["type"] == t) for t in rules.CLAUSE_TYPES}, "cards": cards,
                     "questions": len(rev["questions"])})
        ctx.cost("model", rev["model"]["calls"])
    order = ["partial", "to_verify", "to_confirm", "to_check", "no_flags"]
    status = min((r["status"] for r in rows), key=lambda s: order.index(s) if s in order else 9)
    data = {"documents": rows, "summary": f"{len(rows)} documents, {sum(len(r['cards']) for r in rows)} clauses to check.",
            "disclaimer": engine.DISCLAIMER, "simulated": SIMULATED}
    record_metric(ctx, "completion", {"kind": "batch", "documents": len(rows)})
    earlier = ctx.db.one("SELECT COUNT(*) n FROM results WHERE workspace_id=? AND product=?", (ctx.workspace_id, NAME))["n"]
    if earlier:
        record_metric(ctx, "next_use", {"kind": "batch", "earlier_results": earlier})
    new_units = sum(engine.billing(r["pages"])["units"] for r in rows if not ctx.db.one(
        "SELECT 1 FROM results WHERE workspace_id=? AND product=? AND (input_json LIKE ? OR body_json LIKE ?)",
        (ctx.workspace_id, NAME, f"%{r['document_ref']}%", f"%{r['document_ref']}%")))
    if new_units:
        record_metric(ctx, "payment", {"plan": "per_document", "units": new_units, "amount_minor": 399 * new_units, "currency": "USD",
                                       "simulated": True, "note": "sandbox: trial price from the plan; nothing is charged in this build"})
    return Result(NAME, status, data, RULE_VERSION, evidence=evidence, missing=missing,
                  sources=[("fineprint-rules", RULE_VERSION)] + [(f"document:{r}", "latest") for r in refs], solved=True)


def _stored_result(ctx, result_id: str) -> dict:
    row = ctx.db.one("SELECT * FROM results WHERE result_id=? AND workspace_id=? AND product=?", (result_id, ctx.workspace_id, NAME))
    if row is None:
        raise PermissionError("no such Fine Print result in this workspace")
    body = json.loads(row["body_json"])
    body["stale"] = bool(row["stale"])
    return body


def h_export(ctx, payload: dict) -> dict:
    res = _stored_result(ctx, payload["result_id"])
    d = res["data"]
    if "cards" not in d:
        raise InputError("this result has no question list (export works on a review result)")
    fmt = payload.get("format", "both")
    ver = d.get("document_version_id", "")
    md = engine.questions_markdown(d.get("document_title", ""), d, d.get("document_ref", ""), ver)
    js = {"product": NAME, "result_id": res["result_id"], "rule_version": res["rule_version"], "checked_at": res["checked_at"],
          "document_ref": d.get("document_ref"), "document_version": ver, "unread_pages": d.get("unread_pages", []),
          "stale": res.get("stale", False), "disclaimer": engine.DISCLAIMER,
          "questions": [{**q, "quote": next((c["quote"] for c in d["cards"] if c["card_id"] == q["card_id"]), None)} for q in d["questions"]]}
    out = {"result_id": res["result_id"], "format": fmt, "filename": f"questions-{d.get('document_ref', 'doc')}.md"}
    if fmt in ("markdown", "both"):
        out["markdown"] = md
    if fmt in ("json", "both"):
        out["json"] = js
    return out


def h_reminder(ctx, payload: dict) -> Result:
    """Contract reminder from a card. No firm reminder without a date basis: needs the user's date and confirmation."""
    res = _stored_result(ctx, payload["result_id"])
    if res.get("stale"):
        raise InputError("this result was replaced; use the newest result")
    d = res["data"]
    card = next((c for c in d.get("cards", []) if c["card_id"] == payload.get("card_id")), None)
    if card is None:
        cands = [c for c in d.get("cards", []) if c["type"] in ("cancellation", "auto_renewal") and (c["checks"].get("days_ahead") or {}).get("value")]
        if not cands:
            raise InputError("no cancellation or renewal notice card with a notice period in this result")
        card = cands[0]
    da = card["checks"].get("days_ahead") or {}
    anchor_date = payload.get("anchor_date") or payload.get("renewal_date")
    rec, version, doc = store.load_doc(ctx, d["document_ref"], d.get("document_version"))
    src_ev = res["evidence"][card["evidence"][0]]
    ev = Evidence.from_dict(src_ev)
    if not verify_quote(ev, doc.text):
        raise InputError("the clause no longer matches the stored document; run the review again")
    evidence = [ev]
    missing = []
    data = {"document_ref": d["document_ref"], "document_version_id": d.get("document_version_id"), "card_id": card["card_id"],
            "card_summary": card["summary"], "page": card["page"], "section": card.get("section"), "from_result": res["result_id"],
            "disclaimer": engine.DISCLAIMER}
    if not anchor_date:
        missing.append(Missing("anchor_date", "No firm reminder without a date basis", f"Enter the date of the {da.get('anchor') or 'renewal'}"))
        data["reminder"] = {"status": "needs_date"}
        return Result(NAME, "to_confirm", data, RULE_VERSION, evidence=evidence, missing=missing)
    plan = engine.reminder_plan(da, anchor_date, int(payload.get("lead_days") or 7))
    if plan["status"] != "ready_to_confirm":
        raise InputError(plan["why"])
    evidence.append(Evidence(source="user", kind="user_input", quote=f"{da.get('anchor') or 'renewal'} date = {plan['anchor_date']}",
                             version="user-entered", text_range=None, permitted_use="user_private", locator={"field": "anchor_date"},
                             note="date entered and confirmed by the user"))
    title = f"Send {('written ' if 'in writing' in ((card['checks'].get('notice_method') or {}).get('methods') or []) else '')}notice: {d.get('document_title', 'contract')[:60]}"
    desc = f"{card['summary']} Clause on page {card['page']}" + (f", section {card['section']}" if card.get("section") else "") + f" of {d['document_ref']}."
    uid = f"{d['document_ref']}-{card['card_id']}-{plan['due_date']}"
    data["plan"] = plan
    data["ics"] = engine.ics_event(uid, title, plan["due_date"], plan["remind_on"], desc)
    data["ics_filename"] = f"fineprint-{card['card_id']}-{plan['due_date']}.ics"
    if not payload.get("confirm"):
        data["reminder"] = {"status": "awaiting_confirmation", "ask": "Confirm the date to create the reminder."}
        missing.append(Missing("confirm", "the user has not confirmed the date yet", "Confirm the date to create the reminder", True))
        return Result(NAME, "to_confirm", data, RULE_VERSION, evidence=evidence, missing=missing)
    if not ctx.signed_in:
        data["reminder"] = {"status": "not_saved", "note": "Download the .ics file, or sign in to turn on the reminder."}
        missing.append(Missing("sign_in", "reminders need sign-in", "Sign in to turn on the reminder", False))
        return Result(NAME, "needs_input", data, RULE_VERSION, evidence=evidence, missing=missing)
    info = ctx.reminder(f"fp:{d['document_ref']}:{card['card_id']}", title, plan["due_date"], plan["remind_on"], plan["certainty"],
                        f"/fineprint/?doc={d['document_ref']}&card={card['card_id']}", plan["note"],
                        label="Date you confirmed from the contract")
    data["reminder"] = {"status": "scheduled", "info": info}
    record_metric(ctx, "completion", {"kind": "reminder"})
    return Result(NAME, "ok", data, RULE_VERSION, evidence=evidence, missing=missing,
                  sources=[("fineprint-rules", RULE_VERSION), (f"document:{d['document_ref']}", str(d.get("document_version")))], solved=True)


def _doc_result_ids(ctx, ref: str) -> list:
    like = f"%{ref}%"
    rows = ctx.db.query("SELECT result_id FROM results WHERE workspace_id=? AND product=? AND (input_json LIKE ? OR body_json LIKE ?)",
                        (ctx.workspace_id, NAME, like, like))
    return [r["result_id"] for r in rows]


LINKED_KINDS = ("subscription_link", "notice_proof")
LINK_CONTRACT_FIELDS = ("document_ref", "document_version", "contract_version_kept", "document_title", "notice_method",
                        "cancel_notice_days", "notice_proofs")


def _linked(ctx, ref: str) -> list:
    """Records linking this contract to a subscription record (P13), with the notice-proof files they hold."""
    rows = ctx.db.query("SELECT record_id, kind, body_json FROM records WHERE workspace_id=? AND product=? AND kind IN (?, ?) "
                        "AND (dedup_key LIKE ? OR body_json LIKE ?)", (ctx.workspace_id, NAME, *LINKED_KINDS, f"link:{ref}:%", f"%{ref}%"))
    out = []
    for r in rows:
        body = json.loads(r["body_json"])
        proofs = [p["blob_id"] for p in body.get("notice_proofs", []) if p.get("blob_id")]
        if body.get("blob_id"):
            proofs.append(body["blob_id"])
        out.append({"record_id": r["record_id"], "kind": r["kind"], "subscription_record_id": body.get("subscription_record_id"),
                    "handoff_id": body.get("handoff_id"), "dossier_id": body.get("dossier_id"), "notice_proof_blobs": proofs,
                    "contract_fields": sorted(k for k in LINK_CONTRACT_FIELDS if body.get(k) not in (None, "", []))})
    return out


def h_purge(ctx, payload: dict) -> dict:
    """One action removes the original and every derived snippet: blobs, results, evidence, cache, index, links, notice proofs.
    keep_linked: true keeps the subscription link records and their notice-proof files; they are then listed, counted in
    remaining_traces, and complete stays false until a later purge of the same document_ref removes them."""
    if payload.get("confirm") != "purge":
        raise InputError("send confirm: 'purge' to delete this document and everything derived from it")
    ref = payload["document_ref"]
    keep_linked = bool(payload.get("keep_linked")) and not payload.get("include_linked")
    ws = ctx.workspace_id
    try:
        body = store.load_record(ctx, ref)["body"]
    except PermissionError:
        body = None
    linked = _linked(ctx, ref)
    if body is None and not linked:
        raise PermissionError("no such document in this workspace")
    blob_ids = [v["original_blob"] for v in body["versions"]] if body else []
    result_ids = _doc_result_ids(ctx, ref)
    rec_rows = ctx.db.query("SELECT record_id, kind FROM records WHERE workspace_id=? AND product=? AND (dedup_key LIKE ? OR body_json LIKE ?)",
                            (ws, NAME, f"{ref}%", f"%{ref}%"))
    linked_ids = {x["record_id"] for x in linked}
    record_ids = [r["record_id"] for r in rec_rows if r["record_id"] not in linked_ids and r["kind"] not in LINKED_KINDS]
    proof_blobs = [b for x in linked for b in x["notice_proof_blobs"]]
    handoff_ids = [x["handoff_id"] for x in linked if x["handoff_id"]]
    q = ",".join("?" * len(result_ids)) or "''"
    hq = ",".join("?" * len(handoff_ids)) or "''"
    dossier_ids = sorted({r["dossier_id"] for r in ctx.db.query(
        f"SELECT dossier_id FROM handoffs WHERE workspace_id=? AND dossier_id IS NOT NULL AND (from_result IN ({q}) OR handoff_id IN ({hq}))",
        (ws, *result_ids, *handoff_ids))} | {x["dossier_id"] for x in linked if x["dossier_id"]})
    if keep_linked:
        with ctx.db.tx() as c:   # the hand-off rows go with the results; keep the folder id on the kept link for a later purge
            for x in linked:
                if not x["dossier_id"] and x["handoff_id"]:
                    h = c.execute("SELECT dossier_id FROM handoffs WHERE handoff_id=? AND workspace_id=?", (x["handoff_id"], ws)).fetchone()
                    if h and h["dossier_id"]:
                        row = c.execute("SELECT body_json FROM records WHERE record_id=?", (x["record_id"],)).fetchone()
                        b2 = json.loads(row["body_json"])
                        b2["dossier_id"] = h["dossier_id"]
                        c.execute("UPDATE records SET body_json=? WHERE record_id=?", (json.dumps(b2, sort_keys=True), x["record_id"]))
    else:
        record_ids += sorted(linked_ids)
        blob_ids += proof_blobs
    gone_handoffs = [] if keep_linked else list(handoff_ids)
    refs = [ref, *([] if keep_linked else sorted(linked_ids))]
    extra = {}
    with ctx.db.tx() as c:   # counted before deleting; the deletion itself goes through the lifecycle (tombstoned)
        extra["search_index"] = c.execute(f"SELECT COUNT(*) FROM search_index WHERE workspace_id=? AND result_id IN ({q})", (ws, *result_ids)).fetchone()[0]
        extra["reminders"] = c.execute(f"SELECT COUNT(*) FROM reminders WHERE workspace_id=? AND result_id IN ({q})", (ws, *result_ids)).fetchone()[0]
        qh = ",".join("?" * len(gone_handoffs)) or "''"
        extra["handoffs"] = c.execute(f"SELECT COUNT(*) FROM handoffs WHERE workspace_id=? AND (from_result IN ({q}) OR handoff_id IN ({qh}))",
                                      (ws, *result_ids, *gone_handoffs)).fetchone()[0]
        extra["todos"] = c.execute(f"SELECT COUNT(*) FROM todos WHERE workspace_id=? AND (result_id IN ({q}) OR dedup_key LIKE ? OR action_link LIKE ?)",
                                   (ws, *result_ids, f"%{ref}%", f"%{ref}%")).fetchone()[0]
        extra["idempotency"] = c.execute("SELECT COUNT(*) FROM idempotency WHERE workspace_id=? AND response_json LIKE ?", (ws, f"%{ref}%")).fetchone()[0]
        extra["events"] = sum(c.execute("SELECT COUNT(*) FROM events WHERE workspace_id=? AND payload_json LIKE ?", (ws, f"%{n}%")).fetchone()[0]
                              for n in [*refs, *result_ids])
    report = ctx.kit.lifecycle.purge_items(ws, blob_ids=blob_ids, result_ids=result_ids, record_ids=record_ids,
                                           handoff_ids=gone_handoffs, refs=refs, drop_reminders=True)
    empty_folders = []
    if not keep_linked:
        for d in dossier_ids:   # a purchase folder made for this contract's link, now empty: its title came from the contract
            if ctx.db.one("SELECT 1 FROM dossier_items WHERE dossier_id=? AND workspace_id=?", (d, ws)) is None:
                empty_folders.append(d)
    # deleted through the lifecycle so the deletion is tombstoned and a restored backup does not bring the folder back
    extra["dossiers"] = ctx.kit.lifecycle.forget_dossiers(ws, empty_folders)
    remaining = remaining_traces(ctx.db, ws, ref, result_ids, blob_ids, proof_blobs, dossier_ids)
    kept = []
    if keep_linked:
        for x in linked:
            kept.append({"record_id": x["record_id"], "kind": x["kind"], "contract_fields": x["contract_fields"],
                         "notice_proof_files": x["notice_proof_blobs"], "purchase_folders": [d for d in dossier_ids if remaining["dossiers"]],
                         "why": "You chose to keep the link to your subscription record. It still holds these fields copied from this "
                                "contract and the notice-proof files you added. Purge this document again to delete them."})
    not_contract = []
    for sid in sorted({x["subscription_record_id"] for x in linked if x["subscription_record_id"]}):
        if ctx.db.one("SELECT 1 FROM records WHERE record_id=? AND workspace_id=?", (sid, ws)):
            not_contract.append({"record_id": sid, "kind": "subscription_record",
                                 "why": "Imported by you from the subscription record format, not taken from this contract; delete it from "
                                        "the subscription record itself if you no longer want it."})
    complete = all(v == 0 for v in remaining.values())
    if complete:
        note = "Deleted everything taken from this contract, including links and notice proofs."
    else:
        note = "Deleted the contract and its results. Kept, as you chose: " + ", ".join(
            f"{k['kind']} {k['record_id']} ({len(k['notice_proof_files'])} notice-proof file(s))" for k in kept) + ". Purge again to delete them."
    return {"document_ref": ref, "deleted": {"blobs": len(report["blobs"]), "results": len(result_ids), "records": len(record_ids),
                                             "linked_records": 0 if keep_linked else len(linked_ids),
                                             "notice_proof_files": 0 if keep_linked else len(proof_blobs), **extra},
            "kept_linked_records": kept, "kept_not_from_contract": not_contract, "remaining_traces": remaining, "complete": complete,
            "summary": note,
            "note": "Deleted from this workspace. The deletion is also written to the tombstone log so a restored backup does not bring it back."}


def remaining_traces(db, ws: str, ref: str, result_ids: list, blob_ids: list, proof_blobs=(), dossier_ids=()) -> dict:
    like = f"%{ref}%"
    q = ",".join("?" * len(result_ids)) or "''"
    allb = list(blob_ids) + [b for b in proof_blobs if b not in blob_ids]
    qb = ",".join("?" * len(allb)) or "''"
    qp = ",".join("?" * len(proof_blobs)) or "''"
    qd = ",".join("?" * len(dossier_ids)) or "''"
    return {
        "blobs": db.one(f"SELECT COUNT(*) n FROM blobs WHERE workspace_id=? AND (blob_id IN ({qb}) OR derived_from IN ({qb})) AND blob_id NOT IN ({qp})",
                        (ws, *allb, *allb, *proof_blobs))["n"],
        "results": db.one(f"SELECT COUNT(*) n FROM results WHERE workspace_id=? AND (result_id IN ({q}) OR body_json LIKE ? OR input_json LIKE ?)", (ws, *result_ids, like, like))["n"],
        "evidence": db.one(f"SELECT COUNT(*) n FROM evidence WHERE workspace_id=? AND (result_id IN ({q}) OR body_json LIKE ?)", (ws, *result_ids, like))["n"],
        "search_index": db.one(f"SELECT COUNT(*) n FROM search_index WHERE workspace_id=? AND result_id IN ({q})", (ws, *result_ids))["n"],
        "records": db.one("SELECT COUNT(*) n FROM records WHERE workspace_id=? AND product=? AND kind NOT IN ('subscription_link','notice_proof') AND (dedup_key LIKE ? OR body_json LIKE ?)",
                          (ws, NAME, f"{ref}%", like))["n"],
        "linked_records": db.one("SELECT COUNT(*) n FROM records WHERE workspace_id=? AND product=? AND kind IN ('subscription_link','notice_proof') AND (dedup_key LIKE ? OR body_json LIKE ?)",
                                 (ws, NAME, f"link:{ref}:%", like))["n"],
        "notice_proof_files": db.one(f"SELECT COUNT(*) n FROM blobs WHERE workspace_id=? AND blob_id IN ({qp})", (ws, *proof_blobs))["n"],
        "dossiers": db.one(f"SELECT COUNT(*) n FROM dossiers d WHERE d.workspace_id=? AND d.dossier_id IN ({qd}) AND NOT EXISTS "
                           f"(SELECT 1 FROM dossier_items i WHERE i.dossier_id=d.dossier_id)", (ws, *dossier_ids))["n"],
        "todos": db.one("SELECT COUNT(*) n FROM todos WHERE workspace_id=? AND (dedup_key LIKE ? OR action_link LIKE ?)", (ws, f"fp:{ref}%", like))["n"],
    }


# ---- optional Subscription Finder link (plan p.13: consent-based, nothing shared by default) ---------

SUBSCRIPTION_RECORD_FORMAT = "subscription_finder.subscription/1 (local stand-in)"


def h_sub_import(ctx, payload: dict) -> dict:
    if payload.get("consent") is not True:
        raise InputError("nothing is shared by default: send consent: true to keep this subscription record here")
    r = payload.get("record") or {}
    need = [k for k in ("service_name", "billing_cycle") if not r.get(k)]
    if need:
        raise InputError("record needs " + ", ".join(need))
    body = {"format": SUBSCRIPTION_RECORD_FORMAT, "service_name": str(r["service_name"])[:120], "merchant": str(r.get("merchant", ""))[:120],
            "billing_cycle": r["billing_cycle"], "amount": r.get("amount"), "next_renewal": r.get("next_renewal"),
            "source": "local stand-in for the Subscription Finder record format; no external service is called",
            "consented_at": now_iso()}
    with ctx.db.tx() as c:
        rid, _ = ctx.save_record(c, "subscription_record", body, dedup_key=f"sub:{body['service_name'].lower()}")
    return {"subscription_record_id": rid, "record": body}


def h_sub_link(ctx, payload: dict) -> dict:
    res = _stored_result(ctx, payload["result_id"])
    row = ctx.db.one("SELECT * FROM records WHERE record_id=? AND workspace_id=? AND kind='subscription_record'",
                     (payload["subscription_record_id"], ctx.workspace_id))
    if row is None:
        raise PermissionError("no such subscription record in this workspace")
    d = res["data"]
    card = next((c for c in d.get("cards", []) if c["type"] == "cancellation"), None)
    values = {"document_ref": d["document_ref"], "document_version": d.get("document_version_id"),
              "notice_method": ((card or {}).get("checks", {}).get("notice_method") or {}).get("text"),
              "cancel_notice_days": ((card or {}).get("checks", {}).get("days_ahead") or {}).get("value"),
              "document_title": d.get("document_title"), "quotes": "not carried"}
    prop = dossier.propose(ctx.db, ctx.workspace_id, res, "subscriptions", values, payload.get("dossier_id"))
    prop["subscription_record_id"] = payload["subscription_record_id"]
    prop["note"] = "Nothing is linked until you accept. Only the listed fields are carried; the contract text is not."
    return prop


def h_sub_confirm(ctx, payload: dict) -> dict:
    out = dossier.decide(ctx.db, ctx.workspace_id, payload["handoff_id"], bool(payload.get("accept")))
    if out["state"] != "accepted":
        return {**out, "link": None}
    row = ctx.db.one("SELECT * FROM handoffs WHERE handoff_id=? AND workspace_id=?", (payload["handoff_id"], ctx.workspace_id))
    fields = json.loads(row["fields_json"])
    body = {"subscription_record_id": payload["subscription_record_id"], "handoff_id": payload["handoff_id"], **fields,
            "dossier_id": out.get("dossier_id"),
            "contract_version_kept": fields.get("document_version"), "notice_proofs": [], "linked_at": now_iso()}
    with ctx.db.tx() as c:
        rid, _ = ctx.save_record(c, "subscription_link", body, dedup_key=f"link:{fields.get('document_ref')}:{payload['subscription_record_id']}")
    return {**out, "link_id": rid, "link": body}


def h_notice_proof(ctx, payload: dict) -> dict:
    row = ctx.db.one("SELECT * FROM records WHERE record_id=? AND workspace_id=? AND kind='subscription_link'", (payload["link_id"], ctx.workspace_id))
    if row is None:
        raise PermissionError("no such link in this workspace")
    body = json.loads(row["body_json"])
    text = str(payload.get("text", ""))
    if not text.strip():
        raise InputError("missing input: text (the notice you sent, or its confirmation)")
    blob = ctx.blobs.put(ctx.db, ctx.workspace_id, text.encode("utf-8"), "notice-proof.txt", "text/plain")
    proof = {"blob_id": blob, "sent_on": payload.get("sent_on"), "method": payload.get("method"), "added_at": now_iso(),
             "contract_version": body.get("document_version")}
    body["notice_proofs"].append(proof)
    with ctx.db.tx() as c:
        c.execute("UPDATE records SET body_json=?, version=version+1, updated_at=? WHERE record_id=?",
                  (json.dumps(body, sort_keys=True), now_iso(), payload["link_id"]))
    return {"link_id": payload["link_id"], "notice_proof": proof, "link": body}


EVIDENCE_DIR = __import__("pathlib").Path(__file__).resolve().parent.parent.parent / "evidence" / "fineprint"
EVAL_BATCHES = ("planted-clean-v1", "comparison-v1", "injections-v1", "real-v1", "heldout-v1", "long-document-v1")


def _eval_lines(name: str, ev: dict) -> list:
    """Numerator / denominator pairs for the first screen, taken from one evidence file."""
    m = ev["measured"]
    if name == "planted-clean-v1":
        return [("Planted clauses found", m["planted_found"], m["planted"]), ("False alarms on clean documents", m["clean_false_alarms"], m["clean"]),
                ("Amounts and periods read correctly", m["values_correct"], m["values_checked"])]
    if name == "comparison-v1":
        a, b = m["with_rule_checks"], m["prompt_only"]
        return [("Planted clauses found, prompt only", b["planted_found"], b["planted"]),
                ("Planted clauses found, with rule checks", a["planted_found"], a["planted"])]
    if name == "injections-v1":
        return [("Injected cases handled", m["handled"], m["cases"])]
    if name == "real-v1":
        return [("Labeled clause types found", m["labeled_present_pairs_found"], m["labeled_present_pairs"]),
                ("False alarms on types labeled absent", m["false_alarms_on_absent_pairs"], m["labeled_absent_pairs"]),
                ("Labeled notice periods read correctly", m["values_correct"], m["values_labeled"])]
    if name == "heldout-v1":
        return [("Planted clauses found", m["planted_found"], m["planted"]), ("False alarms on clean documents", m["clean_false_alarms"], m["clean"]),
                ("Amounts and periods read correctly", m["values_correct"], m["values_checked"])]
    if name == "long-document-v1":
        return [("Expected findings shown", m["expected_findings_shown"], m["expected_findings"]), ("Document checks passed", m["checks_passed"], m["checks"])]
    return []


def evaluation_summary(evidence_dir=None) -> dict:
    """Numbers for the first screen, read only from evidence files written by eval/fineprint/run.py.
    A batch whose file is missing, unreadable or has zero samples shows "Pending evaluation" (plan p.10)."""
    base = __import__("pathlib").Path(evidence_dir) if evidence_dir else EVIDENCE_DIR
    out = {"batches": {}, "simulated": True,
           "note": "Synthetic sets use fictional documents and a simulated model; the real set is 20 openly licensed agreements with one "
                   "annotator's labels. Held-out and real-document misses are published, not tuned away."}
    for name in EVAL_BATCHES:
        f = base / f"{name}.json"
        try:
            ev = json.loads(f.read_text()) if f.exists() else None
        except ValueError:
            ev = None
        if not ev or not ev.get("denominator"):
            out["batches"][name] = {"state": "Pending evaluation"}
            continue
        try:
            lines = [{"label": lab, "numerator": n, "denominator": d} for lab, n, d in _eval_lines(name, ev)]
        except (KeyError, TypeError):
            out["batches"][name] = {"state": "Pending evaluation", "why": "evidence file has an older shape"}
            continue
        out["batches"][name] = {"state": "measured", "lines": lines, "met": ev.get("met", {}), "rule_version": ev.get("rule_version"),
                                "dataset_version": ev.get("dataset_version"), "sample_source": ev.get("sample_source"),
                                "simulated_model": ev.get("simulated_model"), "file": f"evidence/fineprint/{name}.json"}
    return out


def h_evaluation(ctx, payload: dict):
    return evaluation_summary()


def on_superseded(ctx, conn, old_body: dict, new_result):
    """A correction makes a new result; the old one is stale and its reminders are revoked by the toolkit."""
    old_cards = {c["card_id"]: c["status"] for c in old_body.get("data", {}).get("cards", [])}
    new_result.data.setdefault("_correction", {})["previous_card_statuses"] = old_cards


PRODUCT = Product(
    name=NAME, title="Fine Print", rule_version=RULE_VERSION, on_superseded=on_superseded,
    endpoints=[
        Endpoint("POST", "/clauses/review", h_review, "review_clauses",
                 public_doc="Review a private document: quote locations, conditions, unread pages and questions"),
        Endpoint("POST", "/fineprint/documents", h_register, "register_document", returns_result=False,
                 public_doc="Upload or register a document (text pages, scanned pages, missing pages); add pages to re-run"),
        Endpoint("POST", "/fineprint/document", h_document, "read_document", required=("document_ref",), returns_result=False,
                 public_doc="Read a stored document's page register and text layer (for the reader)"),
        Endpoint("POST", "/fineprint/compare", h_compare, "compare_versions", public_doc="Compare two versions clause by clause"),
        Endpoint("POST", "/fineprint/batch", h_batch, "batch_review", public_doc="Review several documents at once"),
        Endpoint("POST", "/fineprint/questions/export", h_export, "export_questions", required=("result_id",), returns_result=False,
                 public_doc="Export the pre-signing questions as Markdown and JSON"),
        Endpoint("POST", "/fineprint/reminders", h_reminder, "set_contract_reminder", required=("result_id",),
                 public_doc="Turn a notice clause plus your date into a reminder (sign-in) or an .ics file"),
        Endpoint("POST", "/fineprint/purge", h_purge, "purge_document", required=("document_ref",), returns_result=False,
                 public_doc="Delete the original and every derived snippet"),
        Endpoint("POST", "/fineprint/subscriptions/import", h_sub_import, "import_subscription_record", needs_account=True, returns_result=False,
                 public_doc="save a Subscription Finder record (local stand-in, with consent)"),
        Endpoint("POST", "/fineprint/subscriptions/link", h_sub_link, "link_subscription", needs_account=True,
                 required=("result_id", "subscription_record_id"), returns_result=False, public_doc="propose linking a contract to a subscription record"),
        Endpoint("POST", "/fineprint/subscriptions/confirm", h_sub_confirm, "confirm_subscription_link", needs_account=True,
                 required=("handoff_id", "subscription_record_id"), returns_result=False, public_doc="accept or decline the proposed link"),
        Endpoint("POST", "/fineprint/evaluation", h_evaluation, "view_evaluation", returns_result=False,
                 public_doc="the evaluation numbers (numerators and denominators) read from the evidence files"),
        Endpoint("POST", "/fineprint/notice-proof", h_notice_proof, "add_notice_proof", needs_account=True, required=("link_id",),
                 returns_result=False, public_doc="keep proof of the cancellation notice you sent"),
    ],
)
