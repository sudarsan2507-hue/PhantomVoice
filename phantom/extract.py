"""Turn a raw utterance into structured items, using Claude."""

from __future__ import annotations

import json
import os
from datetime import datetime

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
- One commitment is one item with one remind_at. Never emit the same commitment twice to give it two reminder times.
- remind_at: when the user should be told, not when the thing is due. Choose the single most useful moment — for a deadline that is usually the evening before, while there is still time to act. For an idea or note, leave it empty; those are recalled on demand, not announced.
- Keep remind_at outside the user's quiet hours, given below. A reminder inside them is held until they end, which may be too late to be useful.
- If the user is only thinking out loud with no commitment, return an empty items list and say so in the reply.
- Do not invent detail the user did not give. Unknown time is an empty string, not a guess.
- confidence below 0.5 means you suspect this is chatter rather than a commitment.
- reply is spoken aloud: one sentence, plain, no lists, no markdown."""


class ExtractionRefused(RuntimeError):
    """The model declined to process the utterance."""


class ExtractionFailed(RuntimeError):
    """The model answered with something that isn't the JSON we asked for."""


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


PROVIDERS: dict[str, dict] = {
    "anthropic": {
        "default_model": "claude-opus-5",
        "key_env": "ANTHROPIC_API_KEY",
        "console": "https://console.anthropic.com",
    },
    "groq": {
        "default_model": "llama-3.3-70b-versatile",
        "key_env": "GROQ_API_KEY",
        "base_url": "https://api.groq.com/openai/v1",
        "console": "https://console.groq.com/keys",
    },
}


class MissingCredentials(RuntimeError):
    """No API key for the configured provider."""

    def __init__(self, provider: str, key_env: str, console: str):
        self.provider = provider
        self.key_env = key_env
        super().__init__(
            f"No {provider.title()} API key. Set {key_env} — get one at {console}."
        )


def provider_of(cfg: dict) -> str:
    name = str(cfg["model"].get("provider", "anthropic")).strip().lower()
    if name not in PROVIDERS:
        raise ValueError(
            f"Unknown provider {name!r}. Choose one of: {', '.join(sorted(PROVIDERS))}."
        )
    return name


def model_for(cfg: dict) -> str:
    """The configured model, or the provider's sensible default."""
    chosen = str(cfg["model"].get("name", "")).strip()
    return chosen or PROVIDERS[provider_of(cfg)]["default_model"]


def _require_key(provider: str) -> str:
    spec = PROVIDERS[provider]
    key = os.environ.get(spec["key_env"], "").strip()
    if not key:
        raise MissingCredentials(provider, spec["key_env"], spec["console"])
    return key


def _context(transcript: str, cfg: dict, now: datetime) -> str:
    quiet = cfg.get("reminders", {})
    return (
        f"Current local time: {now:%Y-%m-%d %H:%M} ({now:%A}).\n"
        f"Quiet hours: {quiet.get('quiet_start', '23:00')} to {quiet.get('quiet_end', '07:00')}.\n\n"
        f"Utterance:\n{transcript}"
    )


def _call_anthropic(transcript: str, cfg: dict, now: datetime) -> str:
    """Claude, with the schema enforced server-side."""
    import anthropic

    client = anthropic.Anthropic(api_key=_require_key("anthropic"))
    response = client.messages.create(
        model=model_for(cfg),
        max_tokens=16000,
        system=SYSTEM,
        output_config={
            "effort": cfg["model"]["effort"],
            "format": {"type": "json_schema", "schema": SCHEMA},
        },
        messages=[{"role": "user", "content": _context(transcript, cfg, now)}],
    )
    if response.stop_reason == "refusal":
        raise ExtractionRefused(
            getattr(response.stop_details, "explanation", None) or "the request was declined"
        )
    return next((b.text for b in response.content if b.type == "text"), "")


def _call_groq(transcript: str, cfg: dict, now: datetime) -> str:
    """Groq speaks the OpenAI dialect. JSON mode rather than a server-side schema,
    since schema support varies by model — `parse_payload` is defensive anyway."""
    from openai import OpenAI

    client = OpenAI(
        api_key=_require_key("groq"), base_url=PROVIDERS["groq"]["base_url"]
    )
    system = (
        f"{SYSTEM}\n\nReply with JSON only, matching this schema exactly:\n"
        f"{json.dumps(SCHEMA)}"
    )
    response = client.chat.completions.create(
        model=model_for(cfg),
        response_format={"type": "json_object"},
        messages=[
            {"role": "system", "content": system},
            {"role": "user", "content": _context(transcript, cfg, now)},
        ],
    )
    return response.choices[0].message.content or ""


CALLERS = {"anthropic": _call_anthropic, "groq": _call_groq}


def extract(transcript: str, cfg: dict, now: datetime | None = None) -> Extraction:
    """Send one utterance to the configured model and return what it found."""
    now = now or datetime.now()
    text = CALLERS[provider_of(cfg)](transcript, cfg, now)
    try:
        payload = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ExtractionFailed(f"the model did not return JSON: {text[:200]}") from exc
    return parse_payload(payload)
