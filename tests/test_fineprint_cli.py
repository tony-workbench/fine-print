"""Fine Print command line, Skill scripts, web page files and content rules."""
from __future__ import annotations

import contextlib
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FILES = [p for d in ("decisionkit/fineprint", "site/fineprint", "skills/fineprint", "eval/fineprint", "docs/fineprint", "evidence/fineprint")
         for p in (ROOT / d).rglob("*") if p.is_file() and p.suffix in (".py", ".md", ".html", ".js", ".json", ".sh", ".txt")
         and "real" not in p.parts and "__pycache__" not in p.parts]


class CliTest(unittest.TestCase):
    def run_cli(self, *argv):
        from decisionkit.fineprint import cli
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            code = cli.main(["--home", tempfile.mkdtemp(prefix="fp-cli-"), *argv])
        return code, buf.getvalue()

    def test_demo_prints_card_without_key(self):
        code, out = self.run_cli("demo")
        self.assertEqual(code, 0)
        self.assertIn('Original: "Cancel in writing at least 30 days before renewal."', out)
        self.assertIn("Card: To cancel, give written notice at least 30 days before renewal.", out)
        self.assertIn("To confirm: Which page has the renewal date?", out)
        self.assertIn("To confirm: Does email count as writing?", out)
        self.assertIn("Pages not read: 6", out)

    def test_help_and_other_commands(self):
        r = subprocess.run([sys.executable, "-m", "decisionkit.fineprint", "--help"], cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0)
        self.assertIn("demo", r.stdout)
        self.assertIn("removed", self.run_cli("compare")[1])
        self.assertIn("# Questions to ask before signing", self.run_cli("export")[1])
        self.assertIn("Reminder: scheduled", self.run_cli("case-b")[1])
        code, out = self.run_cli("--json", "review", "--sample", "gym")
        self.assertEqual(json.loads(out)["product"], "fineprint")


class SkillTest(unittest.TestCase):
    def test_frontmatter(self):
        text = (ROOT / "skills/fineprint/SKILL.md").read_text()
        m = re.match(r"---\nname: ([a-z0-9-]+)\ndescription: (.+?)\n---\n", text, re.S)
        self.assertIsNotNone(m)
        self.assertEqual(m.group(1), "fine-print")

    def test_demo_script_prints_structured_json(self):
        env = dict(os.environ, DK_HOME=tempfile.mkdtemp(prefix="fp-skill-"))
        r = subprocess.run([sys.executable, str(ROOT / "skills/fineprint/scripts/demo.py")], capture_output=True, text=True, env=env)
        self.assertEqual(r.returncode, 0, r.stderr)
        out = json.loads(r.stdout)["skill_output"]
        self.assertEqual(out["demo_card"]["quote"], "Cancel in writing at least 30 days before renewal.")
        self.assertEqual(out["demo_card"]["page"], 4)
        self.assertEqual(len(out["demo_card"]["char_range"]), 2)
        for k in ("result_id", "status", "rule_version", "checked_at", "missing"):
            self.assertIn(k, out["envelope"])

    def test_review_script_input_error_exit_code(self):
        env = dict(os.environ, DK_HOME=tempfile.mkdtemp(prefix="fp-skill-"))
        r = subprocess.run([sys.executable, str(ROOT / "skills/fineprint/scripts/review.py"), "--sample", "long", "--pages", "bad"],
                           capture_output=True, text=True, env=env)
        self.assertEqual(r.returncode, 2)
        self.assertEqual(json.loads(r.stdout)["error"], "input")

    def test_review_script_missing_file_is_json_input_error(self):
        env = dict(os.environ, DK_HOME=tempfile.mkdtemp(prefix="fp-skill-"))
        missing = os.path.join(tempfile.mkdtemp(prefix="fp-skill-"), "no-such-contract.txt")
        for script, flag in (("review.py", "--file"), ("review.py", "--text-file"), ("compare.py", "--a-file")):
            with self.subTest(script=script, flag=flag):
                r = subprocess.run([sys.executable, str(ROOT / "skills/fineprint/scripts" / script), flag, missing],
                                   capture_output=True, text=True, env=env)
                self.assertEqual(r.returncode, 2, r.stderr)
                out = json.loads(r.stdout)
                self.assertEqual(out["error"], "input")
                self.assertIn("not found", out["message"])
                self.assertNotIn("Traceback", r.stderr)


class PageTest(unittest.TestCase):
    def test_page_has_required_parts(self):
        html = (ROOT / "site/fineprint/index.html").read_text()
        js = (ROOT / "site/fineprint/fineprint.js").read_text()
        for needle in ('data-sample="page4-demo"', 'data-sample="gym"', 'id="cmp-sample"', "/assets/app.js", "Fine Print only flags"):
            self.assertIn(needle, html)
        for needle in ("window.confirm", "/fineprint/purge", "/fineprint/questions/export", "/correct", "drafts.bind", "envelopeFooter",
                       "scrollIntoView", "page_register", "dk.handoff"):
            self.assertIn(needle, js)
        self.assertTrue((ROOT / "site/fineprint/samples/page6.png").is_file())

    def test_page_batch_own_documents_saved_result_and_eval_box(self):
        html = (ROOT / "site/fineprint/index.html").read_text()
        js = (ROOT / "site/fineprint/fineprint.js").read_text()
        for needle in ('id="batch-files"', "multiple", 'id="batch-text"', "=== next document ===", 'id="evalbox"'):
            self.assertIn(needle, html)
        for needle in ('"/fineprint/documents"', "document_refs: refs", 'q.get("result")', '"/results/"', 'q.get("from") === "home"',
                       '"/fineprint/evaluation"', "Pending evaluation", "Delete linked records too", "kept_linked_records", "Still in this workspace"):
            self.assertIn(needle, js)


class EvaluationSummaryTest(unittest.TestCase):
    def test_reads_numerators_and_denominators_from_evidence(self):
        from decisionkit.fineprint import service
        s = service.evaluation_summary()
        for name in service.EVAL_BATCHES:
            ev = json.loads((ROOT / "evidence/fineprint" / f"{name}.json").read_text())
            b = s["batches"][name]
            self.assertEqual(b["state"], "measured", name)
            self.assertTrue(all(x["denominator"] > 0 for x in b["lines"]))
            self.assertEqual(b["met"], ev["met"])
        held = s["batches"]["heldout-v1"]["lines"][0]
        ev = json.loads((ROOT / "evidence/fineprint/heldout-v1.json").read_text())
        self.assertEqual((held["numerator"], held["denominator"]), (ev["measured"]["planted_found"], ev["measured"]["planted"]))

    def test_missing_or_empty_evidence_is_pending(self):
        from decisionkit.fineprint import service
        d = tempfile.mkdtemp(prefix="fp-ev-")
        Path(d, "real-v1.json").write_text(json.dumps({"denominator": 0, "measured": {}}))
        s = service.evaluation_summary(d)
        self.assertTrue(all(b["state"] == "Pending evaluation" for b in s["batches"].values()))

    def test_endpoint(self):
        from decisionkit.core.kit import Toolkit
        from decisionkit.fineprint import service
        kit = Toolkit(tempfile.mkdtemp(prefix="fp-ev-"))
        kit.register(service.PRODUCT)
        s = kit.call(kit.anonymous()["token"], "POST", "/fineprint/evaluation", {}, "view_evaluation")
        self.assertIn("real-v1", s["batches"])
        kit.db.close()


class ContentRulesTest(unittest.TestCase):
    def test_english_only_and_no_validity_claims(self):
        cjk = re.compile("[\u3000-\u9fff\uac00-\ud7af\uff00-\uffef]")
        banned = re.compile(r"\b(?:this contract is valid|valid contract|is enforceable|is unenforceable|never recalled)\b", re.I)
        for p in FILES:
            text = p.read_text(encoding="utf-8", errors="replace")
            self.assertIsNone(cjk.search(text), str(p))
            for m in banned.finditer(text):
                window = text[max(0, m.start() - 40):m.end()]
                self.assertRegex(window, r"(?i)not|never|whether|does not|no ", f"{p}: {m.group(0)}")


if __name__ == "__main__":
    unittest.main()
