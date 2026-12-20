import json
import os
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

import database as db
import evaluate
import tools

NOW = "2026-11-20T10:00:00+09:00"


class DataToolsTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        env = patch.dict(os.environ, CAREER_DB=str(self.root / "test.sqlite3"),
                         CAREER_OUTPUT_DIR=str(self.root / "outputs"))
        env.start()
        self.addCleanup(env.stop)
        db.init_db()

    def test_seed_and_contract(self):
        db.init_db()
        with db.connection() as c:
            self.assertEqual(c.execute("SELECT COUNT(*) FROM users").fetchone()[0], 3)
            self.assertEqual(c.execute("SELECT COUNT(*) FROM opportunities").fetchone()[0], 15)
        self.assertEqual(len(tools.TOOLS), 12)
        events = json.loads((db.ROOT / "data/events.json").read_text(encoding="utf-8"))
        cases = json.loads((db.ROOT / "data/expectations.json").read_text(encoding="utf-8"))["cases"]
        self.assertEqual([e["event_id"] for e in events], [c["event_id"] for c in cases])
        self.assertEqual([e["occurred_at"] for e in events], sorted(e["occurred_at"] for e in events))
        for e in events:
            tools.get_opportunity(e["opportunity_id"])
            tools.get_user_profile(e["user_id"])

    def test_same_posting_three_profiles(self):
        self.assertEqual(tools.check_eligibility("U01","O01",NOW)["status"], "eligible")
        self.assertEqual(tools.check_schedule("U01","O01")["status"], "clear")
        self.assertEqual(tools.check_schedule("U02","O01")["status"], "conflict")
        self.assertEqual(tools.check_eligibility("U03","O01",NOW)["status"], "unknown")

    def test_recheck_after_user_edit(self):
        db.update_user_facts("U03", {"year":3})
        db.init_db()
        self.assertEqual(tools.check_eligibility("U03","O01",NOW)["status"], "eligible")
        self.assertIn("PyTorch", tools.analyze_skill_gap("U03","O01")["preferred_missing"])
        db.update_user_facts("U03", {"year":4})
        self.assertEqual(tools.check_eligibility("U03","O01",NOW)["status"], "ineligible")

    def test_certificate_and_eligibility_rule(self):
        self.assertTrue(tools.analyze_skill_gap("U01","O05")["already_certified"])
        self.assertEqual(tools.check_eligibility("U03","O09",NOW)["status"], "ineligible")

    def test_deadline_granularity(self):
        self.assertEqual(tools.check_eligibility("U01","O01","2026-11-28T14:59:30Z")["deadline_status"], "open")
        self.assertEqual(tools.check_eligibility("U01","O01","2026-11-28T15:00:00Z")["deadline_status"], "closed")
        self.assertEqual(tools.check_eligibility("U01","O05","2026-10-02T09:00:00+09:00")["deadline_status"], "unknown")
        self.assertEqual(tools.check_eligibility("U01","O13",NOW)["status"], "ineligible")
        with self.assertRaises(ValueError):
            tools.check_eligibility("U01","O01","2026-11-20")

    def test_refusal_keeps_business_data_intact(self):
        req = db.propose("e","U01","O01","add_application")
        with tools.approved_call(req):
            with self.assertRaises(PermissionError):
                tools.add_application("U01","O01")
            db.review(req,"U01",False)
            with self.assertRaises(PermissionError):
                tools.add_application("U01","O01")
        history = tools.get_application_history("U01","O01")
        self.assertEqual(history["reviews"][0]["state"], "rejected")
        self.assertFalse(history["in_application_list"])
        self.assertFalse((self.root / "outputs").exists())

    def test_approval_binds_content_actor_and_action(self):
        req = db.propose("e","U01","O01","save_application_draft","초안")
        with self.assertRaises(KeyError):
            db.review(req,"U02",True)
        db.review(req,"U01",True)
        with tools.approved_call(req):
            for fn,args in [(tools.save_application_draft,("U01","O01","바뀐 초안")),
                            (tools.save_application_draft,("U02","O01","초안")),
                            (tools.save_application_draft,("U01","O02","초안")),
                            (tools.create_application_plan,("U01","O01","초안"))]:
                with self.assertRaises(PermissionError):
                    fn(*args)
            for _ in range(2):
                path = Path(tools.save_application_draft("U01","O01","초안")["file"])
                self.assertEqual(path.read_text(encoding="utf-8"), "초안")
            self.assertEqual(len(list(path.parent.iterdir())), 1)

    def test_application_retries_concurrently(self):
        req = db.propose("e","U01","O01","add_application")
        db.review(req,"U01",True)
        def resume(_):
            with tools.approved_call(req):
                return tools.add_application("U01","O01")["request_id"]
        with ThreadPoolExecutor(max_workers=4) as pool:
            self.assertEqual(set(pool.map(resume, range(8))), {req})
        with db.connection() as c:
            self.assertEqual(c.execute("SELECT COUNT(*) FROM applications").fetchone()[0], 1)

    def test_plan_and_checklist(self):
        for event,tool,content in [("a","create_application_plan","성적표 준비"),
                                   ("b","update_career_plan","PyTorch 연습")]:
            req = db.propose(event,"U01","O01",tool,content)
            db.review(req,"U01",True)
            with tools.approved_call(req):
                result = getattr(tools,tool)("U01","O01",content)
                if "file" in result:
                    self.assertEqual(Path(result["file"]).read_text(encoding="utf-8"), content)
        self.assertEqual(tools.get_user_profile("U01")["career_plan"], "PyTorch 연습")

    def test_duplicate_and_decline_are_scoped(self):
        for _ in range(2):
            db.record_outcome("e","U01","O01","declined")
        rows = tools.get_application_history("U01","O01")["decisions"]
        self.assertEqual(rows, [{"event":"e","decision":"declined"}])
        self.assertEqual(tools.get_application_history("U02","O01")["decisions"], [])

    def test_evaluator_missing_logs_and_notification(self):
        spec = json.loads((db.ROOT / "data/expectations.json").read_text(encoding="utf-8"))
        result = evaluate.score([],spec)
        self.assertIsNone(result["unnecessary_notification_rate"]["rate"])
        self.assertEqual(len(result["failures"]), len(spec["cases"]))
        case = spec["cases"][0]
        obs = dict(event_id=case["event_id"],user_id=case["user_id"],opportunity_id=case["opportunity_id"],
                   decision="silent",notified=True,tool_calls=case["required_tools"],outputs=[],
                   approval="none",unapproved_change=False,reason="이미 자격증 보유")
        result = evaluate.score([obs],spec)
        self.assertEqual(result["unnecessary_notification_rate"]["rate"], 1)
        self.assertIn(case["event_id"],result["failures"])
        with self.assertRaises(ValueError):
            evaluate.score([obs,obs],spec)


if __name__ == "__main__":
    unittest.main()
