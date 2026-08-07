"""Turn a raw utterance into structured items, using Claude."""

from __future__ import annotations

import json
from datetime import datetime

import anthropic

from .models import Extraction, Item

SCHEMA = {
    "type": "object",
    "properties": {
        "items": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "kind": {
                        "type": "string",
                        "enum": ["task", "deadline", "call", "idea", "note"],
                    },
                    "subject": {
                        "type": "string",
                        "description": "What to do, in the user's own words, trimmed to the essentials.",
                    },
                    "person": {
                        "type": "string",
                        "description": "Who it involves, or empty string.",
                    },
                    "due_at": {
                        "type": "string",
                        "description": "When it is due, as YYYY-MM-DD HH:MM local time. Empty string if genuinely unknown.",
                    },
                    "remind_at": {
                        "type": "string",
                        "description": "When to speak up, as YYYY-MM-DD HH:MM local time. Empty string if this needs no reminder.",
                    },
                    "confidence": {
                        "type": "number",
                        "description": "0 to 1: how sure you are this is a real commitment and not passing chatter.",
                    },
                },
                "required": ["kind", "subject", "person", "due_at", "remind_at", "confidence"],
                "additionalProperties": False,
            },
        },
        "reply": {
            "type": "string",
            "description": "One short sentence spoken back to the user confirming what was stored.",
        },
    },
    "required": ["items", "reply"],
    "additionalProperties": False,
}

SYSTEM = """You are the memory of Phantom Voice, a personal assistant whose one job is to stop its user forgetting things that matter: assignments, exam and submission deadlines, promised phone calls, emails to answer, and ideas they blurt out and would otherwise lose.

You receive one raw utterance — spoken aloud and transcribed, so expect disfluencies and transcription errors. Extract everything worth remembering.

Rules:
- One item per distinct commitment. An utterance may hold zero, one, or several.
- Resolve relative time against the current time given below. "tomorrow evening" is a real timestamp; produce it.
- kind: `deadline` for anything with a hard submission or exam date, `call` for a promise to contact a person, `task` for other to-dos, `idea` for a thought worth keeping with nothing to do, `note` for context worth storing that fits nothing else.
- remind_at: when the user should be told, not when the thing is due. For a deadline, remind a day ahead and again the morning of. Pick the single most useful moment. For an idea or note, leave it empty — those are recalled on demand, not announced.
- If the user is only thinking out loud with no commitment, return an empty items list and say so in the reply.
- Do not invent detail the user did not give. Unknown time is an empty string, not a guess.
- confidence below 0.5 means you suspect this is chatter rather than a commitment.
- reply is spoken aloud: one sentence, plain, no lists, no markdown."""


class ExtractionRefused(RuntimeError):
    """Claude declined to process the utterance."""


def _parse_dt(value: str) -> datetime | None:
    value = (value or "").strip()
    if not value:
        return None
    for fmt in ("%Y-%m-%d %H:%M", "%Y-%m-%dT%H:%M", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d"):
        try:
            return datetime.strptime(value, fmt)
        except ValueError:
            continue
    return None


def parse_payload(payload: dict) -> Extraction:
    """Convert Claude's JSON into Items. Pure — unit-testable without the API."""
    items = []
    for raw in payload.get("items", []):
        subject = (raw.get("subject") or "").strip()
        if not subject:
            continue
        items.append(
            Item(
                kind=raw.get("kind", "note"),
                subject=subject,
                person=(raw.get("person") or "").strip(),
                due_at=_parse_dt(raw.get("due_at", "")),
                remind_at=_parse_dt(raw.get("remind_at", "")),
                confidence=float(raw.get("confidence", 1.0)),
            )
        )
    return Extraction(items=items, reply=(payload.get("reply") or "").strip())


def extract(transcript: str, cfg: dict, now: datetime | None = None) -> Extraction:
    """Send one utterance to Claude and return what it found."""
    now = now or datetime.now()
    client = anthropic.Anthropic()

    context = (
        f"Current local time: {now:%Y-%m-%d %H:%M} ({now:%A}).\n\n"
        f"Utterance:\n{transcript}"
    )

    response = client.messages.create(
        model=cfg["model"]["name"],
        max_tokens=16000,
        system=SYSTEM,
        output_config={
            "effort": cfg["model"]["effort"],
            "format": {"type": "json_schema", "schema": SCHEMA},
        },
        messages=[{"role": "user", "content": context}],
    )

    if response.stop_reason == "refusal":
        raise ExtractionRefused(
            getattr(response.stop_details, "explanation", None)
            or "the request was declined"
        )

    text = next((b.text for b in response.content if b.type == "text"), "")
    return parse_payload(json.loads(text))
