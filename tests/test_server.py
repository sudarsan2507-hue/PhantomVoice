"""The phone app's API — token handling, listing, and the capture round trip.

The Claude call is stubbed, so these run offline and cost nothing.
"""

from __future__ import annotations

import asyncio
import os
import tempfile
import unittest
from datetime import datetime, timedelta
from unittest.mock import patch

from fastapi.testclient import TestClient

from phantom import config, db, extract, server
from phantom.models import Extraction, Item


def cfg() -> dict:
    return {section: dict(values) for section, values in config.DEFAULTS.items()}


class ServerTests(unittest.TestCase):
    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        self._old_home = os.environ.get("PHANTOM_HOME")
        os.environ["PHANTOM_HOME"] = self._dir.name

        self.cfg = cfg()
        self.token = config.token()
        self.client = TestClient(server.create_app(self.cfg))
        self.auth = {"X-Phantom-Token": self.token}

    def tearDown(self):
        self.client.close()
        if self._old_home is None:
            os.environ.pop("PHANTOM_HOME", None)
        else:
            os.environ["PHANTOM_HOME"] = self._old_home
        self._dir.cleanup()

    def _seed(self, **overrides) -> int:
        item = Item(kind="deadline", subject="submit the OS DA",
                    due_at=datetime.now() + timedelta(days=1))
        for key, value in overrides.items():
            setattr(item, key, value)
        conn = db.connect()
        try:
            return db.add_item(conn, item)
        finally:
            conn.close()

    # --- auth ---

    def test_api_rejects_a_missing_token(self):
        self.assertEqual(self.client.get("/api/items").status_code, 401)

    def test_api_rejects_a_wrong_token(self):
        response = self.client.get("/api/items", headers={"X-Phantom-Token": "nope"})
        self.assertEqual(response.status_code, 401)

    def test_token_may_arrive_as_a_query_parameter(self):
        response = self.client.get(f"/api/items?token={self.token}")
        self.assertEqual(response.status_code, 200)

    def test_the_app_shell_needs_no_token(self):
        self.assertEqual(self.client.get("/").status_code, 200)

    # --- reading ---

    def test_items_lists_what_is_open(self):
        self._seed()

        payload = self.client.get("/api/items", headers=self.auth).json()

        self.assertEqual(len(payload["items"]), 1)
        self.assertEqual(payload["items"][0]["subject"], "submit the OS DA")
        self.assertFalse(payload["items"][0]["overdue"])

    def test_overdue_is_flagged_for_the_phone_to_colour(self):
        self._seed(due_at=datetime.now() - timedelta(hours=2))

        payload = self.client.get("/api/items", headers=self.auth).json()

        self.assertTrue(payload["items"][0]["overdue"])

    def test_health_reports_whether_push_is_configured(self):
        payload = self.client.get("/api/health", headers=self.auth).json()

        self.assertTrue(payload["ok"])
        self.assertFalse(payload["push"])
        self.assertEqual(payload["stt"], "phone")

    def test_liveness_check_needs_no_token(self):
        """The host platform pings this; it must not need a secret."""
        response = self.client.get("/healthz")

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json()["ok"])

    # --- acting ---

    def test_done_closes_an_item(self):
        item_id = self._seed()

        self.client.post(f"/api/items/{item_id}/done", headers=self.auth)

        self.assertEqual(self.client.get("/api/items", headers=self.auth).json()["items"], [])

    def test_snooze_moves_the_reminder(self):
        item_id = self._seed(remind_at=datetime.now() - timedelta(minutes=5))

        response = self.client.post(
            f"/api/items/{item_id}/snooze", headers=self.auth, json={"minutes": 90}
        )

        self.assertEqual(response.status_code, 200)
        conn = db.connect()
        try:
            self.assertGreater(db.get_item(conn, item_id).remind_at, datetime.now())
        finally:
            conn.close()

    def test_acting_on_a_missing_item_is_a_404(self):
        response = self.client.post("/api/items/999/done", headers=self.auth)
        self.assertEqual(response.status_code, 404)

    # --- capturing ---

    def test_capture_stores_what_claude_returns(self):
        stub = Extraction(
            items=[Item(kind="call", subject="call Arun", person="Arun",
                        remind_at=datetime.now() + timedelta(hours=2))],
            reply="Noted — I'll remind you.",
        )
        with patch.object(extract, "extract", return_value=stub):
            response = self.client.post(
                "/api/capture", headers=self.auth, json={"text": "I should call Arun"}
            )

        payload = response.json()
        self.assertEqual(payload["reply"], "Noted — I'll remind you.")
        self.assertEqual(payload["items"][0]["subject"], "call Arun")
        self.assertEqual(len(self.client.get("/api/items", headers=self.auth).json()["items"]), 1)

    def test_empty_capture_is_rejected(self):
        response = self.client.post("/api/capture", headers=self.auth, json={"text": "   "})
        self.assertEqual(response.status_code, 400)

    def test_a_refusal_becomes_a_422_and_keeps_the_transcript(self):
        with patch.object(extract, "extract", side_effect=extract.ExtractionRefused("declined")):
            response = self.client.post(
                "/api/capture", headers=self.auth, json={"text": "something"}
            )

        self.assertEqual(response.status_code, 422)
        conn = db.connect()
        try:
            self.assertEqual(db.recent_captures(conn)[0].transcript, "something")
        finally:
            conn.close()

    def test_a_missing_api_key_is_explained_rather_than_a_500(self):
        boom = extract.MissingCredentials("groq", "GROQ_API_KEY", "https://console.groq.com/keys")
        with patch.object(extract, "extract", side_effect=boom):
            response = self.client.post(
                "/api/capture", headers=self.auth, json={"text": "call Arun"}
            )

        self.assertEqual(response.status_code, 503)
        self.assertIn("GROQ_API_KEY", response.json()["detail"])
        conn = db.connect()
        try:
            self.assertEqual(db.recent_captures(conn)[0].transcript, "call Arun")
        finally:
            conn.close()

    def test_an_unexpected_error_is_not_disguised_as_a_key_problem(self):
        with patch.object(extract, "extract", side_effect=ValueError("something else broke")):
            with self.assertRaises(ValueError):
                self.client.post("/api/capture", headers=self.auth, json={"text": "hi"})

    # --- the reminder loop ---

    def _always_awake(self) -> dict:
        """Quiet hours would otherwise make these tests pass or fail by clock."""
        awake = dict(self.cfg, reminders=dict(self.cfg["reminders"]))
        awake["reminders"]["quiet_start"] = "00:00"
        awake["reminders"]["quiet_end"] = "00:00"
        return awake

    def test_a_tick_surfaces_a_due_item_from_a_worker_thread(self):
        """The loop runs its tick off the event loop, where a shared SQLite
        connection would be rejected. This is that path, end to end."""
        item_id = self._seed(remind_at=datetime.now() - timedelta(minutes=1))
        app = server.create_app(self._always_awake())

        with patch("phantom.notify.announce") as announced:
            surfaced = asyncio.run(asyncio.to_thread(app.state.tick, ""))

        self.assertEqual([i.id for i in surfaced], [item_id])
        announced.assert_called_once()

        conn = db.connect()
        try:
            self.assertIsNotNone(db.get_item(conn, item_id).last_surfaced_at)
        finally:
            conn.close()

    def test_a_tick_stays_quiet_when_nothing_is_due(self):
        self._seed(remind_at=datetime.now() + timedelta(hours=5))
        app = server.create_app(self._always_awake())

        with patch("phantom.notify.announce") as announced:
            surfaced = asyncio.run(asyncio.to_thread(app.state.tick, ""))

        self.assertEqual(surfaced, [])
        announced.assert_not_called()

    def test_audio_upload_rejects_an_unknown_format(self):
        response = self.client.post(
            "/api/capture/audio?ext=exe", headers=self.auth, content=b"x" * 100
        )
        self.assertEqual(response.status_code, 400)

    def test_audio_upload_rejects_an_empty_body(self):
        response = self.client.post("/api/capture/audio?ext=webm", headers=self.auth, content=b"")
        self.assertEqual(response.status_code, 400)


if __name__ == "__main__":
    unittest.main()
