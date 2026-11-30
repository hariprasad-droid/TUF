"""Excel, Word and PowerPoint through office.ps1 (Microsoft Office automation, no extra packages)."""

import json
import os
import subprocess
from pathlib import Path

SCRIPT = Path(__file__).with_name("office.ps1")
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
POWERSHELL = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32", "WindowsPowerShell", "v1.0", "powershell.exe")


class OfficeError(RuntimeError):
    pass


def run(action: str, **args) -> dict:
    details = json.dumps({k: v for k, v in args.items() if v is not None}, ensure_ascii=False)
    if len(details) > 30000:
        raise OfficeError("That's too much content for one step. Split it into smaller parts.")
    try:
        done = subprocess.run([POWERSHELL, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File", str(SCRIPT), action],
                              capture_output=True, timeout=180, creationflags=NO_WINDOW,
                              env=dict(os.environ, TUF_ARGS=details))
    except subprocess.TimeoutExpired as exc:
        raise OfficeError("Office took longer than 3 minutes. A dialog may be waiting inside the Office app.") from exc
    except OSError as exc:
        raise OfficeError("PowerShell couldn't start.") from exc
    out = done.stdout.decode("utf-8-sig", "replace")
    if "TUFJSON:" not in out:
        lines = [l.strip() for l in done.stderr.decode("utf-8", "replace").splitlines() if l.strip()]
        raise OfficeError(lines[0] if lines else "Office didn't answer.")
    try:
        data = json.loads(out.split("TUFJSON:", 1)[1].strip())
    except ValueError as exc:
        raise OfficeError("Office returned an unreadable answer.") from exc
    if not data.get("ok"):
        raise OfficeError(data.get("error") or "Office reported an error.")
    return data
