"""Microphone input and spoken replies with Windows' built-in speech engines (speech.ps1)."""

import os
import re
import subprocess
from pathlib import Path

SCRIPT = Path(__file__).with_name("speech.ps1")
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
POWERSHELL = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32", "WindowsPowerShell", "v1.0", "powershell.exe")
BASE = [POWERSHELL, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File", str(SCRIPT)]

_speaker: subprocess.Popen | None = None


class VoiceError(RuntimeError):
    pass


def listen(seconds: int = 12) -> str:
    try:
        done = subprocess.run(BASE + ["-Mode", "Listen", "-Seconds", str(seconds)], capture_output=True,
                              timeout=seconds + 25, creationflags=NO_WINDOW)
    except subprocess.TimeoutExpired as exc:
        raise VoiceError("The microphone didn't respond in time.") from exc
    except OSError as exc:
        raise VoiceError("Windows speech couldn't start.") from exc
    if done.returncode != 0:
        lines = [l.strip() for l in done.stderr.decode("utf-8", "replace").splitlines() if l.strip()]
        detail = lines[0] if lines else ""
        if "audio" in detail.lower() or "device" in detail.lower():
            detail = "No working microphone was found."
        raise VoiceError(detail or "Voice input failed.")
    return done.stdout.decode("utf-8-sig", "replace").strip()


def plain(text: str) -> str:
    text = re.sub(r"https?://\S+", "the link", text)
    text = re.sub(r"[*_`#>|]", "", text)
    return re.sub(r"\s+", " ", text).strip()


def speak(text: str) -> None:
    global _speaker
    text = plain(text)[:1500]
    if not text:
        return
    if _speaker is not None and _speaker.poll() is None:
        _speaker.kill()
    env = dict(os.environ, TUF_TEXT=text)
    _speaker = subprocess.Popen(BASE + ["-Mode", "Speak"], env=env, creationflags=NO_WINDOW,
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
