"""Parsing of Claude's extraction payload — no API calls."""

from __future__ import annotations

import unittest
from datetime import datetime

from phantom.extract import parse_payload


def _raw(**overrides) -> dict:
    item = {
        "kind": "deadline",
        "subject": "submit OS DA-2",
        "person": "",
        "due_at": "2026-08-03 23:59",
        "remind_at": "2026-08-02 18:00",
        "confidence": 0.95,
    }
    item.update(overrides)
    return item


class ParsePayloadTests(unittest.TestCase):
    def test_parses_a_full_item(self):
        result = parse_payload({"items": [_raw()], "reply": "Noted."})

        self.assertEqual(result.reply, "Noted.")
        self.assertEqual(len(result.items), 1)
        item = result.items[0]
        self.assertEqual(item.kind, "deadline")
        self.assertEqual(item.subject, "submit OS DA-2")
        self.assertEqual(item.due_at, datetime(2026, 8, 3, 23, 59))
        self.assertEqual(item.remind_at, datetime(2026, 8, 2, 18, 0))

    def test_empty_timestamps_become_none(self):
        result = parse_payload({"items": [_raw(due_at="", remind_at="")], "reply": ""})

        self.assertIsNone(result.items[0].due_at)
        self.assertIsNone(result.items[0].remind_at)

    def test_date_only_timestamp_is_accepted(self):
        result = parse_payload({"items": [_raw(due_at="2026-08-03")], "reply": ""})

        self.assertEqual(result.items[0].due_at, datetime(2026, 8, 3, 0, 0))

    def test_unparseable_timestamp_does_not_raise(self):
        result = parse_payload({"items": [_raw(due_at="next tuesday-ish")], "reply": ""})

        self.assertIsNone(result.items[0].due_at)

    def test_items_without_a_subject_are_dropped(self):
        result = parse_payload({"items": [_raw(subject="  ")], "reply": "Nothing to store."})

        self.assertEqual(result.items, [])

    def test_chatter_yields_no_items(self):
        result = parse_payload({"items": [], "reply": "Nothing worth remembering there."})

        self.assertEqual(result.items, [])
        self.assertEqual(result.reply, "Nothing worth remembering there.")


if __name__ == "__main__":
    unittest.main()
