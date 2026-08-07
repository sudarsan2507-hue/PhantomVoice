"""Configuration loading and filesystem paths."""

from __future__ import annotations

import os
import tomllib
from pathlib import Path

DEFAULTS: dict = {
    "model": {"name": "claude-opus-5", "effort": "low"},
    "stt": {"model": "base.en", "device": "cpu", "compute_type": "int8"},
    "tts": {"enabled": True, "voice": "", "rate": 0},
    "audio": {"samplerate": 16000, "channels": 1, "keep_recordings": False},
    "reminders": {
        "poll_seconds": 60,
        "lead_minutes": 60,
        "quiet_start": "23:00",
        "quiet_end": "07:00",
        "repeat_minutes": 120,
    },
    "server": {"host": "0.0.0.0", "port": 8765},
    "notify": {
        "speak_on_host": True,
        "ntfy_topic": "",
        "ntfy_server": "https://ntfy.sh",
    },
}


def project_root() -> Path:
    return Path(__file__).resolve().parent.parent


def data_dir() -> Path:
    """Where the database and recordings live. Override with PHANTOM_HOME."""
    root = Path(os.environ.get("PHANTOM_HOME") or project_root() / "data")
    root.mkdir(parents=True, exist_ok=True)
    return root


def db_path() -> Path:
    return data_dir() / "phantom.db"


def audio_dir() -> Path:
    d = data_dir() / "audio"
    d.mkdir(parents=True, exist_ok=True)
    return d


def web_dir() -> Path:
    """The phone app's static files, shipped inside the package."""
    return Path(__file__).resolve().parent / "web"


def token() -> str:
    """The shared secret the phone presents. Created once, then reused."""
    import secrets

    path = data_dir() / "token.txt"
    if path.exists():
        existing = path.read_text(encoding="utf-8").strip()
        if existing:
            return existing
    fresh = secrets.token_urlsafe(18)
    path.write_text(fresh, encoding="utf-8")
    return fresh


def load(path: Path | None = None) -> dict:
    """Merge config.toml (if present) over DEFAULTS, one level deep."""
    cfg = {section: dict(values) for section, values in DEFAULTS.items()}
    path = path or project_root() / "config.toml"
    if not path.exists():
        return cfg
    with path.open("rb") as f:
        user = tomllib.load(f)
    for section, values in user.items():
        if isinstance(values, dict):
            cfg.setdefault(section, {}).update(values)
        else:
            cfg[section] = values
    return cfg
