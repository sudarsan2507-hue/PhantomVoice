"""Microphone capture. Imports are lazy so the typed path works without audio deps."""

from __future__ import annotations

import queue
import wave
from datetime import datetime
from pathlib import Path

from . import config


class AudioUnavailable(RuntimeError):
    """sounddevice / numpy are not installed or no input device exists."""


def _require_sounddevice():
    try:
        import sounddevice  # noqa: PLC0415
    except Exception as exc:  # pragma: no cover - depends on the machine
        raise AudioUnavailable(
            "sounddevice is not available. Install it with "
            "`pip install sounddevice numpy`, or use `phantom note \"...\"` to type instead."
        ) from exc
    return sounddevice


def record_until_enter(cfg: dict) -> Path:
    """Record from the default mic until the user presses Enter. Returns a .wav path."""
    sd = _require_sounddevice()
    samplerate = int(cfg["audio"]["samplerate"])
    channels = int(cfg["audio"]["channels"])

    chunks: queue.Queue = queue.Queue()

    def on_audio(indata, _frames, _time, status):
        if status:
            print(f"  (audio warning: {status})")
        chunks.put(bytes(indata))

    path = config.audio_dir() / f"{datetime.now():%Y%m%d-%H%M%S}.wav"
    with sd.RawInputStream(
        samplerate=samplerate, channels=channels, dtype="int16", callback=on_audio
    ):
        input("  Recording — press Enter to stop. ")

    frames = []
    while not chunks.empty():
        frames.append(chunks.get())

    with wave.open(str(path), "wb") as wav:
        wav.setnchannels(channels)
        wav.setsampwidth(2)  # int16
        wav.setframerate(samplerate)
        wav.writeframes(b"".join(frames))

    return path
