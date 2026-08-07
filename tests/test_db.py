"""Storage and the due-item query, against a throwaway database."""

from __future__ import annotations

import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path

from phantom import db
from phantom.models import Capture, Item

NOW = datetime(2026, 8, 2, 18, 0)


class DbTests(unittest.TestCase):
    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        self.conn = db.connect(Path(self._dir.name) / "test.db")

    def tearDown(self):
        self.conn.close()
        self._dir.cleanup()

    def _add(self, **overrides) -> int:
        item = Item(kind="task", subject="call Arun", remind_at=NOW - timedelta(minutes=5))
        for key, value in overrides.items():
            setattr(item, key, value)
        return db.add_item(self.conn, item)

    def test_round_trips_an_item(self):
        item_id = self._add(due_at=datetime(2026, 8, 3, 9, 0), person="Arun")

        stored = db.get_item(self.conn, item_id)
        self.assertEqual(stored.subject, "call Arun")
        self.assertEqual(stored.person, "Arun")
        self.assertEqual(stored.due_at, datetime(2026, 8, 3, 9, 0))
        self.assertEqual(stored.status, "open")

    def test_due_items_include_a_passed_reminder(self):
        self._add()

        self.assertEqual(len(db.due_items(self.conn, NOW, 120)), 1)

    def test_due_items_exclude_future_and_closed_items(self):
        self._add(remind_at=NOW + timedelta(hours=2))
        closed = self._add()
        db.set_status(self.conn, closed, "done")

        self.assertEqual(db.due_items(self.conn, NOW, 120), [])

    def test_due_items_exclude_items_mentioned_recently(self):
        item_id = self._add()
        db.mark_surfaced(self.conn, item_id, NOW - timedelta(minutes=10))

        self.assertEqual(db.due_items(self.conn, NOW, 120), [])

        later = NOW + timedelta(hours=3)
        self.assertEqual(len(db.due_items(self.conn, later, 120)), 1)

    def test_snooze_pushes_the_reminder_and_clears_the_cooldown(self):
        item_id = self._add()
        db.mark_surfaced(self.conn, item_id, NOW)

        db.snooze(self.conn, item_id, NOW + timedelta(minutes=30))

        stored = db.get_item(self.conn, item_id)
        self.assertEqual(stored.remind_at, NOW + timedelta(minutes=30))
        self.assertIsNone(stored.last_surfaced_at)

    def test_open_items_skips_finished_ones(self):
        self._add(subject="submit DA")
        done = self._add(subject="already handled")
        db.set_status(self.conn, done, "done")

        subjects = [item.subject for item in db.open_items(self.conn)]
        self.assertEqual(subjects, ["submit DA"])

    def test_capture_links_to_its_items(self):
        capture_id = db.add_capture(self.conn, Capture(transcript="I should call Arun"))
        item_id = self._add(capture_id=capture_id)

        self.assertEqual(db.get_item(self.conn, item_id).capture_id, capture_id)
        self.assertEqual(db.recent_captures(self.conn)[0].transcript, "I should call Arun")


if __name__ == "__main__":
    unittest.main()
