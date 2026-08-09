"""Provider selection, model defaults, and credential errors — no network."""

from __future__ import annotations

import json
import os
import unittest
from datetime import datetime
from unittest.mock import MagicMock, patch

from phantom import config, extract


def cfg(**model) -> dict:
    base = {section: dict(values) for section, values in config.DEFAULTS.items()}
    base["model"].update(model)
    return base


class ProviderChoiceTests(unittest.TestCase):
    def test_defaults_to_anthropic(self):
        self.assertEqual(extract.provider_of(cfg()), "anthropic")

    def test_groq_is_accepted_in_any_case(self):
        self.assertEqual(extract.provider_of(cfg(provider="GROQ")), "groq")

    def test_an_unknown_provider_says_what_is_valid(self):
        with self.assertRaises(ValueError) as caught:
            extract.provider_of(cfg(provider="ollama"))

        self.assertIn("groq", str(caught.exception))

    def test_each_provider_has_its_own_default_model(self):
        self.assertEqual(extract.model_for(cfg(provider="groq")), "llama-3.3-70b-versatile")
        self.assertEqual(extract.model_for(cfg(provider="anthropic")), "claude-opus-5")

    def test_an_explicit_model_beats_the_default(self):
        chosen = extract.model_for(cfg(provider="groq", name="openai/gpt-oss-120b"))

        self.assertEqual(chosen, "openai/gpt-oss-120b")


class CredentialTests(unittest.TestCase):
    def setUp(self):
        self._old = {k: os.environ.get(k) for k in ("GROQ_API_KEY", "ANTHROPIC_API_KEY")}
        for key in self._old:
            os.environ.pop(key, None)

    def tearDown(self):
        for key, value in self._old.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value

    def test_a_missing_groq_key_names_the_right_variable(self):
        with self.assertRaises(extract.MissingCredentials) as caught:
            extract.extract("call Arun", cfg(provider="groq"))

        self.assertEqual(caught.exception.key_env, "GROQ_API_KEY")
        self.assertIn("console.groq.com", str(caught.exception))

    def test_a_missing_anthropic_key_names_the_right_variable(self):
        with self.assertRaises(extract.MissingCredentials) as caught:
            extract.extract("call Arun", cfg(provider="anthropic"))

        self.assertEqual(caught.exception.key_env, "ANTHROPIC_API_KEY")


class GroqCallTests(unittest.TestCase):
    def setUp(self):
        os.environ["GROQ_API_KEY"] = "gsk-test"

    def tearDown(self):
        os.environ.pop("GROQ_API_KEY", None)

    def _reply(self, content: str) -> MagicMock:
        client = MagicMock()
        client.chat.completions.create.return_value = MagicMock(
            choices=[MagicMock(message=MagicMock(content=content))]
        )
        return client

    def test_a_groq_answer_becomes_items(self):
        payload = json.dumps({
            "items": [{
                "kind": "call", "subject": "call Arun", "person": "Arun",
                "due_at": "", "remind_at": "2026-08-10 18:00", "confidence": 0.9,
            }],
            "reply": "Noted.",
        })
        client = self._reply(payload)

        with patch("openai.OpenAI", return_value=client):
            result = extract.extract("I should call Arun", cfg(provider="groq"),
                                     now=datetime(2026, 8, 9, 12, 0))

        self.assertEqual(result.items[0].subject, "call Arun")
        self.assertEqual(result.reply, "Noted.")

    def test_it_asks_groq_for_json_and_the_right_model(self):
        client = self._reply('{"items": [], "reply": "Nothing to store."}')

        with patch("openai.OpenAI", return_value=client):
            extract.extract("hmm", cfg(provider="groq"))

        sent = client.chat.completions.create.call_args.kwargs
        self.assertEqual(sent["response_format"], {"type": "json_object"})
        self.assertEqual(sent["model"], "llama-3.3-70b-versatile")
        self.assertIn("json", sent["messages"][0]["content"].lower())

    def test_prose_instead_of_json_is_reported_not_crashed(self):
        client = self._reply("Sure! Here's what I found:")

        with patch("openai.OpenAI", return_value=client):
            with self.assertRaises(extract.ExtractionFailed):
                extract.extract("call Arun", cfg(provider="groq"))


if __name__ == "__main__":
    unittest.main()
