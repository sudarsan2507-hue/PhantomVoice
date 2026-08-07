"""The capture pipeline, shared by the command line and the phone app.

One utterance in, stored commitments out. Nothing here prints or speaks —
callers decide how to report what happened.
"""

from __future__ import annotations

import sqlite3
from datetime import datetime

from . import db, extract, scheduler
from .models import Capture, Extraction


def capture(
    conn: sqlite3.Connection,
    cfg: dict,
    transcript: str,
    audio_path: str = "",
    now: datetime | None = None,
) -> Extraction:
    """Store an utterance, ask Claude what it means, and save what it finds.

    Raises `extract.ExtractionRefused` if Claude declines. The transcript is
    stored either way, so nothing the user said is ever lost.
    """
    transcript = transcript.strip()
    if not transcript:
        return Extraction(items=[], reply="")

    now = now or datetime.now()
    capture_id = db.add_capture(conn, Capture(transcript=transcript, audio_path=audio_path))

    result = extract.extract(transcript, cfg, now=now)
    for item in result.items:
        item.capture_id = capture_id
        scheduler.fill_remind_at(item, cfg, now)
        item.id = db.add_item(conn, item)
    return result
