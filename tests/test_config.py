"""Configuration layering: defaults, then config.toml, then the environment."""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path

from phantom import config


class EnvOverrideTests(unittest.TestCase):
    def _cfg(self) -> dict:
        return {section: dict(values) for section, values in config.DEFAULTS.items()}

    def test_environment_beats_the_defaults(self):
        cfg = config.apply_env(self._cfg(), {"PHANTOM_PORT": "8080"})

        self.assertEqual(cfg["server"]["port"], 8080)

    def test_blank_and_absent_variables_are_ignored(self):
        cfg = config.apply_env(self._cfg(), {"PHANTOM_NTFY_TOPIC": "   "})

        self.assertEqual(cfg["notify"]["ntfy_topic"], "")

    def test_booleans_read_the_way_a_shell_writes_them(self):
        for raw, expected in [("false", False), ("0", False), ("true", True), ("on", True)]:
            with self.subTest(raw=raw):
                cfg = config.apply_env(self._cfg(), {"PHANTOM_SPEAK": raw})
                self.assertIs(cfg["notify"]["speak_on_host"], expected)

    def test_the_hosted_deployment_can_be_configured_entirely_by_env(self):
        cfg = config.apply_env(
            self._cfg(),
            {
                "PHANTOM_PORT": "8080",
                "PHANTOM_SPEAK": "false",
                "PHANTOM_STT": "phone",
                "PHANTOM_NTFY_TOPIC": "phantom-abc123",
            },
        )

        self.assertEqual(cfg["server"]["port"], 8080)
        self.assertFalse(cfg["notify"]["speak_on_host"])
        self.assertEqual(cfg["stt"]["where"], "phone")
        self.assertEqual(cfg["notify"]["ntfy_topic"], "phantom-abc123")


class TokenTests(unittest.TestCase):
    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        self._old = {k: os.environ.get(k) for k in ("PHANTOM_HOME", "PHANTOM_TOKEN")}
        os.environ["PHANTOM_HOME"] = self._dir.name
        os.environ.pop("PHANTOM_TOKEN", None)

    def tearDown(self):
        for key, value in self._old.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        self._dir.cleanup()

    def test_a_token_is_generated_once_and_then_reused(self):
        first = config.token()

        self.assertTrue(first)
        self.assertEqual(config.token(), first)
        self.assertEqual((Path(self._dir.name) / "token.txt").read_text().strip(), first)

    def test_the_environment_wins_so_a_hosted_app_needs_no_disk(self):
        os.environ["PHANTOM_TOKEN"] = "set-by-fly-secrets"

        self.assertEqual(config.token(), "set-by-fly-secrets")
        self.assertFalse((Path(self._dir.name) / "token.txt").exists())


if __name__ == "__main__":
    unittest.main()
