"""SQLite storage. Datetimes are stored as naive local-time ISO strings."""

from __future__ import annotations

import sqlite3
from datetime import datetime
from pathlib import Path

from . import config
from .models import Capture, Item

SCHEMA = """
CREATE TABLE IF NOT EXISTS captures (
    id          INTEGER PRIMARY KEY,
    transcript  TEXT NOT NULL,
    audio_path  TEXT NOT NULL DEFAULT '',
    created_at  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS items (
    id               INTEGER PRIMARY KEY,
    kind             TEXT NOT NULL,
    subject          TEXT NOT NULL,
    person           TEXT NOT NULL DEFAULT '',
    due_at           TEXT,
    remind_at        TEXT,
    status           TEXT NOT NULL DEFAULT 'open',
    confidence       REAL NOT NULL DEFAULT 1.0,
    capture_id       INTEGER REFERENCES captures(id),
    created_at       TEXT NOT NULL,
    updated_at       TEXT NOT NULL,
    last_surfaced_at TEXT
);

CREATE INDEX IF NOT EXISTS idx_items_open ON items(status, remind_at);
"""


def connect(path: Path | None = None) -> sqlite3.Connection:
    conn = sqlite3.connect(path or config.db_path())
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.executescript(SCHEMA)
    return conn


def _iso(value: datetime | None) -> str | None:
    return value.replace(microsecond=0).isoformat(sep=" ") if value else None


def _dt(value: str | None) -> datetime | None:
    return datetime.fromisoformat(value) if value else None


def _row_to_item(row: sqlite3.Row) -> Item:
    return Item(
        id=row["id"],
        kind=row["kind"],
        subject=row["subject"],
        person=row["person"],
        due_at=_dt(row["due_at"]),
        remind_at=_dt(row["remind_at"]),
        status=row["status"],
        confidence=row["confidence"],
        capture_id=row["capture_id"],
        created_at=_dt(row["created_at"]),
        updated_at=_dt(row["updated_at"]),
        last_surfaced_at=_dt(row["last_surfaced_at"]),
    )


def add_capture(conn: sqlite3.Connection, capture: Capture) -> int:
    now = _iso(capture.created_at or datetime.now())
    cur = conn.execute(
        "INSERT INTO captures (transcript, audio_path, created_at) VALUES (?, ?, ?)",
        (capture.transcript, capture.audio_path, now),
    )
    conn.commit()
    return int(cur.lastrowid)


def add_item(conn: sqlite3.Connection, item: Item) -> int:
    now = _iso(datetime.now())
    cur = conn.execute(
        """INSERT INTO items
           (kind, subject, person, due_at, remind_at, status, confidence,
            capture_id, created_at, updated_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (
            item.kind,
            item.subject,
            item.person,
            _iso(item.due_at),
            _iso(item.remind_at),
            item.status,
            item.confidence,
            item.capture_id,
            now,
            now,
        ),
    )
    conn.commit()
    return int(cur.lastrowid)


def get_item(conn: sqlite3.Connection, item_id: int) -> Item | None:
    row = conn.execute("SELECT * FROM items WHERE id = ?", (item_id,)).fetchone()
    return _row_to_item(row) if row else None


def open_items(conn: sqlite3.Connection) -> list[Item]:
    rows = conn.execute(
        """SELECT * FROM items WHERE status = 'open'
           ORDER BY due_at IS NULL, due_at, created_at"""
    ).fetchall()
    return [_row_to_item(r) for r in rows]


def due_items(
    conn: sqlite3.Connection, now: datetime, repeat_minutes: int
) -> list[Item]:
    """Open items whose remind_at has passed and that we haven't just mentioned."""
    cutoff = _iso(now)
    rows = conn.execute(
        """SELECT * FROM items
           WHERE status = 'open'
             AND remind_at IS NOT NULL
             AND remind_at <= ?
             AND (last_surfaced_at IS NULL
                  OR last_surfaced_at <= datetime(?, ?))
           ORDER BY remind_at""",
        (cutoff, cutoff, f"-{int(repeat_minutes)} minutes"),
    ).fetchall()
    return [_row_to_item(r) for r in rows]


def set_status(conn: sqlite3.Connection, item_id: int, status: str) -> None:
    conn.execute(
        "UPDATE items SET status = ?, updated_at = ? WHERE id = ?",
        (status, _iso(datetime.now()), item_id),
    )
    conn.commit()


def snooze(conn: sqlite3.Connection, item_id: int, until: datetime) -> None:
    conn.execute(
        "UPDATE items SET remind_at = ?, last_surfaced_at = NULL, updated_at = ? WHERE id = ?",
        (_iso(until), _iso(datetime.now()), item_id),
    )
    conn.commit()


def mark_surfaced(conn: sqlite3.Connection, item_id: int, when: datetime) -> None:
    conn.execute(
        "UPDATE items SET last_surfaced_at = ? WHERE id = ?", (_iso(when), item_id)
    )
    conn.commit()


def recent_captures(conn: sqlite3.Connection, limit: int = 10) -> list[Capture]:
    rows = conn.execute(
        "SELECT * FROM captures ORDER BY id DESC LIMIT ?", (limit,)
    ).fetchall()
    return [
        Capture(
            id=r["id"],
            transcript=r["transcript"],
            audio_path=r["audio_path"],
            created_at=_dt(r["created_at"]),
        )
        for r in rows
    ]
