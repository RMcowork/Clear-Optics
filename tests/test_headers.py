"""What the browser is allowed to do on our pages (R-53)."""

import sys
import tempfile
import unittest
from datetime import date
from importlib.util import find_spec
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

from app import db, importer  # noqa: E402

HAS_WEB = all(find_spec(name) for name in ("fastapi", "jinja2", "multipart"))
TEMPLATES = ROOT / "app" / "web" / "templates"


class Pages(unittest.TestCase):
    def test_no_template_has_a_script_of_its_own_or_from_elsewhere(self):
        for path in TEMPLATES.glob("*.html"):
            html = path.read_text(encoding="utf-8")
            self.assertNotRegex(html, r"\son[a-z]+\s*=", path.name)          # onclick and such
            self.assertNotRegex(html, r"javascript:", path.name)
            for tag in html.split("<script")[1:]:
                opening, _, rest = tag.partition(">")
                self.assertRegex(opening, r'src="/static/[\w.-]+\.js"', path.name)
                self.assertEqual(rest.split("</script>")[0].strip(), "", path.name)


@unittest.skipUnless(HAS_WEB, "web packages are not installed")
class Headers(unittest.TestCase):
    def setUp(self):
        from app import main
        from test_web import Browser

        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        path = Path(folder.name) / "app.db"
        conn = db.connect(path)
        importer.import_data(conn, ROOT / "data", date(2026, 12, 29))
        conn.close()
        self.browser = Browser(main.create_app(path, {"S01": "111111"}, date(2026, 12, 29)))

    def test_only_our_own_script_and_microphone_are_allowed(self):
        self.browser.post("/login", store_id="S01", code="111111")
        for url in ("/login", "/transfers", "/static/style.css", "/nowhere"):
            headers = self.browser.get(url)[1]
            policy = dict(part.strip().split(" ", 1)
                          for part in headers["content-security-policy"].split(";"))
            self.assertEqual(policy, {
                "default-src": "'none'", "script-src": "'self'", "style-src": "'self'",
                "form-action": "'self'", "base-uri": "'none'", "frame-ancestors": "'none'"}, url)
            self.assertEqual(headers["permissions-policy"],
                             "microphone=(self), camera=(), geolocation=()", url)
            self.assertEqual(headers["x-content-type-options"], "nosniff", url)


if __name__ == "__main__":
    unittest.main()
