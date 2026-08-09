"""HTTP server: the phone app's back end, and the reminder loop in one process.

Run it with `python -m phantom serve`. It hosts the installable web app, exposes
a small JSON API for it, and — because your laptop is the thing that is always
plugged in — keeps checking what's due and pushing it to your phone.
"""

from __future__ import annotations

import asyncio
import socket
import tempfile
from contextlib import asynccontextmanager
from datetime import datetime, timedelta
from pathlib import Path

from fastapi import Body, FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from . import config, db, extract, notify, pipeline, scheduler, stt
from .models import Item

AUDIO_SUFFIXES = {"webm", "ogg", "mp4", "m4a", "wav", "mp3"}


def lan_address() -> str:
    """This machine's address on the local network, as the phone sees it."""
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        sock.connect(("8.8.8.8", 80))  # no packets sent; just picks the route
        return sock.getsockname()[0]
    except OSError:
        return "127.0.0.1"
    finally:
        sock.close()


def as_json(item: Item) -> dict:
    return {
        "id": item.id,
        "kind": item.kind,
        "subject": item.subject,
        "person": item.person,
        "due_at": item.due_at.isoformat(sep=" ") if item.due_at else None,
        "remind_at": item.remind_at.isoformat(sep=" ") if item.remind_at else None,
        "overdue": bool(item.due_at and item.due_at < datetime.now()),
        "label": item.describe(),
    }


def create_app(cfg: dict) -> FastAPI:
    expected_token = config.token()
    click_url = ""  # filled in by serve(), once we know the address

    def tick(click_url: str) -> list[Item]:
        """One pass of the reminder check.

        The connection is opened and closed inside this call because it runs on
        a worker thread — SQLite refuses a connection handed over from another.
        """
        conn = db.connect()
        try:
            return scheduler.run_once(conn, cfg, None, click_url)
        finally:
            conn.close()

    async def reminder_loop() -> None:
        """Do the job `phantom run` does, without needing a second window."""
        interval = int(cfg["reminders"]["poll_seconds"])
        while True:
            try:
                await asyncio.to_thread(tick, app.state.click_url)
            except Exception as exc:  # a bad tick must not kill the loop
                print(f"  (reminder loop error: {exc})")
            await asyncio.sleep(interval)

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        task = asyncio.create_task(reminder_loop())
        yield
        task.cancel()

    app = FastAPI(title="Phantom Voice", lifespan=lifespan)
    app.state.click_url = click_url
    app.state.tick = tick  # exposed so the loop's one pass can be tested directly

    @app.middleware("http")
    async def guard(request: Request, call_next):
        """Everything under /api needs the token; the app shell itself does not."""
        if request.url.path.startswith("/api"):
            token = request.headers.get("x-phantom-token") or request.query_params.get("token")
            if token != expected_token:
                return JSONResponse({"detail": "bad or missing token"}, status_code=401)
        return await call_next(request)

    @app.get("/healthz")
    def healthz() -> dict:
        """Unauthenticated liveness check, for whatever platform is hosting this."""
        return {"ok": True}

    @app.get("/api/health")
    def health() -> dict:
        return {
            "ok": True,
            "push": notify.push_enabled(cfg),
            "stt": cfg["stt"]["where"],
            "quiet_now": scheduler.in_quiet_hours(datetime.now(), cfg),
        }

    @app.get("/api/items")
    def items() -> dict:
        conn = db.connect()
        try:
            return {"items": [as_json(i) for i in db.open_items(conn)]}
        finally:
            conn.close()

    @app.post("/api/capture")
    def capture_text(payload: dict = Body(...)) -> dict:
        text = str(payload.get("text", "")).strip()
        if not text:
            raise HTTPException(status_code=400, detail="nothing to capture")
        return _run_capture(text)

    @app.post("/api/capture/audio")
    async def capture_audio(request: Request, ext: str = Query("webm")) -> dict:
        """Raw audio bytes in the body — transcribed here, not on the phone."""
        suffix = ext.lower().lstrip(".")
        if suffix not in AUDIO_SUFFIXES:
            raise HTTPException(status_code=400, detail=f"unsupported audio type: {ext}")
        blob = await request.body()
        if not blob:
            raise HTTPException(status_code=400, detail="empty recording")

        path = Path(tempfile.mkdtemp(prefix="phantom-up-")) / f"upload.{suffix}"
        path.write_bytes(blob)
        try:
            transcript = await asyncio.to_thread(stt.transcribe, path, cfg)
        except stt.SttUnavailable as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        finally:
            path.unlink(missing_ok=True)

        if not transcript.strip():
            return {"transcript": "", "items": [], "reply": "I didn't catch that."}
        return await asyncio.to_thread(_run_capture, transcript)

    def _run_capture(transcript: str) -> dict:
        conn = db.connect()
        try:
            result = pipeline.capture(conn, cfg, transcript)
        except extract.ExtractionRefused as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        except extract.ExtractionFailed as exc:
            raise HTTPException(
                status_code=502,
                detail=f"Saved what you said, but couldn't read the model's answer: {exc}",
            ) from exc
        except extract.MissingCredentials as exc:
            # The transcript is already stored, so nothing said is lost.
            raise HTTPException(
                status_code=503,
                detail=f"Saved what you said, but the server has no {exc.provider} API key "
                f"set ({exc.key_env}), so I couldn't work out what it means yet.",
            ) from exc
        finally:
            conn.close()
        return {
            "transcript": transcript,
            "items": [as_json(i) for i in result.items],
            "reply": result.reply or f"Stored {len(result.items)} item(s).",
        }

    @app.post("/api/items/{item_id}/done")
    def done(item_id: int) -> dict:
        conn = db.connect()
        try:
            if db.get_item(conn, item_id) is None:
                raise HTTPException(status_code=404, detail="no such item")
            db.set_status(conn, item_id, "done")
            return {"ok": True}
        finally:
            conn.close()

    @app.post("/api/items/{item_id}/snooze")
    def snooze(item_id: int, payload: dict = Body(default={})) -> dict:
        minutes = int(payload.get("minutes", 30))
        conn = db.connect()
        try:
            if db.get_item(conn, item_id) is None:
                raise HTTPException(status_code=404, detail="no such item")
            until = datetime.now() + timedelta(minutes=minutes)
            db.snooze(conn, item_id, until)
            return {"ok": True, "remind_at": until.isoformat(sep=" ")}
        finally:
            conn.close()

    @app.get("/api/due")
    def due() -> dict:
        conn = db.connect()
        try:
            now = datetime.now()
            items = db.due_items(conn, now, int(cfg["reminders"]["repeat_minutes"]))
            return {"items": [as_json(i) for i in items], "phrase": scheduler.phrase(items, now)}
        finally:
            conn.close()

    web = config.web_dir()

    @app.get("/")
    def index() -> FileResponse:
        return FileResponse(web / "index.html")

    app.mount("/", StaticFiles(directory=web), name="web")
    return app


def app_from_env() -> FastAPI:
    """Entry point for a hosted deployment: `uvicorn phantom.server:app_from_env --factory`.

    Everything is configured through the environment there — see ENV_OVERRIDES.
    """
    import os

    cfg = config.load()
    app = create_app(cfg)
    app.state.click_url = os.environ.get("PHANTOM_PUBLIC_URL", "")
    return app


def serve(cfg: dict) -> int:
    import uvicorn

    host = str(cfg["server"]["host"])
    port = int(cfg["server"]["port"])
    token = config.token()
    url = f"http://{lan_address()}:{port}/?token={token}"

    app = create_app(cfg)
    app.state.click_url = url

    print("\n  Phantom Voice is serving.\n")
    print(f"  On this machine : http://localhost:{port}/?token={token}")
    print(f"  On your phone   : {url}")
    print("\n  Open that on the phone, then use the browser menu to")
    print("  'Add to Home screen'. The token is remembered after the first visit.")
    if notify.push_enabled(cfg):
        topic = cfg["notify"]["ntfy_topic"]
        print(f"\n  Push is on — reminders go to the ntfy topic '{topic}'.")
    else:
        print("\n  Push is off. Reminders will only be spoken on this machine.")
        print("  Set notify.ntfy_topic in config.toml to reach your phone.")
    print()

    uvicorn.run(app, host=host, port=port, log_level="warning")
    return 0
