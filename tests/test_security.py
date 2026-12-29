"""Subtask 6: regressions for the findings in docs/security-check.md."""

import re
import sys
import tempfile
import threading
import time
import unittest
from datetime import date
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "evals"))
sys.path.insert(0, str(ROOT / "tests"))

import run_evals  # noqa: E402
from app import db, drafting, importer, review  # noqa: E402
from test_web import CODES, HAS_WEB, Browser  # noqa: E402

AS_OF = date(2026, 12, 29)


class Checks(unittest.TestCase):
    def test_every_eval_case_outside_the_known_gaps(self):
        result = run_evals.score_checks(run_evals.load_cases())
        self.assertEqual([c["sentence"] for c in result["unsafe"]], [])
        self.assertEqual([c["sentence"] for c in result["false_block"]], [])


class Names(unittest.TestCase):
    """R-32: a name is copied into the message, so it must be only a name."""

    def test_links_digits_and_symbols_are_refused(self):
        for bad in ["לחצו http://bad.example", "דנה 050", "<b>דנה</b>", "דנה\nכהן", "{name}",
                    "א" * 31]:
            with self.assertRaises(importer.Reject, msg=bad):
                importer.person_name({"first_name": bad}, "first_name")

    def test_ordinary_names_are_accepted(self):
        for good in ["דנה", "בן-חיים", "ג'ורג'", "אבו ראס", "מַיָּה", "Dana"]:
            self.assertEqual(importer.person_name({"first_name": good}, "first_name"), good)


class Reason(unittest.TestCase):
    """R-33: a saved row is sent only while its reason still holds."""

    def test_a_lens_message_is_blocked_once_only_the_exam_is_due(self):
        conn = db.connect(":memory:")
        self.addCleanup(conn.close)
        importer.import_data(conn, ROOT / "data", AS_OF)
        review.ensure_list(conn, "S01", AS_OF, drafting.FakeAdapter())
        item = next(i for i in review.view(conn, "S01", AS_OF)["items"] if i.reason == "lenses")
        with conn:
            conn.execute("DELETE FROM purchases WHERE customer_id = ? AND product_type = 'lenses'",
                         (item.customer_id,))
            conn.execute("UPDATE customers SET last_exam_date = '2024-01-01'"
                         " WHERE customer_id = ?", (item.customer_id,))
        with self.assertRaises(review.ActionError):
            review.approve(conn, "manager-S01", "S01", item.item_id, item.token, AS_OF)
        after = next(i for i in review.view(conn, "S01", AS_OF)["items"]
                     if i.item_id == item.item_id)
        self.assertEqual((after.status, after.blocked), ("pending", "reason_changed"))


@unittest.skipUnless(HAS_WEB, "web packages are not installed")
class Login(unittest.TestCase):
    def setUp(self):
        from app import main

        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "web.db"
        conn = db.connect(self.path)
        importer.import_data(conn, ROOT / "data", AS_OF)
        conn.close()
        self.main = main
        self.app = main.create_app(self.path, CODES, AS_OF)

    def test_parallel_guesses_cannot_pass_the_lock(self):
        compare = self.main.hmac.compare_digest

        def slow(a, b):                 # widen the gap between reading and counting
            time.sleep(0.05)
            return compare(a, b)

        statuses = []
        with mock.patch.object(self.main.hmac, "compare_digest", slow):
            threads = [threading.Thread(target=lambda: statuses.append(
                Browser(self.app).post("/login", store_id="S01", code="000000")[0]))
                for _ in range(20)]
            for t in threads:
                t.start()
            for t in threads:
                t.join()
        self.assertEqual((statuses.count(401), statuses.count(429)), (5, 15))

    def test_logins_and_lockouts_are_in_the_audit_log(self):
        Browser(self.app).post("/login", store_id="S01", code=CODES["S01"])
        for _ in range(5):
            Browser(self.app).post("/login", store_id="S02", code="000000")
        conn = db.connect(self.path)
        self.addCleanup(conn.close)
        rows = [tuple(r) for r in conn.execute(
            "SELECT store_id, action, detail FROM audit_log ORDER BY entry_id")]
        self.assertEqual(rows, [("S01", "login", ""), ("S02", "login_locked", "")])


class Documents(unittest.TestCase):
    """Subtask 7: the README and checklist point only at things that exist."""

    def test_links_and_cited_tests_exist(self):
        tests = "".join(p.read_text(encoding="utf-8") for p in (ROOT / "tests").glob("*.py"))
        for name in ["README.md", "docs/checklist.md", "docs/spec.md",
                     "docs/rollout-90.md", "docs/demo-script.md"]:
            path = ROOT / name
            text = path.read_text(encoding="utf-8")
            for link in re.findall(r"\]\(([^)#]+)\)", text):
                if not link.startswith("http"):
                    self.assertTrue((path.parent / link).exists(), f"{name}: {link}")
            for cited in re.findall(r"`(test_\w+)`", text):
                self.assertIn(f"def {cited}(", tests, f"{name}: {cited}")


if __name__ == "__main__":
    unittest.main()
