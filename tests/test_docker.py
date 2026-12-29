"""Checks on the Docker files. They read text, so Docker is not needed."""

import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def lines(name: str) -> list:
    text = (ROOT / name).read_text(encoding="utf-8")
    return [line.strip() for line in text.splitlines()
            if line.strip() and not line.strip().startswith("#")]


class Docker(unittest.TestCase):
    def test_port_is_published_on_this_computer_only(self):
        published = [line for line in lines("compose.yaml") if line.endswith(':8000"')]
        self.assertEqual(published, ['- "127.0.0.1:${PORT:-8000}:8000"'])

    def test_secrets_and_local_databases_stay_out_of_the_image(self):
        ignored = set(lines(".dockerignore"))
        for pattern in [".git", ".claude", "var", "**/.env", "**/.env.*", "**/*.db"]:
            self.assertIn(pattern, ignored)

    def test_app_does_not_run_as_root(self):
        users = [line for line in lines("Dockerfile") if line.startswith("USER ")]
        self.assertEqual(users, ["USER app"])

    def test_container_uses_the_sample_data_date_and_no_real_model(self):
        command = [line for line in lines("Dockerfile") if line.startswith("CMD ")][0]
        self.assertIn('"--as-of", "2026-12-29"', command)
        self.assertNotIn("--real", command)


if __name__ == "__main__":
    unittest.main()
