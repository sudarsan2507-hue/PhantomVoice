"""Speech out. Uses the Windows SAPI voice via PowerShell, so nothing to install."""

from __future__ import annotations

import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

SCRIPT = """
Add-Type -AssemblyName System.Speech
$synth = New-Object System.Speech.Synthesis.SpeechSynthesizer
$synth.Rate = {rate}
{select_voice}
$synth.Speak([IO.File]::ReadAllText('{text_file}', [Text.Encoding]::UTF8))
"""


def available() -> bool:
    return sys.platform == "win32" and shutil.which("powershell") is not None


def speak(text: str, cfg: dict) -> None:
    """Say `text` aloud. Always echoes to the console so the loop is visible."""
    text = text.strip()
    if not text:
        return
    print(f"  🔊 {text}")

    if not cfg["tts"]["enabled"] or not available():
        return

    voice = str(cfg["tts"]["voice"]).strip()
    select_voice = f"$synth.SelectVoice('{voice}')" if voice else ""

    tmpdir = Path(tempfile.mkdtemp(prefix="phantom-tts-"))
    text_file = tmpdir / "say.txt"
    script_file = tmpdir / "say.ps1"
    try:
        text_file.write_text(text, encoding="utf-8")
        script_file.write_text(
            SCRIPT.format(
                rate=int(cfg["tts"]["rate"]),
                select_voice=select_voice,
                text_file=str(text_file).replace("'", "''"),
            ),
            encoding="utf-8",
        )
        subprocess.run(
            [
                "powershell",
                "-NoProfile",
                "-NonInteractive",
                "-ExecutionPolicy",
                "Bypass",
                "-File",
                str(script_file),
            ],
            check=False,
            capture_output=True,
        )
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)


def list_voices() -> list[str]:
    """Names you can put in config.toml under [tts] voice."""
    if not available():
        return []
    result = subprocess.run(
        [
            "powershell",
            "-NoProfile",
            "-NonInteractive",
            "-Command",
            "Add-Type -AssemblyName System.Speech; "
            "(New-Object System.Speech.Synthesis.SpeechSynthesizer)"
            ".GetInstalledVoices().VoiceInfo.Name",
        ],
        check=False,
        capture_output=True,
        text=True,
    )
    return [line.strip() for line in result.stdout.splitlines() if line.strip()]
