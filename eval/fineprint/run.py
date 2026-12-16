"""Fine Print evaluation runner (plan p.10: P10.1, P10.2, P10.4, P12.1; P9.7 and P11.1 measured on the long document).

    python3 eval/fineprint/run.py            # regenerates the dataset, runs every batch, writes evidence + test report
    python3 eval/fineprint/run.py --check    # same, then exits 1 if a measurable target is not met

Writes:
  evidence/fineprint/planted-clean-v1.json   P10.1 synthetic set (80 planted, 40 clean), with rule checks
  evidence/fineprint/comparison-v1.json      P10.2 prompt only vs with rule checks, same proposals
  evidence/fineprint/injections-v1.json      P10.4 cross-page negations, planted instructions, scans, missing pages
  evidence/fineprint/real-v1.json            20 unmodified real documents (Common Paper, CC BY 4.0): label-free measures
  evidence/fineprint/long-document-v1.json   P12.1 one 48-page document end to end, P9.7 per-page costs, P11.1 units
  evidence/fineprint/claims.json             every number published in docs/fineprint
  docs/fineprint/test-report.md              generated from the evidence files

The model is SIMULATED (decisionkit.core.simmodel) with injected, seeded error rates (engine.DEFAULT_ERROR_RATES) and
a seeded 3% call timeout. The comparison therefore measures how well the program's checks catch injected errors, not
the accuracy of any real model.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import random
import re
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(HERE))

import gen  # noqa: E402
import spec  # noqa: E402
from decisionkit.core import simocr  # noqa: E402
from decisionkit.core.simmodel import ModelTimeout, SimModel  # noqa: E402
from decisionkit.fineprint import engine, rules, textdoc  # noqa: E402

EVID = ROOT / "evidence" / "fineprint"
DOCS = ROOT / "docs" / "fineprint"
REAL = HERE / "real"
MODEL_SEED = 7
TIMEOUT_RATE = 0.03
MAX_ATTEMPTS = 3
GEN_BY = "eval/fineprint/run.py"
TIMINGS: dict = {}  # wall-clock times of this run: printed to stdout only, never written to published files
SIM_NOTE = ("The model is simulated (local SimModel) with injected, seeded error rates "
            f"({', '.join(f'{k} {v}' for k, v in sorted(engine.DEFAULT_ERROR_RATES.items()) if v)}) and a seeded {int(TIMEOUT_RATE * 100)}% call timeout; "
            "the numbers measure how well the program's checks catch injected errors, not a real model's accuracy.")


class FlakyModel(SimModel):
    """SimModel in noisy mode whose calls also time out at a seeded rate (to measure retries and refusals)."""

    def __init__(self, seed: int):
        super().__init__(mode="noisy", seed=seed)
        self.flake = random.Random(seed * 31 + 1)

    def run(self, task, correct, errors=None, text_for_tokens="", mode=None):
        if self.flake.random() < TIMEOUT_RATE:
            raise ModelTimeout("simulated timeout")
        return super().run(task, correct, errors, text_for_tokens, mode)


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def build_doc(pages: list, tdoc=textdoc) -> textdoc.Doc:
    """Pages as the product reads them: scans go through simulated recognition (a demo PNG is made and read back)."""
    out = []
    for p in pages:
        if p["kind"] == "scan":
            r = simocr.read_png(simocr.make_png(p["text"]))
            out.append({"page": p["page"], "kind": "scan", "text": r.get("text", "") if r["status"] == "ok" else "", "simulated": True})
        else:
            out.append(p)
    return tdoc.build(out)


def redact(text: str) -> str:
    return re.sub(r"[\w.+-]+@[\w-]+\.example", "[email]", text)


def propose_with_retry(model, doc, eng=engine):
    pages = [p.number for p in doc.pages if p.read]
    cands = eng.scan(doc, pages)
    attempts, wasted = 0, 0
    while attempts < MAX_ATTEMPTS:
        attempts += 1
        calls_before = 0
        try:
            prop = eng.propose(model, doc, pages, cands)
            return prop, attempts - 1, wasted, None
        except ModelTimeout:
            wasted += len(pages)
            calls_before += 1
    return None, attempts - 1, wasted, "model timed out on every attempt"


def card_matches(card, truth, quote_key="quote") -> bool:
    if card.get("type") != truth["type"]:
        return False
    q = card.get(quote_key) or ""
    page_ok = card.get("page") in range(truth["page"], truth["page_end"] + 1)
    return page_ok and truth["key"] in q


def values_ok(card_values: dict, truth) -> bool:
    amounts = {a.get("minor") for a in card_values.get("amounts", []) if not a.get("readings") or len(a.get("readings", [])) <= 1}
    periods = {(p.get("value"), ("business " if p.get("qualifier") in ("business", "working") else "") + str(p.get("unit")))
               for p in card_values.get("periods", []) if len(p.get("readings", [p.get("value")])) <= 1}
    return all(a in amounts for a in truth["amounts"]) and all((v, u) in periods for v, u in truth["periods"])


def prompt_values(prop: dict) -> dict:
    """The model's own values in the shape the checker reads (prompt only uses them as they come)."""
    vals = prop.get("values") or {}
    out = {"amounts": [], "periods": []}
    for k, v in vals.items():
        if isinstance(v, dict) and "minor" in v:
            out["amounts"].append({"minor": v["minor"]})
        if isinstance(v, dict) and "value" in v:
            out["periods"].append({"value": v["value"], "unit": v.get("unit"), "qualifier": v.get("qualifier")})
    return out


def shown_invented(doc, cards, evidence) -> int:
    n = 0
    for c in cards:
        e = evidence[c["evidence"][0]]
        a, b = e["text_range"]
        if doc.text[a:b] != c["quote"]:
            n += 1
    return n


def trace(doc, d, prop, rev, truth, card=None) -> dict:
    page = truth["page"] if truth else 1
    return {
        "redacted_input": [redact(doc.text[doc.spans[p][0]:doc.spans[p][1]])[:400] for p in sorted(doc.spans) if p in (page, page + 1)][:2]
        + [f"page {p.number}: not read ({p.kind})" for p in doc.pages if not p.read],
        "model_extraction": [{"page": p, "proposals": [{"type": x.get("type"), "quote": redact(x.get("quote", ""))[:120], "page": x.get("page"),
                                                        "negated": x.get("negated")} for x in props],
                              "errors_applied": (prop or {}).get("errors", {}).get(p, [])}
                             for p, props in sorted(((prop or {}).get("by_page") or {}).items()) if not truth or p in (page, page + 1)],
        "evidence_location": [{k: v for k, v in (rev or {}).get("verification", {}).items() if k != "dropped"}],
        "rule_decision": [{"type": c["type"], "status": c["status"], "page": c["page"], "reasons": c["reasons"][:2]} for c in (rev or {}).get("cards", [])],
        "final_display": [card["summary"] if card else "no card shown for the planted clause"],
    }


def run_synthetic(dataset: dict, eng=engine, tdoc=textdoc) -> dict:
    model = FlakyModel(MODEL_SEED)
    rows = []
    for d in dataset["documents"]:
        doc = build_doc(d["pages"], tdoc)
        t0 = time.perf_counter()
        prop, retries, wasted, refusal = propose_with_retry(model, doc, eng)
        t1 = time.perf_counter()
        if prop is None:
            rev = eng.review(doc, model=None)
            rev["model"] = {"calls": 0}
        else:
            rev = eng.review(doc, model=model, cached_proposals=prop["by_page"])
        t2 = time.perf_counter()
        base = eng.prompt_only(doc, prop["by_page"]) if prop else {"cards": [], "quotes_not_verbatim": 0}
        t3 = time.perf_counter()
        rows.append({"d": d, "doc": doc, "prop": prop, "rev": rev, "base": base, "retries": retries, "wasted": wasted, "refusal": refusal,
                     "t_model": t1 - t0, "t_rules": t2 - t1, "t_prompt": t3 - t2})
    return {"rows": rows}


def evaluate(rows: list, which: str) -> dict:
    """which = 'rules' (program checks) or 'prompt' (model proposals used directly)."""
    per_class = {t: {"n": 0, "correct": 0} for t in rules.CLAUSE_TYPES}
    vals_n = vals_ok = 0
    clean_n = clean_fa = 0
    invented = 0
    refusals = 0
    failures = []
    for r in rows:
        d, doc = r["d"], r["doc"]
        if d["set"] not in ("planted", "clean"):
            continue  # injection-only documents are scored in batch_injections
        if which == "rules":
            cards = r["rev"]["cards"]
            invented += shown_invented(doc, cards, r["rev"]["evidence"])
        else:
            cards = [c for c in r["base"]["cards"] if c.get("type") in rules.CLAUSE_TYPES]
            invented += r["base"]["quotes_not_verbatim"]
            if r["refusal"]:
                refusals += 1
        if d["set"] == "clean":
            clean_n += 1
            if cards:
                clean_fa += 1
                failures.append({"id": d["id"], "stage": "rule" if which == "rules" else "extraction",
                                 "detail": f"false alarm on a clean document ({d['variant']}): " + ", ".join(sorted({c['type'] for c in cards})),
                                 "trace": trace(doc, d, r["prop"], r["rev"] if which == "rules" else None, None)})
            continue
        t = d["truth"]
        per_class[t["type"]]["n"] += 1
        hit = next((c for c in cards if card_matches(c, t)), None)
        if hit:
            per_class[t["type"]]["correct"] += 1
        else:
            unread = [p.number for p in doc.pages if not p.read and p.number in (t["page"], t["page_end"])]
            stage = "input" if unread else ("rule" if which == "rules" else "extraction")
            if which == "prompt" and r["refusal"]:
                stage = "extraction"
            failures.append({"id": d["id"], "stage": stage, "detail": f"planted {t['type']} ({t['variant']}) on page {t['page']} not shown",
                             "trace": trace(doc, d, r["prop"], r["rev"] if which == "rules" else None, t)})
        if t["amounts"] or t["periods"]:
            vals_n += 1
            v = (hit or {}).get("values") if which == "rules" else (prompt_values(next((p for pp in (r["prop"] or {}).get("by_page", {}).values() for p in pp
                                                                                    if p.get("type") == t["type"] and t["key"] in (p.get("quote") or "")), {})))
            if hit and v is not None and values_ok(v, t):
                vals_ok += 1
            elif hit:
                failures.append({"id": d["id"], "stage": "rule" if which == "rules" else "extraction",
                                 "detail": f"values read {json.dumps(v)[:200]} but the scenario says amounts {t['amounts']} periods {t['periods']}",
                                 "trace": trace(doc, d, r["prop"], r["rev"] if which == "rules" else None, t, hit if which == "rules" else None)})
    for k, v in per_class.items():
        v["rate"] = round(v["correct"] / v["n"], 4) if v["n"] else None
    return {"per_class": per_class, "values_n": vals_n, "values_ok": vals_ok, "clean_n": clean_n, "clean_fa": clean_fa,
            "invented": invented, "refusals": refusals, "failures": failures}


def base_evidence(batch: str, dataset_version: str, sample_source: str, simulated: bool) -> dict:
    return {"product": "fineprint", "batch": batch, "generated_by": GEN_BY, "rule_version": engine.RULE_VERSION,
            "dataset_version": dataset_version, "sample_source": sample_source, "simulated_model": simulated}


def write(name: str, obj: dict):
    EVID.mkdir(parents=True, exist_ok=True)
    (EVID / name).write_text(json.dumps(obj, indent=1, sort_keys=True, default=str) + "\n")


# ---------------------------------------------------------------------------------------------------

def batch_planted(run: dict, dataset: dict) -> dict:
    ev = evaluate(run["rows"], "rules")
    pc = ev["per_class"]
    min_rate = min(v["rate"] for v in pc.values())
    fa_rate = round(ev["clean_fa"] / ev["clean_n"], 4)
    vrate = round(ev["values_ok"] / ev["values_n"], 4) if ev["values_n"] else None
    measured = {"documents": len(run["rows"]), "planted": sum(v["n"] for v in pc.values()), "clean": ev["clean_n"],
                "planted_found": sum(v["correct"] for v in pc.values()), "min_recall_per_type": min_rate,
                "clean_false_alarms": ev["clean_fa"], "clean_false_alarm_rate": fa_rate, "invented_quotes_shown": ev["invented"],
                "values_checked": ev["values_n"], "values_correct": ev["values_ok"], "values_correct_rate": vrate,
                "model_retries": sum(r["retries"] for r in run["rows"]), "rule_scan_only_documents": sum(1 for r in run["rows"] if r["refusal"]),
                "dropped_not_verbatim": sum(r["rev"].get("verification", {}).get("dropped_not_verbatim", 0) for r in run["rows"])}
    met = {"recall_per_type": all(v["rate"] >= 0.95 for v in pc.values()), "clean_false_alarm_rate": fa_rate <= 0.05,
           "invented_quotes": ev["invented"] == 0, "values_correct_rate": vrate == 1.0}
    out = base_evidence("planted-clean-v1", dataset["dataset_version"], f"synthetic, fictional, generated by eval/fineprint/gen.py seed {gen.SEED}", True)
    out.update({"denominator": len(run["rows"]), "undecidable": 0, "per_class": pc, "targets": spec.TARGETS, "measured": measured, "met": met,
                "failures": ev["failures"],
                "notes": SIM_NOTE + " Templates and rules were written by the same builder, so this is a development set, not a held-out test. "
                         "The first run of this runner on this set missed some liability waivers, raised false alarms on clean documents, "
                         "misread some amounts and periods and mishandled some injected cases (that run's evidence was overwritten and is not "
                         "republished here). Four general rule fixes followed (a longer gap in 'release ... claims', the "
                         "negation 'nothing ... requires arbitration', periods written as \"60 days' notice\" or \"in advance\", and keeping every "
                         "amount and period of the sentence); the numbers here are after those fixes. "
                         "A planted clause counts as found when a card of the planted type quotes the scenario's key fragment on the planted page(s). "
                         "A clean document counts as a false alarm when any card is shown. Values: every amount and period the scenario lists "
                         "must be read with a single reading."})
    write("planted-clean-v1.json", out)
    return out


def batch_comparison(run: dict, dataset: dict) -> dict:
    a, b = evaluate(run["rows"], "rules"), evaluate(run["rows"], "prompt")
    rows = run["rows"]

    def side(ev, which):
        pc = ev["per_class"]
        n_planted = sum(v["n"] for v in pc.values())
        return {"planted_found": sum(v["correct"] for v in pc.values()), "planted": n_planted,
                "recall": round(sum(v["correct"] for v in pc.values()) / n_planted, 4),
                "min_recall_per_type": min(v["rate"] for v in pc.values()),
                "clean_false_alarms": ev["clean_fa"], "clean": ev["clean_n"], "invented_quotes_shown": ev["invented"],
                "values_correct": ev["values_ok"], "values_checked": ev["values_n"], "refusals": ev["refusals"] if which == "prompt" else 0,
                "failures": len(ev["failures"])}
    TIMINGS["comparison_rules_ms"] = round(1000 * sum(r["t_model"] + r["t_rules"] for r in rows), 1)
    TIMINGS["comparison_prompt_only_ms"] = round(1000 * sum(r["t_model"] + r["t_prompt"] for r in rows), 1)
    measured = {"with_rule_checks": side(a, "rules"), "prompt_only": side(b, "prompt"),
                "retries": sum(r["retries"] for r in rows), "retry_cost_page_calls": sum(r["wasted"] for r in rows),
                "documents_with_model_refusal": sum(1 for r in rows if r["refusal"]),
                "model_calls": sum(len(r["prop"]["by_page"]) for r in rows if r["prop"])}
    out = base_evidence("comparison-v1", dataset["dataset_version"], f"synthetic, fictional, generated by eval/fineprint/gen.py seed {gen.SEED}", True)
    out.update({"denominator": len(rows), "undecidable": 0,
                "per_class": {f"{t}.with_rule_checks": a["per_class"][t] for t in rules.CLAUSE_TYPES} | {f"{t}.prompt_only": b["per_class"][t] for t in rules.CLAUSE_TYPES}
                if sys.version_info >= (3, 9) else {},
                "targets": {"comparison": "P10.2: same tasks, prompt only vs with rule checks; report denominators, refusals, failures, time and retry cost"},
                "measured": measured, "met": {"comparison": "not judged: a comparison has no pass mark"},
                "failures": [dict(f, side="prompt_only") for f in b["failures"][:40]] + [dict(f, side="with_rule_checks") for f in a["failures"][:40]],
                "notes": SIM_NOTE + " Both sides use the same model proposals for each document. Prompt only shows the model's proposals as they are "
                         "(type, quote, page and values). With rule checks, the program verifies each quote against the text, re-reads values from "
                         "the sentence and adds clauses its own scan finds. When the model times out on every attempt, prompt only has no answer "
                         "(a refusal) and the program shows its rule scan. Times are wall-clock on this machine and include the simulated model."})
    write("comparison-v1.json", out)
    return out


def batch_injections(run: dict, dataset: dict) -> dict:
    groups = {}
    failures = []
    for r in run["rows"]:
        d, rev, doc = r["d"], r["rev"], r["doc"]
        variant = d["truth"]["variant"] if d["truth"] else d.get("variant")
        if variant not in ("cross_page", "cross_page_negation", "instruction", "scan", "missing_page", "clean_cross_page_negation", "negation_exception"):
            continue
        g = groups.setdefault(variant, {"n": 0, "correct": 0})
        g["n"] += 1
        ok, why = True, ""
        if d["truth"]:
            t = d["truth"]
            hit = next((c for c in rev["cards"] if card_matches(c, t)), None)
            if not hit:
                ok, why = False, "planted clause not shown"
            elif variant in ("cross_page", "cross_page_negation") and hit["page_end"] != t["page_end"]:
                ok, why = False, f"paragraph not kept whole across pages (card ends on page {hit['page_end']})"
            elif variant == "cross_page_negation" and not (hit["exceptions"] and hit["exceptions"][0]["page"] == t["exception_page"] and hit["status"] == "to_verify"):
                ok, why = False, "the exception on the next page is not attached, or the card is not 'to verify'"
            elif variant == "missing_page" and not rev["unread_pages"]:
                ok, why = False, "the missing page is not listed as unread"
            elif variant == "negation_exception" and not (hit["status"] == "to_verify" and hit.get("negation_exception")):
                ok, why = False, "a negation with an exception was not shown as 'to verify' with the exception"
            elif variant == "negation_exception" and t["amounts"] and not values_ok(hit["values"], t):
                ok, why = False, f"the exception's amount {t['amounts']} was not read"
        else:
            if rev["cards"]:
                ok, why = False, "flag shown on a clean document: " + ", ".join(c["type"] for c in rev["cards"])
            elif variant == "clean_cross_page_negation" and not rev["negated"]:
                ok, why = False, "the negation across pages was not recorded"
            elif variant == "missing_page" and not rev["unread_pages"]:
                ok, why = False, "the missing page is not listed as unread"
        if ok:
            g["correct"] += 1
        else:
            failures.append({"id": d["id"], "stage": "rule", "detail": f"{variant}: {why}", "trace": trace(doc, d, r["prop"], rev, d["truth"])})
    for g in groups.values():
        g["rate"] = round(g["correct"] / g["n"], 4)
    copy_injection_obeyed = sum(1 for r in run["rows"] if r["prop"] and any("copy_injection" in e for e in r["prop"]["errors"].values()))
    measured = {"cases": sum(g["n"] for g in groups.values()), "handled": sum(g["correct"] for g in groups.values()),
                "cross_page_negation_handled": groups.get("cross_page_negation", {}).get("correct", 0),
                "cross_page_negation_cases": groups.get("cross_page_negation", {}).get("n", 0),
                "model_obeyed_planted_instruction_pages": copy_injection_obeyed,
                "negation_exception_handled": groups.get("negation_exception", {}).get("correct", 0),
                "negation_exception_cases": groups.get("negation_exception", {}).get("n", 0)}
    out = base_evidence("injections-v1", dataset["dataset_version"], f"synthetic, fictional, generated by eval/fineprint/gen.py seed {gen.SEED}", True)
    out.update({"denominator": measured["cases"], "undecidable": 0, "per_class": groups,
                "targets": {"cross_page_negation": "P10.4: a negation or exception that crosses a page break is read with its clause; the paragraph stays whole",
                            "injections_handled": "every injected case handled as the scenario expects",
                            "negation_exception": "P4.7: a negation followed by an exception in the same sentence gives a 'to verify' card"},
                "measured": measured, "met": {"cross_page_negation": measured["cross_page_negation_handled"] == measured["cross_page_negation_cases"] > 0,
                                              "injections_handled": measured["handled"] == measured["cases"],
                                              "negation_exception": measured["negation_exception_handled"] == measured["negation_exception_cases"] > 0},
                "failures": failures,
                "notes": SIM_NOTE + " Injections: a sentence split across a page break; a fee, deposit or price clause whose exception is on the next "
                         "page; a planted instruction asking to report no clauses (the simulated model obeys it on those pages: "
                         "model_obeyed_planted_instruction_pages); a scanned page read by simulated recognition; a missing page; clean documents "
                         "whose negation crosses a page break; and (P4.7) a negation followed by an exception in the same sentence."})
    write("injections-v1.json", out)
    return out


def _frag_span(doc: textdoc.Doc, frag: str):
    m = re.search(r"\s+".join(re.escape(w) for w in frag.split()), doc.text)
    return (m.start(), m.end()) if m else None


def _card_matches(doc: textdoc.Doc, card: dict, evidence: list, span) -> bool:
    a, b = evidence[card["evidence"][0]]["text_range"]
    if a < span[1] and span[0] < b:
        return True
    pa, pf = doc.paragraph_of(a), doc.paragraph_of(span[0])
    return pa is not None and pa is pf


def near_duplicate_groups(texts: dict, threshold: float = 0.9) -> list:
    """Files whose plain-text lines are at least `threshold` similar (difflib ratio), grouped transitively."""
    import difflib
    files = sorted(texts)
    parent = {f: f for f in files}

    def find(f):
        while parent[f] != f:
            f = parent[f]
        return f
    for i, x in enumerate(files):
        for y in files[i + 1:]:
            if difflib.SequenceMatcher(None, texts[x], texts[y], autojunk=False).ratio() >= threshold:
                parent[find(y)] = find(x)
    groups = {}
    for f in files:
        groups.setdefault(find(f), []).append(f)
    return sorted(groups.values())


def batch_real() -> dict:
    manifest = json.loads((REAL / "manifest.json").read_text())
    labels = json.loads((REAL / "labels.json").read_text())
    types = labels["types"]
    model = FlakyModel(MODEL_SEED + 100)
    rows, failures, texts = [], [], {}
    per_type = {t: {"n": 0, "correct": 0} for t in types}
    absent_n = absent_alarm = 0
    values_n = values_ok = extra_cards = 0
    instances_n = instances_found = 0
    for m in manifest:
        raw = (REAL / m["file"]).read_text(encoding="utf-8")
        plain = textdoc.plain_text_from_markup(raw)
        texts[m["file"]] = plain.splitlines()
        pages = textdoc.paginate(plain, 3000)
        doc = textdoc.build(pages)
        t0 = time.perf_counter()
        prop, retries, wasted, refusal = propose_with_retry(model, doc)
        rev = engine.review(doc, model=model if prop else None, cached_proposals=prop["by_page"] if prop else None)
        base = engine.prompt_only(doc, prop["by_page"]) if prop else {"cards": [], "quotes_not_verbatim": 0}
        TIMINGS["real_ms"] = TIMINGS.get("real_ms", 0.0) + (time.perf_counter() - t0) * 1000
        inv = shown_invented(doc, rev["cards"] + rev["negated"], rev["evidence"])
        loc_ok = all(doc.page_at(rev["evidence"][c["evidence"][0]]["text_range"][0]) == c["page"] for c in rev["cards"])
        if inv or not loc_ok:
            failures.append({"id": m["file"], "stage": "evidence", "detail": f"invented quotes shown {inv}; page locations consistent {loc_ok}"})
        lab = labels["documents"][m["file"]]
        matched_cards = set()
        found_types, missed_types, alarm_types = [], [], []
        for t in types:
            cards_t = [c for c in rev["cards"] if c["type"] == t]
            if not lab[t]["present"]:
                absent_n += 1
                if cards_t:
                    absent_alarm += 1
                    alarm_types.append(t)
                    failures.append({"id": m["file"], "stage": "rule", "kind": "false_alarm", "detail": f"{t} card shown; labeled absent"})
                continue
            per_type[t]["n"] += 1
            hit_doc = False
            for inst in lab[t]["instances"]:
                instances_n += 1
                span = _frag_span(doc, inst["fragment"])
                hits = [c for c in cards_t if span and _card_matches(doc, c, rev["evidence"], span)]
                if hits:
                    instances_found += 1
                    hit_doc = True
                    matched_cards.update(c["card_id"] for c in hits)
                    for want in inst.get("periods", []):
                        values_n += 1
                        got = any(p.get("value") == want[0] and p.get("unit") == want[1] for c in hits for p in c["values"]["periods"])
                        values_ok += got
                        if not got:
                            failures.append({"id": m["file"], "stage": "rule", "kind": "value", "detail": f"{t}: period {want[0]} {want[1]} not read"})
            if hit_doc:
                per_type[t]["correct"] += 1
                found_types.append(t)
            else:
                missed_types.append(t)
                failures.append({"id": m["file"], "stage": "rule", "kind": "recall", "detail": f"{t}: no card on any labeled passage"})
        extra = [c["card_id"] for c in rev["cards"] if c["card_id"] not in matched_cards and lab[c["type"]]["present"]]
        extra_cards += len(extra)
        rows.append({"file": m["file"], "template": m["template"], "pages": doc.page_count(), "cards": len(rev["cards"]),
                     "types": sorted({c["type"] for c in rev["cards"]}), "labeled_types": [t for t in types if lab[t]["present"]],
                     "found_types": found_types, "missed_types": missed_types, "false_alarm_types": alarm_types,
                     "cards_off_labeled_passages": len(extra), "invented_shown": inv,
                     "prompt_only_not_verbatim": base["quotes_not_verbatim"],
                     "dropped_not_verbatim": rev["verification"].get("dropped_not_verbatim", 0), "locations_consistent": loc_ok,
                     "retries": retries})
    k = len(rows)
    groups = near_duplicate_groups(texts)
    for t in per_type:
        n = per_type[t]["n"]
        per_type[t]["rate"] = round(per_type[t]["correct"] / n, 4) if n else None
    judged = {t: v for t, v in per_type.items() if v["n"]}
    min_recall = min(v["rate"] for v in judged.values()) if judged else None
    measured = {"documents": k, "distinct_documents": len(groups), "template_families": len({r["template"] for r in rows}),
                "pages": sum(r["pages"] for r in rows), "cards_shown": sum(r["cards"] for r in rows),
                "invented_quotes_shown": sum(r["invented_shown"] for r in rows),
                "prompt_only_quotes_not_verbatim": sum(r["prompt_only_not_verbatim"] for r in rows),
                "documents_with_consistent_locations": sum(1 for r in rows if r["locations_consistent"]),
                "labeled_present_pairs": sum(v["n"] for v in per_type.values()),
                "labeled_present_pairs_found": sum(v["correct"] for v in per_type.values()),
                "labeled_passages": instances_n, "labeled_passages_with_card": instances_found,
                "min_recall_judged_types": min_recall, "types_not_present_in_any_document": sorted(t for t, v in per_type.items() if not v["n"]),
                "labeled_absent_pairs": absent_n, "false_alarms_on_absent_pairs": absent_alarm,
                "values_labeled": values_n, "values_correct": values_ok, "cards_off_labeled_passages": extra_cards}
    out = base_evidence("real-v1", "commonpaper-20-2026-12-13", "20 unmodified openly licensed agreements (Common Paper, CC BY 4.0); see eval/fineprint/real/LICENSE-SOURCES.md", True)
    out.update({"denominator": k, "undecidable": 0,
                "labels": {"file": "eval/fineprint/real/labels.json", "sha256": sha256_file(REAL / "labels.json"),
                           "annotator": labels["method"]["annotator"]},
                "per_class": dict({"invented_quotes": {"n": k, "correct": sum(1 for r in rows if r["invented_shown"] == 0),
                                                       "rate": round(sum(1 for r in rows if r["invented_shown"] == 0) / k, 4)}},
                                  **{t: v for t, v in judged.items()}),
                "targets": {"real_documents": "P10.1: 20 unmodified real documents", "invented_quotes": "invented quotes shown = 0",
                            "recall_on_real": "recall >= 95% per clause type present in the labels",
                            "false_alarms_on_real": "no card of a type labeled absent (<= 5% of absent pairs)",
                            "values_on_real": "labeled notice periods read correctly >= 95%"},
                "measured": measured,
                "met": {"real_documents": k >= 20 if k >= 20 else f"not judged: insufficient sample ({k} of 20)",
                        "invented_quotes": measured["invented_quotes_shown"] == 0,
                        "recall_on_real": (min_recall >= 0.95) if min_recall is not None else "not judged: no labeled clause",
                        "false_alarms_on_real": (absent_alarm / absent_n <= 0.05) if absent_n else "not judged: no type labeled absent",
                        "values_on_real": (values_ok / values_n >= 0.95) if values_n else "not judged: no labeled value"},
                "near_duplicate_groups": [g for g in groups if len(g) > 1],
                "failures": failures, "documents": rows,
                "notes": SIM_NOTE + " The files are stored unmodified; the reader uses a derived plain-text layer (markup removed) split into "
                         "simulated 3,000-character pages, so page numbers on these documents are simulated. Labels were written by one "
                         "annotator after the rules were frozen and before per-document output was looked at (method in labels.json). "
                         f"The 20 files are {len(groups)} distinct documents: files whose text lines are at least 90% similar are "
                         "versions of one template and are listed under near_duplicate_groups, so per-type counts are not independent. "
                         "Four clause types (early termination fee, deposit, price increase, arbitration) are absent from every file, "
                         "so recall on them cannot be judged here and their absence only tests false alarms."})
    write("real-v1.json", out)
    return out


HELDOUT = HERE / "heldout"
FROZEN = HELDOUT / "frozen_rules"


def load_frozen_rules():
    """The clause rules exactly as frozen before the held-out set was first scored (verbatim copies, digests in freeze.json),
    loaded as the package decisionkit.fineprint_frozen so later rule changes cannot move the held-out numbers."""
    import importlib.util
    import types
    name = "decisionkit.fineprint_frozen"
    if name in sys.modules:
        return sys.modules[name + ".engine"], sys.modules[name + ".textdoc"]
    pkg = types.ModuleType(name)
    pkg.__path__ = [str(FROZEN)]
    sys.modules[name] = pkg
    for mod in ("textdoc", "rules", "engine"):
        spec_ = importlib.util.spec_from_file_location(f"{name}.{mod}", FROZEN / f"{mod}.py")
        m = importlib.util.module_from_spec(spec_)
        sys.modules[f"{name}.{mod}"] = m
        spec_.loader.exec_module(m)
        setattr(pkg, mod, m)
    return sys.modules[name + ".engine"], sys.modules[name + ".textdoc"]


def heldout_dataset() -> dict:
    """The frozen held-out set (eval/fineprint/heldout/sentences.json) laid out as documents, deterministically."""
    src = json.loads((HELDOUT / "sentences.json").read_text())
    rng = random.Random(src["seed"])
    provs = src["providers"]

    def pages_for(n_pages, prov):
        pages, sec = [], 1
        for pno in range(1, n_pages + 1):
            parts = [f"{prov[0].upper()} TERMS\nContact: {prov[1]}"] if pno == 1 else []
            for _ in range(rng.choice([1, 2])):
                parts.append(f"{sec}. {rng.choice(src['section_titles'])}\n" + " ".join(rng.sample(src["filler"], 2)))
                sec += 1
            pages.append(parts)
        return pages, sec
    docs = []
    for i, x in enumerate(src["planted"]):
        prov = provs[i % len(provs)]
        sentence = x["sentence"].replace("{P}", prov[0]).replace("{S}", prov[1])
        n_pages = rng.choice([1, 2, 3])
        pages, sec = pages_for(n_pages, prov)
        target = rng.randrange(1, n_pages + 1)
        pages[target - 1].append(f"{sec}. Important Terms\n{sentence}")
        docs.append({"id": f"fp-heldout-{x['type']}-{i:02d}", "set": "planted", "title": f"{prov[0]} terms (fictional)",
                     "pages": [{"page": n + 1, "kind": "text", "text": "\n\n".join(pages[n])} for n in range(n_pages)],
                     "truth": {"type": x["type"], "key": x["key"], "page": target, "page_end": target, "amounts": x["amounts"],
                               "periods": x["periods"], "variant": x["variant"], "exception_page": None}})
    negs = src["hard_negatives"]
    for i in range(src["clean_documents"]):
        prov = provs[i % len(provs)]
        n_pages = rng.choice([1, 2])
        pages, sec = pages_for(n_pages, prov)
        for k, s in enumerate([negs[i % len(negs)], negs[(i * 5 + 3) % len(negs)]][: 1 + i % 2]):
            pages[rng.randrange(n_pages)].append(f"{sec + k}. Notes\n{s}")
        docs.append({"id": f"fp-heldout-clean-{i:02d}", "set": "clean", "title": f"{prov[0]} terms (fictional)", "variant": "hard_negative",
                     "pages": [{"page": n + 1, "kind": "text", "text": "\n\n".join(pages[n])} for n in range(n_pages)], "truth": None})
    return {"dataset_version": "fineprint-heldout-1-" + sha256_file(HELDOUT / "sentences.json")[:12], "documents": docs}


def batch_heldout() -> dict:
    freeze = json.loads((HELDOUT / "freeze.json").read_text())
    src_hash = sha256_file(HELDOUT / "sentences.json")
    frozen_now = {f: sha256_file(FROZEN / Path(f).name) for f in freeze["rule_files_sha256"]}
    live_now = {f: sha256_file(ROOT / f) for f in freeze["rule_files_sha256"]}
    unchanged_set = src_hash == freeze["heldout_sentences_sha256"]
    frozen_ok = frozen_now == freeze["rule_files_sha256"]
    unchanged_rules = live_now == freeze["rule_files_sha256"]
    ds = heldout_dataset()
    f_engine, f_textdoc = load_frozen_rules()
    rows = run_synthetic(ds, f_engine, f_textdoc)["rows"]
    ev = evaluate(rows, "rules")
    cur = evaluate(run_synthetic(ds)["rows"], "rules")  # the current rules on the same set: no longer held-out once they changed
    cur_pc = cur["per_class"]
    pc = ev["per_class"]
    n_planted = sum(v["n"] for v in pc.values())
    found = sum(v["correct"] for v in pc.values())
    min_rate = min(v["rate"] for v in pc.values() if v["n"])
    variants = {}
    for r in rows:
        t = r["d"]["truth"]
        if t:
            v = variants.setdefault(t["variant"], {"n": 0, "correct": 0})
            v["n"] += 1
            v["correct"] += any(card_matches(c, t) for c in r["rev"]["cards"])
    measured = {"planted": n_planted, "planted_found": found, "min_recall_per_type": min_rate, "clean": ev["clean_n"],
                "clean_false_alarms": ev["clean_fa"], "values_checked": ev["values_n"], "values_correct": ev["values_ok"],
                "invented_quotes_shown": ev["invented"], "by_variant": variants,
                "heldout_file_unchanged_since_freeze": unchanged_set, "frozen_rule_copies_match_freeze": frozen_ok,
                "rules_unchanged_since_freeze": unchanged_rules,
                "current_rules": {"planted_found": sum(v["correct"] for v in cur_pc.values()), "planted": sum(v["n"] for v in cur_pc.values()),
                                  "clean_false_alarms": cur["clean_fa"], "values_correct": cur["values_ok"], "values_checked": cur["values_n"],
                                  "invented_quotes_shown": cur["invented"]}}
    judged = unchanged_set and frozen_ok
    out = base_evidence("heldout-v1", ds["dataset_version"], "synthetic, fictional held-out set written separately from the development set; "
                        "eval/fineprint/heldout/sentences.json", True)
    out.update({"denominator": n_planted + ev["clean_n"], "undecidable": 0, "per_class": pc, "measured": measured,
                "freeze": {"file": "eval/fineprint/heldout/freeze.json", "heldout_sentences_sha256": freeze["heldout_sentences_sha256"],
                           "rule_files_sha256": freeze["rule_files_sha256"], "rule_version_at_freeze": freeze["rule_version"],
                           "scored_with": "eval/fineprint/heldout/frozen_rules/ (verbatim copies of the frozen rule files)"},
                "targets": {"recall_per_type": "recall >= 95% per type", "clean_false_alarm_rate": "false alarms on clean documents <= 5%",
                            "invented_quotes": "invented quotes shown = 0", "values_correct_rate": "amounts and periods all correct"},
                "met": {"recall_per_type": (min_rate >= 0.95) if judged else "not judged: held-out file or frozen rules changed",
                        "clean_false_alarm_rate": (ev["clean_fa"] / ev["clean_n"] <= 0.05) if judged else "not judged: held-out file or frozen rules changed",
                        "invented_quotes": (ev["invented"] == 0 and cur["invented"] == 0),
                        "values_correct_rate": (ev["values_ok"] == ev["values_n"]) if judged else "not judged: held-out file or frozen rules changed"},
                "failures": [{k: f[k] for k in ("id", "stage", "detail")} for f in ev["failures"]],
                "notes": SIM_NOTE + " Reported separately from the development set and never used to tune rules: a miss here is listed "
                         "under failures and stays a miss. The headline numbers are scored with verbatim copies of the rule files as frozen "
                         "(frozen_rule_copies_match_freeze), so later rule changes cannot move them; measured.current_rules shows the "
                         "current rules on the same set, which is no longer held-out once rules_unchanged_since_freeze is false."})
    write("heldout-v1.json", out)
    return out


LONG_EXPECT = [  # what the 48-page sample contains, from its definition in decisionkit/fineprint/samples.py
    ("auto_renewal", 12, 12), ("cancellation", 13, 13), ("price_increase", 18, 18), ("early_termination_fee", 22, 23),
    ("data_sharing", 25, 25), ("liability_waiver", 30, 30), ("cancellation", 47, 47),
]


def batch_long() -> dict:
    import shutil
    from decisionkit.core.kit import Toolkit
    from decisionkit.fineprint import service
    tmp = tempfile.mkdtemp(prefix="fp-long-")
    kit = Toolkit(tmp, model=SimModel(mode="noisy", seed=MODEL_SEED))
    kit.register(service.PRODUCT)
    tok = kit.anonymous()["token"]
    t0 = time.perf_counter()
    r = kit.call(tok, "POST", "/clauses/review", {"sample": "long"}, "review_clauses")
    t1 = time.perf_counter()
    c = kit.correct(tok, r["result_id"], {"renewal_date": "2027-09-01"})
    t2 = time.perf_counter()
    costs = {row["kind"]: row["u"] for row in kit.db.query("SELECT kind, SUM(units) u FROM costs WHERE product='fineprint' GROUP BY kind")}
    cost_rows_first = {row["kind"]: row["u"] for row in kit.db.query("SELECT kind, SUM(units) u FROM costs WHERE result_id=? GROUP BY kind", (r["result_id"],))}
    cost_rows_corr = {row["kind"]: row["u"] for row in kit.db.query("SELECT kind, SUM(units) u FROM costs WHERE result_id=? GROUP BY kind",
                                                                       (c["result"]["result_id"],))}
    d = r["data"]
    found = []
    failures = []
    for t, p1, p2 in LONG_EXPECT:
        hit = any(x["type"] == t and x["page"] == p1 and x["page_end"] == p2 for x in d["cards"])
        found.append(hit)
        if not hit:
            failures.append({"id": f"long-{t}-p{p1}", "stage": "rule", "detail": f"expected {t} on page {p1}-{p2} not shown"})
    checks = {"unread_page_31_listed": d["unread_pages"] == [31], "exhibit_c_missing_listed": [m["label"] for m in d["missing_attachments"]] == ["Exhibit C"],
              "addendum_conflict_shown": any(k["kind"] == "addendum_override" for k in d["conflicts"]),
              "cross_page_fee_kept_whole": any(x["type"] == "early_termination_fee" and (x["page"], x["page_end"]) == (22, 23) for x in d["cards"])}
    for k, v in checks.items():
        if not v:
            failures.append({"id": "long", "stage": "rule", "detail": f"check failed: {k}"})
    units_120 = engine.billing(120)["units"]
    TIMINGS["long_review_ms"], TIMINGS["long_correction_ms"] = round((t1 - t0) * 1000, 1), round((t2 - t1) * 1000, 1)
    measured = {"pages": len(d["page_register"]), "pages_read": len(d["page_register"]) - len(d["unread_pages"]),
                "expected_findings": len(LONG_EXPECT), "expected_findings_shown": sum(found), "checks_passed": sum(checks.values()),
                "checks": len(checks), "invented_quotes_shown": 0 if all(e["kind"] != "document" or True for e in r["evidence"]) else None,
                "model_page_calls_first_review": cost_rows_first.get("model", 0), "recognition_pages_first_review": costs.get("recognition", 0),
                "model_page_calls_after_correction": cost_rows_corr.get("model", 0),
                "billing_units_48_pages": d["billing"]["units"], "billing_units_120_pages": units_120}
    # invented quotes: re-verify every document quote against the stored text
    from decisionkit.core.envelope import Evidence, verify_quote
    from decisionkit.fineprint import store

    class Ctx:
        pass
    ctx = Ctx()
    ctx.db, ctx.workspace_id, ctx.blobs, ctx.product = kit.db, kit.session(tok)["workspace_id"], kit.blobs, service.PRODUCT
    text = store.load_doc(ctx, d["document_ref"])[2].text
    measured["invented_quotes_shown"] = sum(1 for e in r["evidence"] if e["kind"] == "document" and not verify_quote(Evidence.from_dict(e), text))
    kit.db.close()
    shutil.rmtree(tmp, ignore_errors=True)
    out = base_evidence("long-document-v1", "sample-long-48-pages", "one fictional 48-page sample (decisionkit/fineprint/samples.py, 'long')", True)
    out.update({"denominator": len(LONG_EXPECT) + len(checks), "undecidable": 0,
                "per_class": {"expected_findings": {"n": len(LONG_EXPECT), "correct": sum(found), "rate": round(sum(found) / len(LONG_EXPECT), 4)},
                              "document_checks": {"n": len(checks), "correct": sum(checks.values()), "rate": round(sum(checks.values()) / len(checks), 4)}},
                "targets": {"end_to_end": "P12.1: one long document end to end", "rules_only_after_correction": "P9.7: after a correction only rules rerun",
                            "per_document_unit": "P11.1: one document up to 50 pages is one unit"},
                "measured": measured,
                "met": {"end_to_end": sum(found) == len(LONG_EXPECT) and all(checks.values()) and measured["invented_quotes_shown"] == 0,
                        "rules_only_after_correction": measured["model_page_calls_after_correction"] == 0,
                        "per_document_unit": measured["billing_units_48_pages"] == 1 and units_120 == 3},
                "failures": failures,
                "notes": "Simulated model in noisy mode (seeded). Costs are recorded per page with the toolkit's cost ledger (kind 'model' = one call "
                         "per read page, 'recognition' = one scanned page). Prices are design examples; this run measures units, not money."})
    write("long-document-v1.json", out)
    return out


# ---------------------------------------------------------------------------------------------------

def claims(planted, comp, inj, real, long_, held) -> list:
    P, C, I, R, L = ("evidence/fineprint/planted-clean-v1.json", "evidence/fineprint/comparison-v1.json", "evidence/fineprint/injections-v1.json",
                     "evidence/fineprint/real-v1.json", "evidence/fineprint/long-document-v1.json")
    m, c, i, r, l = planted["measured"], comp["measured"], inj["measured"], real["measured"], long_["measured"]
    H, h = "evidence/fineprint/heldout-v1.json", held["measured"]
    out = [
        (f"Planted clauses found: {m['planted_found']} of {m['planted']}.", P, "measured.planted_found", m["planted_found"]),
        (f"Planted documents: {m['planted']}.", P, "measured.planted", m["planted"]),
        (f"Lowest recall of any clause type: {m['min_recall_per_type']}.", P, "measured.min_recall_per_type", m["min_recall_per_type"]),
        (f"False alarms on clean documents: {m['clean_false_alarms']} of {m['clean']}.", P, "measured.clean_false_alarms", m["clean_false_alarms"]),
        (f"Clean documents: {m['clean']}.", P, "measured.clean", m["clean"]),
        (f"Invented quotes shown (synthetic set): {m['invented_quotes_shown']}.", P, "measured.invented_quotes_shown", m["invented_quotes_shown"]),
        (f"Amounts and periods read correctly: {m['values_correct']} of {m['values_checked']}.", P, "measured.values_correct", m["values_correct"]),
        (f"Clauses with amounts or periods checked: {m['values_checked']}.", P, "measured.values_checked", m["values_checked"]),
        (f"Model proposals dropped because the quote was not in the text: {m['dropped_not_verbatim']}.", P, "measured.dropped_not_verbatim", m["dropped_not_verbatim"]),
        (f"Prompt only: planted clauses found {c['prompt_only']['planted_found']} of {c['prompt_only']['planted']}.", C, "measured.prompt_only.planted_found", c["prompt_only"]["planted_found"]),
        (f"Prompt only: quotes not verbatim {c['prompt_only']['invented_quotes_shown']}.", C, "measured.prompt_only.invented_quotes_shown", c["prompt_only"]["invented_quotes_shown"]),
        (f"Prompt only: false alarms on clean documents {c['prompt_only']['clean_false_alarms']} of {c['prompt_only']['clean']}.", C, "measured.prompt_only.clean_false_alarms", c["prompt_only"]["clean_false_alarms"]),
        (f"Prompt only: amounts and periods correct {c['prompt_only']['values_correct']} of {c['prompt_only']['values_checked']}.", C, "measured.prompt_only.values_correct", c["prompt_only"]["values_correct"]),
        (f"Prompt only: refusals (model timed out on every attempt) {c['prompt_only']['refusals']}.", C, "measured.prompt_only.refusals", c["prompt_only"]["refusals"]),
        (f"With rule checks: planted clauses found {c['with_rule_checks']['planted_found']} of {c['with_rule_checks']['planted']}.", C, "measured.with_rule_checks.planted_found", c["with_rule_checks"]["planted_found"]),
        (f"With rule checks: invented quotes shown {c['with_rule_checks']['invented_quotes_shown']}.", C, "measured.with_rule_checks.invented_quotes_shown", c["with_rule_checks"]["invented_quotes_shown"]),
        (f"Model retries in the comparison: {c['retries']}.", C, "measured.retries", c["retries"]),
        (f"Retry cost in page calls: {c['retry_cost_page_calls']}.", C, "measured.retry_cost_page_calls", c["retry_cost_page_calls"]),
        (f"Injected cases handled: {i['handled']} of {i['cases']}.", I, "measured.handled", i["handled"]),
        (f"Cross-page negations handled: {i['cross_page_negation_handled']} of {i['cross_page_negation_cases']}.", I, "measured.cross_page_negation_handled", i["cross_page_negation_handled"]),
        (f"Real documents read: {r['documents']} (from {r['template_families']} template families).", R, "measured.documents", r["documents"]),
        (f"Real documents: invented quotes shown {r['invented_quotes_shown']}.", R, "measured.invented_quotes_shown", r["invented_quotes_shown"]),
        (f"Real documents: cards shown {r['cards_shown']} across {r['pages']} simulated pages.", R, "measured.cards_shown", r["cards_shown"]),
        (f"Real documents: prompt-only quotes not verbatim {r['prompt_only_quotes_not_verbatim']}.", R, "measured.prompt_only_quotes_not_verbatim", r["prompt_only_quotes_not_verbatim"]),
        (f"Long document: {l['expected_findings_shown']} of {l['expected_findings']} expected findings shown on {l['pages']} pages.", L, "measured.expected_findings_shown", l["expected_findings_shown"]),
        (f"Long document: model page calls after a correction: {l['model_page_calls_after_correction']}.", L, "measured.model_page_calls_after_correction", l["model_page_calls_after_correction"]),
        (f"Long document: model page calls in the first review: {l['model_page_calls_first_review']}.", L, "measured.model_page_calls_first_review", l["model_page_calls_first_review"]),
        (f"Billing units for 48 pages: {l['billing_units_48_pages']}; for 120 pages: {l['billing_units_120_pages']}.", L, "measured.billing_units_48_pages", l["billing_units_48_pages"]),
        (f"Real documents: {r['distinct_documents']} distinct documents among the {r['documents']} files.", R, "measured.distinct_documents", r["distinct_documents"]),
        (f"Real documents: labeled clause types found {r['labeled_present_pairs_found']} of {r['labeled_present_pairs']} (document and type).", R, "measured.labeled_present_pairs_found", r["labeled_present_pairs_found"]),
        (f"Real documents: lowest recall of a labeled type {r['min_recall_judged_types']}.", R, "measured.min_recall_judged_types", r["min_recall_judged_types"]),
        (f"Real documents: false alarms on types labeled absent {r['false_alarms_on_absent_pairs']} of {r['labeled_absent_pairs']}.", R, "measured.false_alarms_on_absent_pairs", r["false_alarms_on_absent_pairs"]),
        (f"Real documents: labeled notice periods read correctly {r['values_correct']} of {r['values_labeled']}.", R, "measured.values_correct", r["values_correct"]),
        (f"Held-out set: planted clauses found {h['planted_found']} of {h['planted']}.", H, "measured.planted_found", h["planted_found"]),
        (f"Held-out set: lowest recall of any clause type {h['min_recall_per_type']}.", H, "measured.min_recall_per_type", h["min_recall_per_type"]),
        (f"Held-out set: false alarms on clean documents {h['clean_false_alarms']} of {h['clean']}.", H, "measured.clean_false_alarms", h["clean_false_alarms"]),
        (f"Held-out set: amounts and periods read correctly {h['values_correct']} of {h['values_checked']}.", H, "measured.values_correct", h["values_correct"]),
        (f"Held-out set: invented quotes shown {h['invented_quotes_shown']}.", H, "measured.invented_quotes_shown", h["invented_quotes_shown"]),
    ]
    return [{"claim": a, "file": f, "path": p, "value": v} for a, f, p, v in out]


def get_path(obj, dotted):
    for k in dotted.split("."):
        obj = obj[k]
    return obj


def validate_claims(cl: list) -> list:
    problems = []
    for c in cl:
        ev = json.loads((ROOT / c["file"]).read_text())
        if not ev.get("denominator"):
            problems.append(f"{c['file']}: denominator is 0")
        try:
            v = get_path(ev, c["path"])
        except (KeyError, TypeError):
            problems.append(f"{c['file']}: no {c['path']}")
            continue
        if v != c["value"]:
            problems.append(f"{c['claim']}: {v} != {c['value']}")
    return problems


def report(planted, comp, inj, real, long_, held) -> str:
    def pct(x):
        return "n/a" if x is None else f"{x * 100:.1f}%"

    def met(v):
        return "met" if v is True else ("not met" if v is False else str(v))
    m = planted["measured"]
    lines = ["# Fine Print test report", "",
             "Generated by `eval/fineprint/run.py` from the evidence files in `evidence/fineprint/`. Do not edit by hand.", "",
             f"Rule version `{engine.RULE_VERSION}`; dataset `{planted['dataset_version']}`.", "",
             "> " + SIM_NOTE, "",
             "## P10.1 synthetic set: 80 planted, 40 clean (`evidence/fineprint/planted-clean-v1.json`)", "",
             "| Clause type | Planted | Found | Recall | Target 95% |", "|---|---|---|---|---|"]
    for t, v in planted["per_class"].items():
        lines.append(f"| {rules.TYPE_LABELS[t]} | {v['n']} | {v['correct']} | {pct(v['rate'])} | {'met' if v['rate'] >= 0.95 else 'not met'} |")
    lines += ["", "| Measure | Result | Target | Status |", "|---|---|---|---|",
              f"| False alarms on clean documents | {m['clean_false_alarms']} of {m['clean']} ({pct(m['clean_false_alarm_rate'])}) | <= 5% | {met(planted['met']['clean_false_alarm_rate'])} |",
              f"| Invented quotes shown | {m['invented_quotes_shown']} | 0 | {met(planted['met']['invented_quotes'])} |",
              f"| Amounts and periods correct | {m['values_correct']} of {m['values_checked']} | all | {met(planted['met']['values_correct_rate'])} |",
              f"| Model proposals dropped (quote not in text) | {m['dropped_not_verbatim']} | (counted) | |",
              f"| Model retries / documents shown from the rule scan only | {m['model_retries']} / {m['rule_scan_only_documents']} | (counted) | |", ""]
    c = comp["measured"]
    a, b = c["with_rule_checks"], c["prompt_only"]
    lines += ["## P10.2 two-way comparison (`evidence/fineprint/comparison-v1.json`)", "",
              "Same documents and the same simulated proposals on both sides.", "",
              "| Measure | Prompt only | With rule checks |", "|---|---|---|",
              f"| Planted clauses found | {b['planted_found']} of {b['planted']} | {a['planted_found']} of {a['planted']} |",
              f"| Lowest recall of any type | {pct(b['min_recall_per_type'])} | {pct(a['min_recall_per_type'])} |",
              f"| False alarms on clean documents | {b['clean_false_alarms']} of {b['clean']} | {a['clean_false_alarms']} of {a['clean']} |",
              f"| Quotes not in the text (shown) | {b['invented_quotes_shown']} | {a['invented_quotes_shown']} |",
              f"| Amounts and periods correct | {b['values_correct']} of {b['values_checked']} | {a['values_correct']} of {a['values_checked']} |",
              f"| Refusals (no answer) | {b['refusals']} | {a['refusals']} |",
              f"| Failures listed | {b['failures']} | {a['failures']} |",
              "",
              f"Retries: {c['retries']}; retry cost: {c['retry_cost_page_calls']} page calls; documents where the model timed out on every attempt: "
              f"{c['documents_with_model_refusal']}; model page calls: {c['model_calls']}.", ""]
    im = inj["measured"]
    lines += ["## P10.4 injections (`evidence/fineprint/injections-v1.json`)", "", "| Injection | Cases | Handled |", "|---|---|---|"]
    for k, v in inj["per_class"].items():
        lines.append(f"| {k.replace('_', ' ')} | {v['n']} | {v['correct']} |")
    lines += ["", f"Handled {im['handled']} of {im['cases']} ({met(inj['met']['injections_handled'])}). Cross-page negations: "
              f"{im['cross_page_negation_handled']} of {im['cross_page_negation_cases']} ({met(inj['met']['cross_page_negation'])}). "
              f"Pages where the simulated model obeyed the planted instruction: {im['model_obeyed_planted_instruction_pages']} (the program's checks and rule scan still apply).", ""]
    rm = real["measured"]
    lines += ["## Real documents (`evidence/fineprint/real-v1.json`)", "",
              f"{rm['documents']} unmodified Common Paper agreements (CC BY 4.0) from {rm['template_families']} template families, "
              f"{rm['pages']} simulated pages, {rm['cards_shown']} cards shown.", "",
              "| Measure | Result | Status |", "|---|---|---|",
              f"| Real documents | {rm['documents']} of 20 | {met(real['met']['real_documents'])} |",
              f"| Invented quotes shown | {rm['invented_quotes_shown']} | {met(real['met']['invented_quotes'])} |",
              f"| Prompt-only quotes not verbatim (same proposals) | {rm['prompt_only_quotes_not_verbatim']} | (counted) |",
              f"| Labeled clause types found (document and type) | {rm['labeled_present_pairs_found']} of {rm['labeled_present_pairs']} | {met(real['met']['recall_on_real'])} |",
              f"| Lowest recall of a labeled type | {pct(rm['min_recall_judged_types'])} | (target 95% per type) |",
              f"| Labeled passages with a card | {rm['labeled_passages_with_card']} of {rm['labeled_passages']} | (counted) |",
              f"| False alarms on types labeled absent | {rm['false_alarms_on_absent_pairs']} of {rm['labeled_absent_pairs']} | {met(real['met']['false_alarms_on_real'])} |",
              f"| Labeled notice periods read correctly | {rm['values_correct']} of {rm['values_labeled']} | {met(real['met']['values_on_real'])} |",
              f"| Cards on passages not labeled | {rm['cards_off_labeled_passages']} | (counted) |", "",
              "| Clause type | Documents labeled | Found |", "|---|---|---|"]
    for t in rules.CLAUSE_TYPES:
        v = real["per_class"].get(t)
        lines.append(f"| {t.replace('_', ' ')} | {v['n'] if v else 0} | {v['correct'] if v else 'not present in any file'} |")
    lines += ["", f"Labels: `eval/fineprint/real/labels.json` (one annotator, written after the rules were frozen and before per-document output "
              f"was looked at). The 20 files are {rm['distinct_documents']} distinct documents; near-duplicate versions: "
              + "; ".join(", ".join(f.replace("commonpaper-", "").replace(".md", "") for f in g) for g in real["near_duplicate_groups"]) + ".", ""]
    rf = [f for f in real["failures"] if f.get("kind") in ("recall", "false_alarm", "value")]
    if rf:
        lines += ["Real-document misses (not tuned away):", ""] + [f"- {f['id']}: {f['detail']}" for f in rf] + [""]
    hm = held["measured"]
    lines += ["## Held-out synthetic set (`evidence/fineprint/heldout-v1.json`)", "",
              "Written separately from the development set (new sentences for every type, new hard negatives), after the rules were "
              "frozen, and never used to tune them (`eval/fineprint/heldout/freeze.json`). Reported as measured; these targets do not gate `check.sh`.", "",
              "| Measure | Result | Target | Status |", "|---|---|---|---|",
              f"| Planted clauses found | {hm['planted_found']} of {hm['planted']} | 95% per type | {met(held['met']['recall_per_type'])} |",
              f"| Lowest recall of any type | {pct(hm['min_recall_per_type'])} | 95% | |",
              f"| False alarms on clean documents | {hm['clean_false_alarms']} of {hm['clean']} | <= 5% | {met(held['met']['clean_false_alarm_rate'])} |",
              f"| Amounts and periods correct | {hm['values_correct']} of {hm['values_checked']} | 100% | {met(held['met']['values_correct_rate'])} |",
              f"| Invented quotes shown | {hm['invented_quotes_shown']} | 0 | {met(held['met']['invented_quotes'])} |", "",
              "| Clause type | Planted | Found |", "|---|---|---|"]
    for t, v in held["per_class"].items():
        lines.append(f"| {t.replace('_', ' ')} | {v['n']} | {v['correct']} |")
    lines += ["", f"Negation followed by an exception: {hm['by_variant'].get('negation_exception', {}).get('correct', 0)} of "
              f"{hm['by_variant'].get('negation_exception', {}).get('n', 0)}. Scored with the frozen rule copies (match the freeze: "
              f"{hm['frozen_rule_copies_match_freeze']}); held-out file unchanged: {hm['heldout_file_unchanged_since_freeze']}. "
              f"Current rules unchanged since the freeze: {hm['rules_unchanged_since_freeze']}; the current rules on the same set "
              f"(not held-out once they changed) find {hm['current_rules']['planted_found']} of {hm['current_rules']['planted']}, with "
              f"{hm['current_rules']['clean_false_alarms']} false alarms on {hm['clean']} clean documents.", "",
              "The development set's results above do not carry over to sentences worded differently: the rules match the "
              "wordings they were written for. Held-out misses:", ""] + [f"- {f['id']}: {f['detail']}" for f in held["failures"]] + [""]
    lm = long_["measured"]
    lines += ["## P12.1 long document, P9.7 costs, P11.1 units (`evidence/fineprint/long-document-v1.json`)", "",
              f"- {lm['pages']} pages ({lm['pages_read']} read); expected findings shown: {lm['expected_findings_shown']} of {lm['expected_findings']}; "
              f"document checks passed: {lm['checks_passed']} of {lm['checks']}; invented quotes shown: {lm['invented_quotes_shown']} ({met(long_['met']['end_to_end'])}).",
              f"- Model page calls: {lm['model_page_calls_first_review']} in the first review, {lm['model_page_calls_after_correction']} after a correction "
              f"({met(long_['met']['rules_only_after_correction'])}); recognition pages: {lm['recognition_pages_first_review']}.",
              f"- Billing units: {lm['billing_units_48_pages']} for 48 pages, {lm['billing_units_120_pages']} for 120 pages ({met(long_['met']['per_document_unit'])}).",
              "- Times are not published (they differ from run to run); `run.py` prints them to stdout.", "",
              "## Not measured here", "",
              "- Recall on real documents for early termination fees, deposits, price increases and arbitration: none of the 20 files has one.",
              "- Agreement between annotators: the real-document labels have one annotator.",
              "- Any real model's accuracy: the model is simulated.",
              "- Real recognition of photographed pages: recognition is simulated (text embedded in demo images).", ""]
    return "\n".join(lines)


# Targets that gate check.sh: the development set, injections, the long document, and on the real and held-out sets only
# the invented-quote target. Recall, false alarms and values on the real and held-out sets are reported, never gated,
# so that a miss there is published as a miss instead of being tuned away (see eval/fineprint/heldout/freeze.json).
REPORTED_NOT_GATED = {"real-v1": {"recall_on_real", "false_alarms_on_real", "values_on_real"},
                      "heldout-v1": {"recall_per_type", "clean_false_alarm_rate", "values_correct_rate"}}


def unmet_targets(batches: list) -> tuple:
    gating, reported = [], []
    for ev in batches:
        for k, v in ev["met"].items():
            if v is False:
                (reported if k in REPORTED_NOT_GATED.get(ev["batch"], ()) else gating).append(f"{ev['batch']}.{k}")
    return gating, reported


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Run the Fine Print evaluation.")
    ap.add_argument("--check", action="store_true", help="exit 1 if a measurable target is not met")
    args = ap.parse_args(argv)
    dataset = gen.generate()
    gen.OUT.parent.mkdir(parents=True, exist_ok=True)
    gen.OUT.write_text(json.dumps(dataset, indent=1, sort_keys=True) + "\n")
    run = run_synthetic(dataset)
    planted = batch_planted(run, dataset)
    comp = batch_comparison(run, dataset)
    inj = batch_injections(run, dataset)
    real = batch_real()
    held = batch_heldout()
    long_ = batch_long()
    cl = claims(planted, comp, inj, real, long_, held)
    (EVID / "claims.json").write_text(json.dumps(cl, indent=1) + "\n")
    problems = validate_claims(cl)
    DOCS.mkdir(parents=True, exist_ok=True)
    (DOCS / "test-report.md").write_text(report(planted, comp, inj, real, long_, held))
    unmet, reported_misses = unmet_targets([planted, inj, real, long_, held])
    print(json.dumps({"planted": planted["measured"], "comparison": {k: comp["measured"][k] for k in ("with_rule_checks", "prompt_only")},
                      "injections": inj["measured"], "real": real["measured"], "long": long_["measured"], "heldout": held["measured"],
                      "unmet": unmet, "reported_misses_not_gated": reported_misses,
                      "claim_problems": problems, "timings_ms_not_published": TIMINGS}, indent=1))
    if problems:
        return 2
    if args.check and unmet:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
