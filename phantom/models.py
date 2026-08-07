"""The things Phantom remembers."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime

KINDS = ("task", "deadline", "call", "idea", "note")
STATUSES = ("open", "done", "dismissed")


@dataclass
class Item:
    """One thing the user must not forget."""

    kind: str
    subject: str
    person: str = ""
    due_at: datetime | None = None
    remind_at: datetime | None = None
    status: str = "open"
    confidence: float = 1.0
    capture_id: int | None = None
    id: int | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None
    last_surfaced_at: datetime | None = None

    def describe(self) -> str:
        """A one-line spoken/printed form."""
        who = f" {self.person}" if self.person else ""
        when = ""
        if self.due_at:
            when = f" — due {self.due_at:%a %d %b, %I:%M %p}".replace(" 0", " ")
        if self.kind == "call" and self.person:
            return f"call{who}{when}"
        return f"{self.subject}{when}"


@dataclass
class Capture:
    """One raw thing the user said or typed."""

    transcript: str
    audio_path: str = ""
    id: int | None = None
    created_at: datetime | None = None


@dataclass
class Extraction:
    """What Claude made of a capture."""

    items: list[Item] = field(default_factory=list)
    reply: str = ""
