"""Speech to text with faster-whisper, running locally on the CPU."""

from __future__ import annotations

from pathlib import Path

_model = None


class SttUnavailable(RuntimeError):
    """faster-whisper is not installed."""


def _load(cfg: dict):
    """Load the Whisper model once and keep it for the process's lifetime."""
    global _model
    if _model is not None:
        return _model
    try:
        from faster_whisper import WhisperModel  # noqa: PLC0415
    except Exception as exc:  # pragma: no cover - depends on the machine
        raise SttUnavailable(
            "faster-whisper is not available. Install it with "
            "`pip install faster-whisper`, or use `phantom note \"...\"` to type instead."
        ) from exc

    _model = WhisperModel(
        cfg["stt"]["model"],
        device=cfg["stt"]["device"],
        compute_type=cfg["stt"]["compute_type"],
    )
    return _model


def transcribe(wav_path: Path, cfg: dict) -> str:
    model = _load(cfg)
    segments, _info = model.transcribe(str(wav_path), vad_filter=True)
    return " ".join(segment.text.strip() for segment in segments).strip()
