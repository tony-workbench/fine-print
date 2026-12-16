"""Fine Print steps of the plan's end-to-end cases (plan p.8), callable by the integrator.

case_a_step02: Case A, step 02. A seller's service plan renews automatically; the seller then supplies a version
    with the renewal removed; Fine Print compares the two. The user verifies the change and pays on their own.
case_b: Case B. A gym member uploads the contract; Fine Print locates the written-cancellation requirement; the user
    adds the contract anniversary and confirms; a reminder is created when signed in (an .ics file is always offered);
    an existing Subscription Finder record can be linked after the user confirms, keeping the contract version and
    notice proof. Nothing is shared by default: the record is a local stand-in and every link needs the user's yes.

Both functions take a Toolkit with Fine Print registered and a session token, and only call the public gateway.
"""
from __future__ import annotations

PAY_NOTE = "Fine Print only compares the wording. Check the new version yourself; paying and signing are your decision."


def case_a_step02(kit, token: str, original: dict | None = None, revised: dict | None = None, handoff_fields: dict | None = None) -> dict:
    """Review the seller's original plan, then compare it with the seller's revised version."""
    original = original or {"sample": "service-plan-v1"}
    revised = revised or {"sample": "service-plan-v2"}
    review = kit.call(token, "POST", "/clauses/review", dict(original), "review_clauses")
    renewal_cards = [c for c in review["data"]["cards"] if c["type"] == "auto_renewal"]
    cmp = kit.call(token, "POST", "/fineprint/compare", {"a": {"document_ref": review["data"]["document_ref"]}, "b": dict(revised)},
                   "compare_versions")
    renewal_rows = [r for r in cmp["data"]["clauses"] if r["type"] == "auto_renewal"]
    removed = bool(renewal_rows) and all(r["change"] == "removed" for r in renewal_rows)
    return {
        "step": "case_a.step_02",
        "handoff_fields": handoff_fields or {},
        "review_result_id": review["result_id"],
        "renewal_found": bool(renewal_cards),
        "renewal_quote": renewal_cards[0]["quote"] if renewal_cards else None,
        "renewal_page": renewal_cards[0]["page"] if renewal_cards else None,
        "compare_result_id": cmp["result_id"],
        "renewal_removed_in_revised": removed,
        "changes": [r["detail"] for r in cmp["data"]["clauses"] if r["change"] != "unchanged"],
        "next_step": PAY_NOTE,
        "review": review,
        "compare": cmp,
    }


def case_b(kit, token: str, anniversary: str | None = None, confirm: bool = False, subscription_record: dict | None = None,
           consent: bool = False, accept_link: bool = False, notice_text: str | None = None, document: dict | None = None) -> dict:
    """Gym contract: locate the written-cancellation rule, add the anniversary, confirm, remind, optionally link."""
    out = {"step": "case_b", "signed_in": kit.session(token)["signed_in"]}
    review = kit.call(token, "POST", "/clauses/review", dict(document or {"sample": "gym"}), "review_clauses")
    out["review"] = review
    card = next((c for c in review["data"]["cards"] if c["type"] == "cancellation"), None)
    out["cancellation_card"] = card
    if card is None:
        out["stopped"] = "no cancellation clause was found"
        return out
    out["asks"] = card["ask_next"]
    current = review
    if anniversary:
        corrected = kit.correct(token, review["result_id"], {f"anchor_dates.{card['card_id']}": anniversary}, "user added the contract anniversary")
        current = corrected["result"]
        out["correction"] = {"replaced": corrected["replaced"], "changes": corrected["changes"],
                             "rules_only_rerun": current["data"]["processing"]["rules_only_rerun"]}
        rem = kit.call(token, "POST", "/fineprint/reminders", {"result_id": current["result_id"], "card_id": card["card_id"],
                                                                "anchor_date": anniversary, "confirm": bool(confirm)}, "set_contract_reminder")
        out["reminder"] = rem
    out["result"] = current
    if subscription_record is not None and out["signed_in"]:
        if not consent:
            out["link"] = {"state": "not_asked", "note": "Nothing is shared by default; the link needs your consent."}
            return out
        imp = kit.call(token, "POST", "/fineprint/subscriptions/import", {"record": subscription_record, "consent": True},
                       "import_subscription_record")
        prop = kit.call(token, "POST", "/fineprint/subscriptions/link", {"result_id": current["result_id"],
                                                                          "subscription_record_id": imp["subscription_record_id"]},
                        "link_subscription")
        dec = kit.call(token, "POST", "/fineprint/subscriptions/confirm", {"handoff_id": prop["handoff_id"], "accept": bool(accept_link),
                                                                            "subscription_record_id": imp["subscription_record_id"]},
                       "confirm_subscription_link")
        out["link"] = {"import": imp, "proposal": prop, "decision": dec}
        if dec.get("link_id") and notice_text:
            out["link"]["notice_proof"] = kit.call(token, "POST", "/fineprint/notice-proof",
                                                   {"link_id": dec["link_id"], "text": notice_text, "method": "letter"}, "add_notice_proof")
    return out
