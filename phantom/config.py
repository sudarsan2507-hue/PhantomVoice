"""Configuration loading and filesystem paths."""

from __future__ import annotations

import os
import tomllib
from pathlib import Path

DEFAULTS: dict = {
    # provider: "anthropic" or "groq". Leave name empty for the provider's default.
    "model": {"provider": "anthropic", "name": "", "effort": "low"},
    # where: "phone" lets the browser transcribe and send text; "server" uploads
    # audio for Whisper to handle here. The phone falls back to "server" on its own
    # if its browser has no speech recognition.
    "stt": {"where": "phone", "model": "base.en", "device": "cpu", "compute_type": "int8"},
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


def parse_env_file(text: str) -> dict[str, str]:
    """A small KEY=value reader. Enough for a .env, with no dependency.

    Blank lines and `#` comments are skipped, `export ` prefixes are tolerated,
    and surrounding quotes are stripped.
    """
    values: dict[str, str] = {}
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip().removeprefix("export ").strip()
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        if key:
            values[key] = value
    return values


def load_env_file(path: Path | None = None) -> dict[str, str]:
    """Read .env into the environment. A real environment variable always wins."""
    path = path or project_root() / ".env"
    if not path.exists():
        return {}
    values = parse_env_file(path.read_text(encoding="utf-8"))
    for key, value in values.items():
        os.environ.setdefault(key, value)
    return values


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
    """The shared secret the phone presents. Created once, then reused.

    PHANTOM_TOKEN wins when set, which is how a hosted deployment gets one
    without a writable disk to remember it on.
    """
    import secrets

    from_env = os.environ.get("PHANTOM_TOKEN", "").strip()
    if from_env:
        return from_env

    path = data_dir() / "token.txt"
    if path.exists():
        existing = path.read_text(encoding="utf-8").strip()
        if existing:
            return existing
    fresh = secrets.token_urlsafe(18)
    path.write_text(fresh, encoding="utf-8")
    return fresh


# Settings a hosted deployment has to set without a config file to edit.
ENV_OVERRIDES: dict[str, tuple[str, str, type]] = {
    "PHANTOM_PORT": ("server", "port", int),
    "PHANTOM_PROVIDER": ("model", "provider", str),
    "PHANTOM_MODEL": ("model", "name", str),
    "PHANTOM_NTFY_TOPIC": ("notify", "ntfy_topic", str),
    "PHANTOM_NTFY_SERVER": ("notify", "ntfy_server", str),
    "PHANTOM_SPEAK": ("notify", "speak_on_host", bool),
    "PHANTOM_STT": ("stt", "where", str),
}


def _coerce(raw: str, kind: type):
    if kind is bool:
        return raw.strip().lower() in ("1", "true", "yes", "on")
    return kind(raw)


def apply_env(cfg: dict, environ: dict | None = None) -> dict:
    """Let environment variables win over the config file. Mutates and returns cfg."""
    environ = os.environ if environ is None else environ
    for name, (section, key, kind) in ENV_OVERRIDES.items():
        raw = environ.get(name)
        if raw is not None and str(raw).strip() != "":
            cfg.setdefault(section, {})[key] = _coerce(str(raw), kind)
    return cfg


def load(path: Path | None = None) -> dict:
    """DEFAULTS, then config.toml if present, then .env, then the environment."""
    load_env_file()
    cfg = {section: dict(values) for section, values in DEFAULTS.items()}
    path = path or project_root() / "config.toml"
    if path.exists():
        with path.open("rb") as f:
            user = tomllib.load(f)
        for section, values in user.items():
            if isinstance(values, dict):
                cfg.setdefault(section, {}).update(values)
            else:
                cfg[section] = values
    return apply_env(cfg)
