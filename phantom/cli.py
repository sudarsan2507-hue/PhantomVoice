"""Command line entry point: `python -m phantom <command>`."""

from __future__ import annotations

import argparse
import os
import sys
import time
from datetime import datetime, timedelta

from . import audio, config, db, extract, pipeline, scheduler, stt, tts


def _capture(conn, cfg, transcript: str, audio_path: str = "") -> int:
    """Capture an utterance and report what came of it on the console."""
    transcript = transcript.strip()
    if not transcript:
        print("  Nothing was said.")
        return 0

    print(f"  📝 {transcript}")
    try:
        result = pipeline.capture(conn, cfg, transcript, audio_path=audio_path)
    except extract.ExtractionRefused as exc:
        print(f"  The model declined to process that ({exc}). The transcript is saved.")
        return 0
    except extract.ExtractionFailed as exc:
        print(f"  Couldn't read the model's answer ({exc}). The transcript is saved.")
        return 0

    for item in result.items:
        when = f" (reminder {item.remind_at:%a %d %b %H:%M})" if item.remind_at else ""
        print(f"  + [{item.id}] {item.kind}: {item.describe()}{when}")

    tts.speak(result.reply or f"Noted. {len(result.items)} item(s) stored.", cfg)
    return len(result.items)


def cmd_init(_args, cfg) -> int:
    conn = db.connect()
    conn.close()
    print(f"Database ready at {config.db_path()}")
    print(f"Recordings will go to {config.audio_dir()}")
    return 0


def cmd_note(args, cfg) -> int:
    conn = db.connect()
    _capture(conn, cfg, " ".join(args.text))
    conn.close()
    return 0


def cmd_listen(args, cfg) -> int:
    conn = db.connect()
    try:
        while True:
            input("\nPress Enter to start talking (Ctrl+C to quit). ")
            try:
                wav = audio.record_until_enter(cfg)
            except audio.AudioUnavailable as exc:
                print(f"  {exc}")
                return 1
            print("  Transcribing...")
            try:
                transcript = stt.transcribe(wav, cfg)
            except stt.SttUnavailable as exc:
                print(f"  {exc}")
                return 1
            keep = bool(cfg["audio"]["keep_recordings"])
            _capture(conn, cfg, transcript, audio_path=str(wav) if keep else "")
            if not keep:
                wav.unlink(missing_ok=True)
            if args.once:
                return 0
    except KeyboardInterrupt:
        print("\nBye.")
        return 0
    finally:
        conn.close()


def cmd_list(_args, cfg) -> int:
    conn = db.connect()
    items = db.open_items(conn)
    conn.close()
    if not items:
        print("Nothing open. You are on top of everything.")
        return 0
    for item in items:
        due = f"{item.due_at:%a %d %b %H:%M}" if item.due_at else "—"
        remind = f"{item.remind_at:%a %d %b %H:%M}" if item.remind_at else "—"
        print(f"[{item.id:>3}] {item.kind:<8} due {due:<16} remind {remind:<16} {item.subject}")
    return 0


def cmd_due(_args, cfg) -> int:
    conn = db.connect()
    now = datetime.now()
    items = db.due_items(conn, now, int(cfg["reminders"]["repeat_minutes"]))
    conn.close()
    print(scheduler.phrase(items, now) or "Nothing due right now.")
    return 0


def cmd_done(args, cfg) -> int:
    conn = db.connect()
    item = db.get_item(conn, args.id)
    if item is None:
        print(f"No item {args.id}.")
        conn.close()
        return 1
    db.set_status(conn, args.id, "done")
    conn.close()
    print(f"Done: {item.subject}")
    return 0


def cmd_snooze(args, cfg) -> int:
    conn = db.connect()
    item = db.get_item(conn, args.id)
    if item is None:
        print(f"No item {args.id}.")
        conn.close()
        return 1
    until = datetime.now() + timedelta(minutes=args.minutes)
    db.snooze(conn, args.id, until)
    conn.close()
    print(f"Snoozed until {until:%a %d %b %H:%M}: {item.subject}")
    return 0


def cmd_run(_args, cfg) -> int:
    conn = db.connect()
    interval = int(cfg["reminders"]["poll_seconds"])
    print(f"Watching for reminders every {interval}s. Ctrl+C to stop.")
    try:
        while True:
            scheduler.run_once(conn, cfg)
            time.sleep(interval)
    except KeyboardInterrupt:
        print("\nStopped.")
        return 0
    finally:
        conn.close()


def cmd_status(_args, cfg) -> int:
    """What is configured, and what still isn't."""
    from . import notify

    provider = extract.provider_of(cfg)
    spec = extract.PROVIDERS[provider]
    has_key = bool(os.environ.get(spec["key_env"], "").strip())

    conn = db.connect()
    try:
        open_count = len(db.open_items(conn))
        captures = len(db.recent_captures(conn, limit=10_000))
    finally:
        conn.close()

    tick = lambda ok: "yes" if ok else "no"  # noqa: E731
    print(f"  provider    {provider} ({spec['key_env']} set: {tick(has_key)})")
    print(f"  model       {extract.model_for(cfg)}")
    print(f"  database    {config.db_path()}")
    print(f"  remembered  {open_count} open, {captures} captures")
    print(f"  speech in   {cfg['stt']['where']}")
    print(f"  speaks here {tick(cfg['notify']['speak_on_host'] and tts.available())}")
    print(f"  phone push  {tick(notify.push_enabled(cfg))}")
    print(f"  quiet hours {cfg['reminders']['quiet_start']}–{cfg['reminders']['quiet_end']}")
    if not has_key:
        print(f"\n  Put your key in .env as {spec['key_env']}=... — see {spec['console']}")
    return 0


def cmd_serve(args, cfg) -> int:
    from . import server  # imported here so the CLI works without FastAPI

    if args.port:
        cfg["server"]["port"] = args.port
    if args.host:
        cfg["server"]["host"] = args.host
    return server.serve(cfg)


def cmd_pair(_args, cfg) -> int:
    from .server import lan_address

    port = int(cfg["server"]["port"])
    print(f"http://{lan_address()}:{port}/?token={config.token()}")
    return 0


def cmd_push(args, cfg) -> int:
    from . import notify

    if not notify.push_enabled(cfg):
        print(
            "Push is off. Install the ntfy app on your phone, subscribe to a topic "
            "name only you know, then set notify.ntfy_topic in config.toml."
        )
        return 1
    body = " ".join(args.text) or "Phantom Voice can reach this phone."
    ok = notify.push("Phantom: test", body, cfg)
    print("Sent." if ok else "Failed to send — check the topic and your connection.")
    return 0 if ok else 1


def cmd_say(args, cfg) -> int:
    tts.speak(" ".join(args.text), cfg)
    return 0


def cmd_voices(_args, _cfg) -> int:
    voices = tts.list_voices()
    if not voices:
        print("No SAPI voices found (or not running on Windows).")
        return 1
    for voice in voices:
        print(voice)
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="phantom", description="Phantom Voice — remembers what you forget."
    )
    subs = parser.add_subparsers(dest="command", required=True)

    subs.add_parser("init", help="create the database").set_defaults(func=cmd_init)
    subs.add_parser("status", help="show what is configured").set_defaults(func=cmd_status)

    note = subs.add_parser("note", help="capture by typing instead of talking")
    note.add_argument("text", nargs="+")
    note.set_defaults(func=cmd_note)

    listen = subs.add_parser("listen", help="capture by talking (push to talk)")
    listen.add_argument("--once", action="store_true", help="capture once and exit")
    listen.set_defaults(func=cmd_listen)

    subs.add_parser("list", help="show everything still open").set_defaults(func=cmd_list)
    subs.add_parser("due", help="show what is due right now").set_defaults(func=cmd_due)

    done = subs.add_parser("done", help="mark an item finished")
    done.add_argument("id", type=int)
    done.set_defaults(func=cmd_done)

    snooze = subs.add_parser("snooze", help="push an item's reminder back")
    snooze.add_argument("id", type=int)
    snooze.add_argument("minutes", type=int)
    snooze.set_defaults(func=cmd_snooze)

    subs.add_parser("run", help="watch for reminders and speak them").set_defaults(func=cmd_run)

    serve = subs.add_parser("serve", help="run the phone app and the reminder loop")
    serve.add_argument("--port", type=int, help="override the configured port")
    serve.add_argument("--host", help="override the configured bind address")
    serve.set_defaults(func=cmd_serve)

    subs.add_parser("pair", help="print the link to open on your phone").set_defaults(func=cmd_pair)

    push = subs.add_parser("push", help="send a test notification to your phone")
    push.add_argument("text", nargs="*")
    push.set_defaults(func=cmd_push)

    say = subs.add_parser("say", help="test the voice")
    say.add_argument("text", nargs="+")
    say.set_defaults(func=cmd_say)

    subs.add_parser("voices", help="list installed system voices").set_defaults(func=cmd_voices)

    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    cfg = config.load()
    try:
        return args.func(args, cfg)
    except extract.MissingCredentials as exc:
        print(f"\n{exc}\n  $env:{exc.key_env} = \"...\"\n", file=sys.stderr)
        return 1
    except Exception as exc:  # surface a readable message, not a traceback
        blob = f"{type(exc).__name__} {exc}".lower()
        if "authentication" in blob or "api_key" in blob or "api key" in blob:
            print(f"\nThe API rejected the key: {exc}\n", file=sys.stderr)
            return 1
        raise
