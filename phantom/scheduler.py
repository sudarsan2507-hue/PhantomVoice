"""Deciding what to say and when to say it."""

from __future__ import annotations

import sqlite3
from datetime import datetime, time, timedelta

from . import db, notify
from .models import Item


def _parse_clock(value: str) -> time:
    hours, _, minutes = value.partition(":")
    return time(int(hours), int(minutes or 0))


def in_quiet_hours(now: datetime, cfg: dict) -> bool:
    start = _parse_clock(cfg["reminders"]["quiet_start"])
    end = _parse_clock(cfg["reminders"]["quiet_end"])
    current = now.time()
    if start <= end:
        return start <= current < end
    return current >= start or current < end  # window crosses midnight


def fill_remind_at(item: Item, cfg: dict, now: datetime) -> Item:
    """Give an item a reminder time if Claude did not choose one."""
    if item.remind_at or item.kind in ("idea", "note"):
        return item
    if item.due_at:
        lead = timedelta(minutes=int(cfg["reminders"]["lead_minutes"]))
        item.remind_at = max(item.due_at - lead, now + timedelta(minutes=1))
    return item


def phrase(items: list[Item], now: datetime) -> str:
    """One spoken sentence covering everything currently due."""
    if not items:
        return ""
    if len(items) == 1:
        item = items[0]
        if item.due_at and item.due_at < now:
            return f"You still haven't done this: {item.describe()}."
        return f"Reminder: {item.describe()}."
    heads = "; ".join(item.describe() for item in items[:3])
    extra = f", and {len(items) - 3} more" if len(items) > 3 else ""
    return f"You have {len(items)} things waiting: {heads}{extra}."


def title_for(items: list[Item]) -> str:
    """The notification headline — short enough for a lock screen."""
    if len(items) == 1:
        return "Phantom: don't forget"
    return f"Phantom: {len(items)} things waiting"


def run_once(
    conn: sqlite3.Connection,
    cfg: dict,
    now: datetime | None = None,
    click_url: str = "",
) -> list[Item]:
    """Surface everything due right now, on every channel. Returns what went out."""
    now = now or datetime.now()
    if in_quiet_hours(now, cfg):
        return []

    items = db.due_items(conn, now, int(cfg["reminders"]["repeat_minutes"]))
    if not items:
        return []

    notify.announce(title_for(items), phrase(items, now), cfg, click_url=click_url)
    for item in items:
        db.mark_surfaced(conn, item.id, now)
    return items
