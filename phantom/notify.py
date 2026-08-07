"""Getting a reminder to the user, wherever they are.

Two channels, used together:

- the host machine speaks it aloud (only useful if you are sitting at it)
- a push notification reaches your phone even when nothing is open

Push goes through ntfy (https://ntfy.sh) — you install the ntfy app, subscribe
to a topic name only you know, and Phantom posts to that topic. It is off until
you set `ntfy_topic`, because it means your reminder text leaves this machine.
"""

from __future__ import annotations

import urllib.error
import urllib.request

from . import tts


def push_enabled(cfg: dict) -> bool:
    return bool(str(cfg["notify"]["ntfy_topic"]).strip())


def push(title: str, body: str, cfg: dict, click_url: str = "") -> bool:
    """Send one notification to the phone. Returns whether it went out."""
    if not push_enabled(cfg) or not body.strip():
        return False

    topic = str(cfg["notify"]["ntfy_topic"]).strip()
    server = str(cfg["notify"]["ntfy_server"]).strip().rstrip("/")

    request = urllib.request.Request(
        f"{server}/{topic}",
        data=body.encode("utf-8"),
        method="POST",
        headers={
            "Title": title.encode("utf-8").decode("latin-1", "replace"),
            "Priority": "default",
            "Tags": "bell",
            **({"Click": click_url} if click_url else {}),
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            return 200 <= response.status < 300
    except (urllib.error.URLError, OSError) as exc:
        print(f"  (push failed: {exc})")
        return False


def announce(title: str, body: str, cfg: dict, click_url: str = "") -> None:
    """Say it here and send it there — whichever channels are switched on."""
    if cfg["notify"]["speak_on_host"]:
        tts.speak(body, cfg)
    else:
        print(f"  🔔 {body}")
    push(title, body, cfg, click_url=click_url)
