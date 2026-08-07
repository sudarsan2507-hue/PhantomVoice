"""Quiet hours, reminder defaults, and phrasing."""

from __future__ import annotations

import unittest
from datetime import datetime, timedelta

from phantom import config, scheduler
from phantom.models import Item

def cfg() -> dict:
    """Defaults only — never the user's config.toml."""
    return {section: dict(values) for section, values in config.DEFAULTS.items()}


class QuietHoursTests(unittest.TestCase):
    def test_overnight_window_covers_both_sides_of_midnight(self):
        c = cfg()  # 23:00 -> 07:00

        self.assertTrue(scheduler.in_quiet_hours(datetime(2026, 8, 2, 23, 30), c))
        self.assertTrue(scheduler.in_quiet_hours(datetime(2026, 8, 3, 3, 0), c))
        self.assertFalse(scheduler.in_quiet_hours(datetime(2026, 8, 3, 9, 0), c))

    def test_daytime_window_does_not_wrap(self):
        c = cfg()
        c["reminders"]["quiet_start"] = "09:00"
        c["reminders"]["quiet_end"] = "17:00"

        self.assertTrue(scheduler.in_quiet_hours(datetime(2026, 8, 3, 12, 0), c))
        self.assertFalse(scheduler.in_quiet_hours(datetime(2026, 8, 3, 20, 0), c))


class FillRemindAtTests(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 8, 2, 18, 0)

    def test_derives_a_reminder_from_the_due_date(self):
        item = Item(kind="deadline", subject="submit DA", due_at=datetime(2026, 8, 4, 23, 59))

        scheduler.fill_remind_at(item, cfg(), self.now)

        self.assertEqual(item.remind_at, datetime(2026, 8, 4, 22, 59))

    def test_never_schedules_a_reminder_in_the_past(self):
        item = Item(kind="task", subject="hand in form", due_at=self.now + timedelta(minutes=5))

        scheduler.fill_remind_at(item, cfg(), self.now)

        self.assertGreater(item.remind_at, self.now)

    def test_leaves_claude_s_choice_alone(self):
        chosen = datetime(2026, 8, 3, 8, 0)
        item = Item(kind="deadline", subject="exam", due_at=datetime(2026, 8, 5, 9, 0), remind_at=chosen)

        scheduler.fill_remind_at(item, cfg(), self.now)

        self.assertEqual(item.remind_at, chosen)

    def test_ideas_are_not_announced(self):
        item = Item(kind="idea", subject="context engine should use embeddings")

        scheduler.fill_remind_at(item, cfg(), self.now)

        self.assertIsNone(item.remind_at)


class PhraseTests(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 8, 2, 18, 0)

    def test_no_items_says_nothing(self):
        self.assertEqual(scheduler.phrase([], self.now), "")

    def test_overdue_item_is_called_out_as_overdue(self):
        item = Item(kind="call", subject="call Arun", person="Arun",
                    due_at=self.now - timedelta(days=1))

        self.assertIn("still haven't", scheduler.phrase([item], self.now))

    def test_many_items_are_summarised_with_a_count(self):
        items = [Item(kind="task", subject=f"thing {n}") for n in range(5)]

        phrase = scheduler.phrase(items, self.now)

        self.assertIn("5 things", phrase)
        self.assertIn("2 more", phrase)


if __name__ == "__main__":
    unittest.main()
