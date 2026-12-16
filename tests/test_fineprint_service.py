"""Fine Print through the toolkit gateway: envelope, page register, corrections, reminders, export, purge, cases."""
from __future__ import annotations

import base64
import json
import shutil
import tempfile
import unittest

from decisionkit.core import simocr
from decisionkit.core.envelope import Evidence, check_envelope, verify_quote
from decisionkit.core.kit import InputError, NeedsSignIn, Toolkit
from decisionkit.core.simmodel import SimModel
from decisionkit.fineprint import cases, samples, service, store


class Base(unittest.TestCase):
    model = None

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="fp-test-")
        self.kit = Toolkit(self.tmp, model=self.model)
        self.kit.register(service.PRODUCT)
        self.tok = self.kit.anonymous()["token"]

    def tearDown(self):
        self.kit.db.close()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def review(self, payload, tok=None):
        return self.kit.call(tok or self.tok, "POST", "/clauses/review", payload, "review_clauses")

    def doc_text(self, ref, version=None):
        ws = self.kit.session(self.tok)["workspace_id"]

        class Ctx:
            pass
        ctx = Ctx()
        ctx.db, ctx.workspace_id, ctx.blobs, ctx.product = self.kit.db, ws, self.kit.blobs, service.PRODUCT
        return store.load_doc(ctx, ref, version)[2].text

    def sign_in(self):
        self.tok = self.kit.sign_in(self.tok, "fp-tester")["token"]


class ReviewTest(Base):
    def test_demo_envelope_and_exact_quotes(self):
        r = self.review({"sample": "page4-demo"})
        self.assertEqual(check_envelope(r), [])
        self.assertEqual(r["product"], "fineprint")
        self.assertEqual(r["status"], "partial")
        self.assertEqual(r["data"]["unread_pages"], [6])
        card = next(c for c in r["data"]["cards"] if c["type"] == "cancellation")
        self.assertEqual(card["quote"], "Cancel in writing at least 30 days before renewal.")
        self.assertEqual(card["summary"], "To cancel, give written notice at least 30 days before renewal.")
        self.assertEqual(card["ask_next"][:2], ["Which page has the renewal date?", "Does email count as writing?"])
        self.assertEqual(card["status"], "to_confirm")
        text = self.doc_text(r["data"]["document_ref"])
        for e in r["evidence"]:
            if e["kind"] == "document":
                self.assertTrue(verify_quote(Evidence.from_dict(e), text))
                self.assertIn("page", e["locator"])
        self.assertIn("page_6", [m["field"] for m in r["missing"]])
        self.assertIn("Exhibit B", [m["field"] for m in r["missing"]])
        self.assertIn("does not judge", r["data"]["disclaimer"])
        self.assertTrue(r["data"]["simulated"]["model"])

    def test_scanned_page_is_labeled_simulated(self):
        r = self.review({"sample": "page4-demo"})
        p5 = next(p for p in r["data"]["page_register"] if p["page"] == 5)
        self.assertEqual(p5["kind"], "scan")
        self.assertTrue(p5["simulated"])
        arb = next(c for c in r["data"]["cards"] if c["type"] == "arbitration_waiver")
        self.assertIn("simulated recognition", r["evidence"][arb["evidence"][0]]["note"])

    def test_upload_missing_page_and_run_again_reuses_pages(self):
        r = self.review({"sample": "page4-demo"})
        ref = r["data"]["document_ref"]
        reg = self.kit.call(self.tok, "POST", "/fineprint/documents", {"document_ref": ref, **samples.build("page4-demo-page6")}, "register_document")
        self.assertEqual(reg["unread_pages"], [])
        self.assertEqual(reg["version"], 2)
        r2 = self.review({"document_ref": ref})
        self.assertEqual(r2["data"]["unread_pages"], [])
        self.assertEqual(r2["data"]["processing"]["pages_sent_to_model"], [6])
        self.assertEqual(r2["data"]["processing"]["pages_reused_from_cache"], [1, 2, 3, 4, 5])
        card = next(c for c in r2["data"]["cards"] if c["type"] == "cancellation")
        self.assertTrue(card["ask_next"][0].startswith("Page 6 sets the date"))

    def test_page_range(self):
        r = self.review({"sample": "long", "page_range": "10-14"})
        self.assertEqual(r["data"]["pages_reviewed"], [10, 11, 12, 13, 14])
        self.assertTrue(all(10 <= c["page"] <= 14 for c in r["data"]["cards"]))
        with self.assertRaises(InputError):
            self.review({"sample": "long", "page_range": "x-y"})

    def test_text_and_file_uploads(self):
        r = self.review({"text": "1. Renewal\nThis plan renews automatically every month.\f2. Fees\nAn early termination fee of $40 applies.", "title": "pasted"})
        self.assertEqual(r["data"]["page_register"][1]["page"], 2)
        self.assertEqual(sorted(c["type"] for c in r["data"]["cards"]), ["auto_renewal", "early_termination_fee"])
        png = base64.b64encode(simocr.make_png("1. Disputes\nAll disputes go to binding arbitration.")).decode()
        r2 = self.review({"file_base64": png, "filename": "scan.png"})
        self.assertEqual(r2["data"]["cards"][0]["type"], "arbitration_waiver")
        with self.assertRaises(InputError):
            self.review({})

    def test_long_document_end_to_end(self):
        r = self.review({"sample": "long"})
        d = r["data"]
        self.assertEqual(len(d["page_register"]), 48)
        self.assertEqual(d["unread_pages"], [31])
        self.assertEqual(d["billing"]["units"], 1)
        self.assertEqual(d["billing"]["pages"], 48)
        self.assertTrue(d["conflicts"])
        self.assertEqual([m["label"] for m in d["missing_attachments"]], ["Exhibit C"])
        costs = self.kit.db.query("SELECT kind, SUM(units) u FROM costs WHERE product='fineprint' GROUP BY kind")
        kinds = {row["kind"]: row["u"] for row in costs}
        self.assertEqual(kinds.get("model"), 47)   # one model call per read page: 48 pages, page 31 missing
        self.assertEqual(kinds.get("recognition"), 1)

    def test_model_failure_falls_back_with_retry_cost(self):
        kit = Toolkit(tempfile.mkdtemp(prefix="fp-to-"), model=SimModel(mode="timeout"))
        kit.register(service.PRODUCT)
        tok = kit.anonymous()["token"]
        r = kit.call(tok, "POST", "/clauses/review", {"sample": "gym"}, "review_clauses")
        self.assertEqual(r["data"]["processing"]["retries"], 2)
        self.assertIn("rule scan only", r["data"]["processing"]["model_note"])
        self.assertTrue(r["data"]["cards"])
        self.assertEqual(kit.db.one("SELECT SUM(units) u FROM costs WHERE kind='retry'")["u"], 2)

    def test_batch(self):
        r = self.kit.call(self.tok, "POST", "/fineprint/batch", {"samples": ["page4-demo", "gym"]}, "batch_review")
        self.assertEqual(check_envelope(r), [])
        self.assertEqual(len(r["data"]["documents"]), 2)
        self.assertEqual(r["status"], "partial")


class CorrectionTest(Base):
    def test_correction_marks_old_stale_and_reruns_only_rules(self):
        r = self.review({"sample": "page4-demo"})
        before = self.kit.db.one("SELECT SUM(units) u FROM costs WHERE kind='model'")["u"]
        c = self.kit.correct(self.tok, r["result_id"], {"renewal_date": "2027-03-01"})
        self.assertEqual(c["replaced"], r["result_id"])
        self.assertTrue(self.kit.result(self.tok, r["result_id"])["stale"])
        new = c["result"]
        self.assertTrue(new["data"]["processing"]["rules_only_rerun"])
        self.assertEqual(new["data"]["processing"]["model_calls"], 0)
        after = self.kit.db.one("SELECT SUM(units) u FROM costs WHERE kind='model'")["u"]
        self.assertEqual(before, after)
        card = next(x for x in new["data"]["cards"] if x["type"] == "cancellation")
        self.assertEqual(card["reminder_plan"]["status"], "ready_to_confirm")
        self.assertNotIn("Which page has the renewal date?", card["ask_next"])
        self.assertTrue(any(ch["field"].endswith("ask_next") for ch in c["changes"]))
        self.assertTrue(any(e["kind"] == "user_input" for e in new["evidence"]))

    def test_page_text_correction(self):
        r = self.review({"sample": "page4-demo"})
        fixed = "8. Disputes\nAny dispute about this Agreement goes to a court near you."
        c = self.kit.correct(self.tok, r["result_id"], {"page_text_corrections.5": fixed})
        types = [x["type"] for x in c["result"]["data"]["cards"]]
        self.assertNotIn("arbitration_waiver", types)
        self.assertEqual(c["result"]["data"]["processing"]["pages_sent_to_model"], [5])


class ReminderExportTest(Base):
    def test_no_firm_reminder_without_date_and_sign_in(self):
        r = self.review({"sample": "page4-demo"})
        card = next(c for c in r["data"]["cards"] if c["type"] == "cancellation")
        a = self.kit.call(self.tok, "POST", "/fineprint/reminders", {"result_id": r["result_id"], "card_id": card["card_id"]}, "set_contract_reminder")
        self.assertEqual(a["data"]["reminder"]["status"], "needs_date")
        b = self.kit.call(self.tok, "POST", "/fineprint/reminders", {"result_id": r["result_id"], "card_id": card["card_id"], "anchor_date": "2027-03-01"},
                          "set_contract_reminder")
        self.assertEqual(b["data"]["reminder"]["status"], "awaiting_confirmation")
        self.assertIn("BEGIN:VCALENDAR", b["data"]["ics"])
        c = self.kit.call(self.tok, "POST", "/fineprint/reminders", {"result_id": r["result_id"], "card_id": card["card_id"], "anchor_date": "2027-03-01",
                                                                      "confirm": True}, "set_contract_reminder")
        self.assertEqual(c["data"]["reminder"]["status"], "not_saved")
        self.assertEqual(self.kit.db.one("SELECT COUNT(*) n FROM reminders")["n"], 0)
        self.sign_in()
        d = self.kit.call(self.tok, "POST", "/fineprint/reminders", {"result_id": r["result_id"], "card_id": card["card_id"], "anchor_date": "2027-03-01",
                                                                      "confirm": True}, "set_contract_reminder")
        self.assertEqual(d["data"]["reminder"]["status"], "scheduled")
        row = self.kit.db.one("SELECT * FROM reminders")
        self.assertEqual((row["due_date"], row["remind_on"]), ("2027-01-30", "2027-01-23"))

    def test_todo_for_missing_exhibit_when_signed_in(self):
        self.sign_in()
        self.review({"sample": "page4-demo"})
        todos = self.kit.todos(self.tok)
        titles = [t["title"] for t in todos["today"]]
        self.assertIn("Service contract · missing Exhibit B", titles)
        t = next(t for t in todos["today"] if t["title"] == "Service contract · missing Exhibit B")
        self.assertEqual(t["action_label"], "Add file")

    def test_export_markdown_and_json(self):
        r = self.review({"sample": "page4-demo"})
        e = self.kit.call(self.tok, "POST", "/fineprint/questions/export", {"result_id": r["result_id"]}, "export_questions")
        self.assertIn("# Questions to ask before signing", e["markdown"])
        self.assertIn("Does email count as writing?", e["markdown"])
        qs = e["json"]["questions"]
        self.assertTrue(any(q["question"] == "Which page has the renewal date?" and q["quote"] for q in qs))
        json.dumps(e["json"])


class PurgeTest(Base):
    def test_purge_leaves_nothing(self):
        self.sign_in()
        r = self.review({"sample": "page4-demo"})
        ref = r["data"]["document_ref"]
        self.kit.call(self.tok, "POST", "/fineprint/documents", {"document_ref": ref, **samples.build("page4-demo-page6")}, "register_document")
        r2 = self.review({"document_ref": ref})
        self.kit.correct(self.tok, r2["result_id"], {"renewal_date": "2027-03-01"})
        self.kit.call(self.tok, "POST", "/fineprint/questions/export", {"result_id": r2["result_id"]}, "export_questions")
        ws = self.kit.session(self.tok)["workspace_id"]
        self.assertGreater(self.kit.db.one("SELECT COUNT(*) n FROM blobs WHERE workspace_id=?", (ws,))["n"], 0)
        with self.assertRaises(InputError):
            self.kit.call(self.tok, "POST", "/fineprint/purge", {"document_ref": ref}, "purge_document")
        p = self.kit.call(self.tok, "POST", "/fineprint/purge", {"document_ref": ref, "confirm": "purge"}, "purge_document")
        self.assertTrue(p["complete"])
        self.assertTrue(all(v == 0 for v in p["remaining_traces"].values()))
        for table in ("blobs", "results", "evidence", "search_index", "result_sources", "todos"):
            self.assertEqual(self.kit.db.one(f"SELECT COUNT(*) n FROM {table} WHERE workspace_id=?", (ws,))["n"], 0, table)
        self.assertEqual(self.kit.db.one("SELECT COUNT(*) n FROM records WHERE workspace_id=? AND product='fineprint'", (ws,))["n"], 0)
        for table, col in (("results", "body_json"), ("evidence", "body_json"), ("search_index", "text"), ("idempotency", "response_json")):
            self.assertEqual(self.kit.db.one(f"SELECT COUNT(*) n FROM {table} WHERE {col} LIKE ?", ("%Cancel in writing%",))["n"], 0, table)
        blob_dir = self.kit.blobs._dir(ws)
        self.assertEqual([x for x in blob_dir.iterdir()] if blob_dir.exists() else [], [])
        with self.assertRaises(PermissionError):
            self.review({"document_ref": ref})


class PurgeLinkedTest(Base):
    """P4.12: purge after the full case B flow (review, correction, reminder, subscription link, notice proof)."""

    def run_case_b(self):
        self.sign_in()
        out = cases.case_b(self.kit, self.tok, anniversary="2027-06-15", confirm=True,
                           subscription_record={"service_name": "Northfield Fitness membership", "billing_cycle": "monthly"},
                           consent=True, accept_link=True, notice_text="Notice letter sent on 2027-05-01.")
        self.ws = self.kit.session(self.tok)["workspace_id"]
        self.ref = out["review"]["data"]["document_ref"]
        self.link_id = out["link"]["decision"]["link_id"]
        self.proof_blob = out["link"]["notice_proof"]["notice_proof"]["blob_id"]
        self.sub_id = out["link"]["import"]["subscription_record_id"]
        self.title = out["review"]["data"]["document_title"]
        return out

    def purge(self, **extra):
        return self.kit.call(self.tok, "POST", "/fineprint/purge", {"document_ref": self.ref, "confirm": "purge", **extra}, "purge_document")

    def traces(self):
        """Every row in every table that still mentions the contract, its link, its notice proof or its title."""
        found = []
        for t in [r["name"] for r in self.kit.db.query("SELECT name FROM sqlite_master WHERE type='table'")]:
            for col in [c["name"] for c in self.kit.db.query(f"PRAGMA table_info({t})")]:
                for needle in (self.ref, self.link_id, self.proof_blob, self.title, "Notice letter sent"):
                    n = self.kit.db.one(f"SELECT COUNT(*) n FROM {t} WHERE CAST({col} AS TEXT) LIKE ?", (f"%{needle}%",))["n"]
                    if n:
                        found.append((t, col, needle))
        return found

    def test_default_purge_removes_links_and_notice_proof(self):
        self.run_case_b()
        p = self.purge()
        self.assertTrue(p["complete"], p)
        self.assertEqual(p["deleted"]["linked_records"], 1)
        self.assertEqual(p["deleted"]["notice_proof_files"], 1)
        self.assertEqual(p["deleted"]["dossiers"], 1)
        self.assertEqual(p["kept_linked_records"], [])
        self.assertTrue(all(v == 0 for v in p["remaining_traces"].values()), p["remaining_traces"])
        self.assertEqual(self.traces(), [])
        self.assertFalse((self.kit.blobs._dir(self.ws) / self.proof_blob).exists())
        # the imported subscription record was not taken from the contract: kept, and said so
        self.assertEqual([k["record_id"] for k in p["kept_not_from_contract"]], [self.sub_id])
        self.assertIn("Deleted everything", p["summary"])
        with self.assertRaises(PermissionError):
            self.purge()

    def test_restored_backup_does_not_bring_back_the_purchase_folder(self):
        import tempfile
        self.run_case_b()
        ws = self.ws
        before = self.kit.db.query("SELECT dossier_id FROM dossiers WHERE workspace_id=?", (ws,))
        self.assertTrue(before)
        bk = tempfile.mkdtemp()
        self.kit.lifecycle.backup(bk)
        p = self.purge()
        self.assertEqual(p["deleted"]["dossiers"], 1)
        self.kit.lifecycle.restore(bk)
        left = {r["dossier_id"] for r in self.kit.db.query("SELECT dossier_id FROM dossiers WHERE workspace_id=?", (ws,))}
        purged = {r["dossier_id"] for r in before} - left
        self.assertTrue(purged, "the deleted purchase folder came back from the backup")
        self.assertEqual(self.traces(), [])

    def test_keep_linked_lists_what_remains_until_removed(self):
        self.run_case_b()
        p = self.purge(keep_linked=True)
        self.assertFalse(p["complete"])
        self.assertEqual(p["remaining_traces"]["linked_records"], 1)
        self.assertEqual(p["remaining_traces"]["notice_proof_files"], 1)
        self.assertEqual(p["remaining_traces"]["dossiers"], 1)
        kept = p["kept_linked_records"]
        self.assertEqual([k["record_id"] for k in kept], [self.link_id])
        self.assertEqual(kept[0]["notice_proof_files"], [self.proof_blob])
        self.assertIn("document_ref", kept[0]["contract_fields"])
        self.assertIn("Purge this document again", kept[0]["why"])
        self.assertIn(self.link_id, p["summary"])
        self.assertTrue(self.kit.blobs._dir(self.ws).joinpath(self.proof_blob).exists())
        # the document itself is gone; a second purge of the same reference removes what was kept
        p2 = self.purge()
        self.assertTrue(p2["complete"], p2)
        self.assertEqual(p2["deleted"]["linked_records"], 1)
        self.assertEqual(p2["deleted"]["notice_proof_files"], 1)
        self.assertEqual(p2["deleted"]["dossiers"], 1)
        self.assertEqual(self.traces(), [])
        self.assertFalse((self.kit.blobs._dir(self.ws) / self.proof_blob).exists())


class MetricsTest(Base):
    """P11.4: completion, next use and a simulated payment are recorded with the ledger's standard kinds."""

    def metrics(self):
        ws = self.kit.session(self.tok)["workspace_id"]
        return [(r["name"], json.loads(r["value_json"])) for r in
                self.kit.db.query("SELECT name, value_json FROM metrics WHERE workspace_id=? AND product='fineprint' ORDER BY rowid", (ws,))]

    def test_review_records_completion_next_use_and_simulated_payment(self):
        r = self.review({"sample": "gym"})
        names = [n for n, _ in self.metrics()]
        self.assertEqual(names, ["task_completed", "payment"])
        pay = self.metrics()[1][1]
        self.assertTrue(pay["simulated"])
        self.assertEqual((pay["amount_minor"], pay["currency"], pay["units"]), (399, "USD", 1))
        self.kit.correct(self.tok, r["result_id"], {"renewal_date": "2027-03-01"})
        self.assertEqual([n for n, _ in self.metrics()][2:], ["task_completed"])   # a correction is not a new use or document
        self.review({"document_ref": r["data"]["document_ref"]})
        self.assertEqual([n for n, _ in self.metrics()][3:], ["task_completed", "next_use"])   # same document again: no payment
        self.review({"sample": "page4-demo"})
        self.assertEqual([n for n, _ in self.metrics()][5:], ["task_completed", "next_use", "payment"])
        ref = r["data"]["document_ref"]
        for _, v in self.metrics():
            self.assertNotIn(ref, json.dumps(v))
        from decisionkit.core import ledger
        rep = ledger.metrics_report(self.kit.db, "fineprint")
        self.assertIn("fineprint", rep)

    def test_batch_records_metrics(self):
        self.kit.call(self.tok, "POST", "/fineprint/batch", {"samples": ["gym", "page4-demo"]}, "batch_review")
        m = self.metrics()
        self.assertEqual([n for n, _ in m], ["task_completed", "payment"])
        self.assertEqual(m[1][1]["amount_minor"], 798)


class CasesTest(Base):
    def test_case_a_step02(self):
        out = cases.case_a_step02(self.kit, self.tok, handoff_fields={"seller_id": "seller-brightwater", "item_title": "Brewlane CM-4410 coffee machine"})
        self.assertTrue(out["renewal_found"])
        self.assertTrue(out["renewal_removed_in_revised"])
        self.assertEqual(out["renewal_page"], 1)
        self.assertIn("paying", out["next_step"])

    def test_case_b_signed_in_with_link(self):
        self.sign_in()
        out = cases.case_b(self.kit, self.tok, anniversary="2027-06-15", confirm=True,
                           subscription_record={"service_name": "Northfield Fitness membership", "billing_cycle": "monthly"},
                           consent=True, accept_link=True, notice_text="Notice letter sent.")
        c = out["cancellation_card"]
        self.assertIn("written notice", c["quote"])
        self.assertEqual(c["page"], 2)
        self.assertIn("What is the date of the contract anniversary?", out["asks"])
        self.assertTrue(out["correction"]["rules_only_rerun"])
        self.assertEqual(out["reminder"]["data"]["reminder"]["status"], "scheduled")
        self.assertIn("BEGIN:VEVENT", out["reminder"]["data"]["ics"])
        link = out["link"]["decision"]["link"]
        self.assertTrue(link["contract_version_kept"].endswith("@v1"))
        self.assertEqual(link["cancel_notice_days"], 30)
        self.assertEqual(len(out["link"]["notice_proof"]["link"]["notice_proofs"]), 1)
        self.assertNotIn("quote", out["link"]["proposal"]["fields"])

    def test_case_b_needs_consent_and_account(self):
        with self.assertRaises(NeedsSignIn):
            self.kit.call(self.tok, "POST", "/fineprint/subscriptions/import", {"record": {"service_name": "x", "billing_cycle": "monthly"}, "consent": True},
                          "import_subscription_record")
        self.sign_in()
        with self.assertRaises(InputError):
            self.kit.call(self.tok, "POST", "/fineprint/subscriptions/import", {"record": {"service_name": "x", "billing_cycle": "monthly"}},
                          "import_subscription_record")
        out = cases.case_b(self.kit, self.tok, subscription_record={"service_name": "x", "billing_cycle": "monthly"}, consent=False)
        self.assertEqual(out["link"]["state"], "not_asked")
        self.assertEqual(self.kit.db.one("SELECT COUNT(*) n FROM handoffs")["n"], 0)

    def test_decline_link_creates_nothing(self):
        self.sign_in()
        out = cases.case_b(self.kit, self.tok, subscription_record={"service_name": "x", "billing_cycle": "monthly"}, consent=True, accept_link=False)
        self.assertEqual(out["link"]["decision"]["state"], "declined")
        self.assertEqual(self.kit.db.one("SELECT COUNT(*) n FROM records WHERE kind='subscription_link'")["n"], 0)


class IsolationTest(Base):
    def test_other_workspace_cannot_read_document(self):
        r = self.review({"sample": "gym"})
        other = self.kit.anonymous()["token"]
        with self.assertRaises(PermissionError):
            self.review({"document_ref": r["data"]["document_ref"]}, tok=other)
        with self.assertRaises(PermissionError):
            self.kit.call(other, "POST", "/fineprint/questions/export", {"result_id": r["result_id"]}, "export_questions")


if __name__ == "__main__":
    unittest.main()


class ControlsTest(Base):
    """Kill switch, per-rule switches, model switch and the forged-quote stop condition (plan p.12)."""

    def test_capability_kill_switch_and_resume(self):
        from decisionkit.core import controls
        controls.stop(self.kit.db, "fineprint", "forged_quote", {"drill": True})
        with self.assertRaises(controls.Paused):
            self.review({"sample": "page4-demo"})
        with self.assertRaises(ValueError):
            controls.resume(self.kit.db, "capability:fineprint", {"impact_review": "r1"})
        controls.resume(self.kit.db, "capability:fineprint", {"impact_review": "r1", "fix": "f1", "independent_retest": "t1",
                                                              "user_correction": "not_needed: drill"})
        self.assertEqual(self.review({"sample": "page4-demo"})["product"], "fineprint")

    def test_rule_switch_removes_one_clause_type(self):
        from decisionkit.core import controls
        controls.switch_off(self.kit.db, service.rule_switch("cancellation"), "drill")
        r = self.review({"sample": "page4-demo"})
        self.assertFalse([c for c in r["data"]["cards"] if c["type"] == "cancellation"])
        self.assertIn("rule.cancellation", [m["field"] for m in r["missing"]])
        self.assertEqual(r["data"]["counts_by_type"]["cancellation"], 0)
        controls.switch_on(self.kit.db, service.rule_switch("cancellation"))
        r2 = self.review({"sample": "page4-demo"})
        self.assertTrue([c for c in r2["data"]["cards"] if c["type"] == "cancellation"])

    def test_model_switch_falls_back_to_rule_scan(self):
        from decisionkit.core import controls
        controls.switch_off(self.kit.db, service.MODEL_SWITCH, "drill")
        r = self.review({"sample": "page4-demo"})
        self.assertEqual(r["data"]["processing"]["model_calls"], 0)
        self.assertIn("switched off", r["data"]["processing"]["model_note"])
        card = next(c for c in r["data"]["cards"] if c["type"] == "cancellation")
        self.assertEqual(card["quote"], "Cancel in writing at least 30 days before renewal.")

    def test_forged_quote_pauses_capability(self):
        from decisionkit.core import controls
        from decisionkit.fineprint import engine
        real = engine.review

        def forged(*a, **k):
            out = real(*a, **k)
            if out["cards"]:
                out["cards"][0]["quote"] = "A sentence that is not in the contract."
            return out
        engine.review = forged
        try:
            with self.assertRaises(InputError):
                self.review({"sample": "page4-demo"})
        finally:
            engine.review = real
        self.assertEqual(controls.state(self.kit.db, "capability:fineprint")["state"], "paused")
        with self.assertRaises(controls.Paused):
            self.review({"sample": "page4-demo"})
