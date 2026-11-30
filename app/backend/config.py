"""Paths, settings and local credentials for TUF.

The program folder (C:\\Program Files\\TUF) stays read-only. Everything TUF writes at
runtime lives in %LOCALAPPDATA%\\TUF: credentials, settings, memory, logs and the venv.
"""

import json
import os
import secrets
import tempfile
from pathlib import Path

BACKEND = Path(__file__).resolve().parent
APP = BACKEND.parent


def _data_root() -> Path:
    override = os.environ.get("TUF_DATA")
    if override:
        return Path(override)
    base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
    return Path(base) / "TUF"


DATA = _data_root()
PRIVATE = DATA / "private"
AGENT_KEY = PRIVATE / "agent.env"
APPROVER_KEY = PRIVATE / "approver.env"
SETTINGS = DATA / "settings.json"
MEMORY = DATA / "memory.json"
HISTORY = DATA / "history.json"
AUDIT = DATA / "audit.jsonl"

SETTINGS_VERSION = 2

DEFAULTS = {
    # Local Ollama model that plans and calls tools.
    "model": "qwen3:4b",
    # Low memory mode: use the small model below instead of "model" once it is downloaded.
    # qwen3.5:2b (4-bit) fits completely in a 4 GB graphics card, can see the screen itself and
    # uses tools far more reliably than qwen3:1.7b.
    "low_memory": True,
    "light_model": "qwen3.5:2b-q4_K_M",
    # Ollama model with vision for look_at_screen/find_on_screen. Empty = first installed vision model.
    "vision_model": "",
    # "ask": every action that changes something needs your Yes.
    # "trusted": only file changes, PowerShell, closing windows and power actions ask.
    # "full": only deleting or overwriting files, shutdown/restart and destructive PowerShell ask.
    "approval": "ask",
    # Ask before TUF captures the screen for the local vision model.
    "ask_before_screen": True,
    # Read replies aloud when the request came from the microphone.
    "speak_replies": True,
    # Let models that can choose (like qwen3:1.7b) think before acting. A few seconds slower,
    # but small models then use their tools instead of guessing.
    "think": True,
    # Working memory of the model in tokens. Smaller = less memory. With qwen3.5 it all sits on the
    # graphics card and is tiny (about 100 MB at 16384), so it costs no normal RAM.
    "num_ctx": 16384,
    # Minutes the model stays loaded after a task (0 = unload as soon as the task ends).
    "keep_model_minutes": 0,
    "max_steps": 20,
    # "ollama" keeps everything on this PC. Otherwise the id of a service on the dashboard's API keys page.
    "provider": "ollama",
    # TUF's own browser window: "auto" (Chrome, else Edge), "chrome" or "edge".
    "browser": "auto",
    "settings_version": SETTINGS_VERSION,
}


def _migrate(stored: dict) -> dict:
    """Older TUF versions saved memory-hungry defaults; drop them so the new ones apply."""
    if int(stored.get("settings_version") or 1) < 2:
        if stored.get("num_ctx") == 8192:
            stored.pop("num_ctx")
        if stored.get("keep_model_minutes") == 2:
            stored.pop("keep_model_minutes")
        if stored.get("think") is False:
            stored.pop("think")
        stored["settings_version"] = SETTINGS_VERSION
    return stored


def load_settings() -> dict:
    settings = dict(DEFAULTS)
    try:
        stored = json.loads(SETTINGS.read_text(encoding="utf-8"))
        if isinstance(stored, dict):
            settings.update({k: v for k, v in _migrate(stored).items() if k in DEFAULTS})
    except (OSError, ValueError):
        pass
    return settings


def save_settings(changes: dict) -> dict:
    settings = load_settings()
    settings.update({k: v for k, v in changes.items() if k in DEFAULTS})
    SETTINGS.parent.mkdir(parents=True, exist_ok=True)
    SETTINGS.write_text(json.dumps(settings, indent=2) + "\n", encoding="utf-8")
    return settings


def read_key(path: Path, name: str) -> str:
    prefix = f"{name}="
    line = path.read_text(encoding="ascii").strip()
    token = line.removeprefix(prefix)
    if not line.startswith(prefix) or len(token) != 64 or not all(c in "0123456789abcdef" for c in token):
        raise RuntimeError(f"Invalid {path.name}. Run TUF setup again.")
    return token


def _write_new(path: Path, text: str) -> None:
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False, mode="w", encoding="ascii") as fp:
        tmp = Path(fp.name)
        fp.write(text)
    try:
        tmp.rename(path)  # On Windows this refuses to replace an existing file.
    except FileExistsError:
        pass
    finally:
        tmp.unlink(missing_ok=True)


def initialize() -> None:
    PRIVATE.mkdir(parents=True, exist_ok=True)
    for path, name in ((AGENT_KEY, "TUF_TOKEN"), (APPROVER_KEY, "TUF_APPROVER_TOKEN")):
        if not path.exists():
            _write_new(path, f"{name}={secrets.token_hex(32)}\n")
        read_key(path, name)
    if not SETTINGS.exists():
        SETTINGS.write_text(json.dumps(DEFAULTS, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    if os.name != "nt":
        raise SystemExit("Run Tuf.ps1 on Windows to set up TUF.")
    initialize()
    print(f"TUF data folder: {DATA}")
