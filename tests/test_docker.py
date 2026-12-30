"""Checks on the Docker files. They read text, so Docker is not needed."""

import re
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

    def test_times_are_israel_time(self):
        self.assertTrue(any(line.startswith("ENV ") and "TZ=Asia/Jerusalem" in line
                            for line in lines("Dockerfile")))

    def test_settings_and_secrets_come_from_the_environment_only(self):
        secret = re.compile(r"^(WHATSAPP_\w+|ANTHROPIC_API_KEY|CLEAR_OPTICS_REAL_DRAFTS|CLEAR_OPTICS_MODEL|WHISPER_MODEL):")
        passed = [line for line in lines("compose.yaml") if secret.match(line)]
        for line in passed:       # taken from .env or the shell, never written here
            name = line.split(":")[0]
            self.assertEqual(line, f"{name}: ${{{name}:-}}")
        template = lines(".env.example")
        for line in template:
            self.assertTrue(line.endswith("="), line)
        self.assertEqual([line.split(":")[0] for line in passed],
                         [line.rstrip("=") for line in template if line != "VOICE="])


if __name__ == "__main__":
    unittest.main()
