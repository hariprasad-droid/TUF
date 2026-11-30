"""TUF local agent: an HTTP API on 127.0.0.1:8765 for the island and a local dashboard.

Two credentials:
  agent key    (X-Tuf-Token)    - island/dashboard: status, chat, tasks, voice, cancel.
  approver key (X-Tuf-Approver) - HumanConsole only: the ticket review queue.
Desktop actions inside a task are approved in native popups that only a person can answer.
"""

import hmac
import json
import os
import secrets
import subprocess
import sys
import threading
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal

import desktop

desktop.set_dpi_aware()

import psutil  # noqa: E402
from fastapi import Depends, FastAPI, HTTPException, Response  # noqa: E402
from fastapi.security import APIKeyHeader  # noqa: E402
from pydantic import BaseModel, ConfigDict, Field  # noqa: E402
from starlette.middleware.trustedhost import TrustedHostMiddleware  # noqa: E402

import providers  # noqa: E402
import voice  # noqa: E402
from brain import Brain, InferenceError, ask_local, ensure_ollama, local_model, ollama_request, unload_models  # noqa: E402
from config import AGENT_KEY, APPROVER_KEY, AUDIT, load_settings, read_key, save_settings  # noqa: E402
from orchestrator import Busy, Orchestrator  # noqa: E402

WINDOWS = Path(os.environ.get("SystemRoot", r"C:\Windows"))
APPS = {
    "notepad": WINDOWS / "System32" / "notepad.exe",
    "calculator": WINDOWS / "System32" / "calc.exe",
    "explorer": WINDOWS / "explorer.exe",
}
TTL = 60
app = FastAPI(title="TUF local agent", docs_url=None, redoc_url=None, openapi_url=None)
app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"])
agent_header = APIKeyHeader(name="X-Tuf-Token", auto_error=False)
approver_header = APIKeyHeader(name="X-Tuf-Approver", auto_error=False)
agent_key = read_key(AGENT_KEY, "TUF_TOKEN")
approver_key = read_key(APPROVER_KEY, "TUF_APPROVER_TOKEN")
if hmac.compare_digest(agent_key, approver_key):
    raise RuntimeError("Agent and approver credentials must be distinct.")
NO_STORE = {"Cache-Control": "no-store"}
audit_lock = threading.Lock()


def audit(event: str, **fields) -> None:
    record = {"at": datetime.now(timezone.utc).isoformat(), "event": event, **fields}
    with audit_lock:
        AUDIT.parent.mkdir(parents=True, exist_ok=True)
        with AUDIT.open("a", encoding="utf-8") as log:
            log.write(json.dumps(record, ensure_ascii=False) + "\n")


orchestrator = Orchestrator(audit=audit)


class Action(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    name: Literal["open_app", "screenshot"]
    target: str = Field(default="", max_length=32)


class Decision(BaseModel):
    model_config = ConfigDict(extra="forbid")
    ticket: str = Field(min_length=1, max_length=128)


class Chat(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    prompt: str = Field(min_length=1, max_length=8000)


class Task(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    prompt: str = Field(min_length=1, max_length=8000)
    voice: bool = False


@dataclass(frozen=True)
class Proposal:
    action: Action
    expires: float
    reference: str


pending: dict[str, Proposal] = {}
lock = threading.Lock()
stopped = False


def proposal_audit(event: str, proposal: Proposal | None = None) -> None:
    fields = {}
    if proposal:
        fields = {"ref": proposal.reference, "action": proposal.action.name, "target": proposal.action.target}
    audit(event, **fields)


def require_agent(key: str | None = Depends(agent_header)) -> None:
    if not key or not hmac.compare_digest(key.encode(), agent_key.encode()):
        raise HTTPException(401, "Agent credential required")


def require_human(key: str | None = Depends(approver_header)) -> None:
    if not key or not hmac.compare_digest(key.encode(), approver_key.encode()):
        audit("approval_auth_denied")
        raise HTTPException(401, "Human approver credential required")


# ----- island and dashboard -----
@app.get("/status", dependencies=[Depends(require_agent)])
def status(response: Response):
    response.headers["Cache-Control"] = "no-store"
    return {"online": True, "cpu": psutil.cpu_percent(interval=0.15), "ram": psutil.virtual_memory().percent}


@app.post("/chat", dependencies=[Depends(require_agent)])
def chat(body: Chat, response: Response):
    """Plain local answer with no tools (used by the dashboard routes)."""
    response.headers["Cache-Control"] = "no-store"
    try:
        return ask_local(body.prompt)
    except InferenceError as exc:
        raise HTTPException(503, str(exc)) from exc


@app.post("/task", dependencies=[Depends(require_agent)])
def task(body: Task, response: Response):
    """Runs a request with tools. Blocks until the task ends; poll /activity for progress."""
    response.headers["Cache-Control"] = "no-store"
    try:
        result = orchestrator.run(body.prompt, voice=body.voice)
    except Busy as exc:
        raise HTTPException(409, str(exc)) from exc
    if body.voice and load_settings().get("speak_replies", True):
        try:
            voice.speak(result["answer"])
        except OSError:
            pass
    return result


@app.get("/activity", dependencies=[Depends(require_agent)])
def activity(response: Response):
    response.headers["Cache-Control"] = "no-store"
    return {"text": orchestrator.activity, "busy": orchestrator.busy}


@app.post("/cancel", dependencies=[Depends(require_agent)])
def cancel():
    orchestrator.stop()
    return {"cancelled": True}


@app.post("/forget", dependencies=[Depends(require_agent)])
def forget():
    """Clears the conversation history (not the remembered notes)."""
    orchestrator.clear_history()
    return {"cleared": True}


@app.post("/free", dependencies=[Depends(require_agent)])
def free():
    """Frees TUF's own memory: unloads AI models, closes TUF's browser, trims the agent."""
    if orchestrator.busy:
        return {"ok": False, "message": "TUF is busy with a task. Try again when it finishes."}
    done = orchestrator.free_memory()
    message = ("Done: " + ", ".join(done) + ".") if done else "TUF was already using very little memory."
    audit("memory_freed", items=len(done))
    return {"ok": True, "message": message}


@app.post("/listen", dependencies=[Depends(require_agent)])
def listen(response: Response):
    response.headers["Cache-Control"] = "no-store"
    if orchestrator.busy:
        return {"answer": "", "error": "TUF is busy with a task."}
    try:
        return {"answer": voice.listen(), "error": ""}
    except voice.VoiceError as exc:
        return {"answer": "", "error": str(exc)}


# ----- dashboard -----
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
_gpu = {"at": -10.0, "value": None}


class ProviderId(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str = Field(min_length=1, max_length=40)


class ProviderSave(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str = Field(min_length=1, max_length=40)
    key1: str = Field(default="", max_length=500)
    key2: str = Field(default="", max_length=500)
    model: str | None = Field(default=None, max_length=200)
    base_url: str | None = Field(default=None, max_length=300)
    clear1: bool = False
    clear2: bool = False


class SettingsBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    approval: Literal["ask", "trusted", "full"] | None = None
    ask_before_screen: bool | None = None
    speak_replies: bool | None = None
    max_steps: int | None = Field(default=None, ge=1, le=50)
    model: str | None = Field(default=None, min_length=1, max_length=100)
    vision_model: str | None = Field(default=None, max_length=100)
    keep_model_minutes: int | None = Field(default=None, ge=0, le=60)
    low_memory: bool | None = None
    think: bool | None = None
    num_ctx: int | None = Field(default=None, ge=2048, le=32768)


def gpu_info():
    """NVIDIA GPU load from nvidia-smi, refreshed at most every 3 seconds."""
    if time.monotonic() - _gpu["at"] < 3:
        return _gpu["value"]
    value = None
    try:
        out = subprocess.run(["nvidia-smi", "--query-gpu=name,utilization.gpu,memory.used,memory.total,temperature.gpu",
                              "--format=csv,noheader,nounits"], capture_output=True, timeout=4, creationflags=NO_WINDOW)
        if out.returncode == 0:
            parts = [p.strip() for p in out.stdout.decode("utf-8", "replace").splitlines()[0].split(",")]
            value = {"name": parts[0], "util": float(parts[1]), "mem_used": float(parts[2]),
                     "mem_total": float(parts[3]), "temp": float(parts[4])}
    except (OSError, subprocess.SubprocessError, ValueError, IndexError):
        value = None
    _gpu.update(at=time.monotonic(), value=value)
    return value


def local_models() -> tuple:
    try:
        return True, sorted(m["name"] for m in ollama_request("/api/tags", timeout=3).get("models", []))
    except (InferenceError, KeyError, TypeError):
        return False, []


def light_note(settings: dict, models: list) -> str:
    light = (settings.get("light_model") or "").strip()
    if settings.get("low_memory", True) and light and models and light not in models and f"{light}:latest" not in models:
        return f"Low memory mode is on, but {light} isn't downloaded yet. Run: ollama pull {light}"
    return ""


def warm_up(delay: float = 20) -> None:
    """The first request after Windows starts is slow (the graphics card prepares its code and the
    model file is read cold): about a minute. Do that once in the background, then unload again,
    so the owner's first request is quick."""
    time.sleep(delay)
    if orchestrator.busy:
        return
    try:
        settings = load_settings()
        brain = Brain(settings)
        if brain.cloud or not brain.local:
            return
        ensure_ollama()
        if orchestrator.busy:
            return
        ollama_request("/api/chat", {
            "model": brain.local, "stream": False, "keep_alive": "0",
            "messages": [{"role": "user", "content": "Reply with OK. " + "warm up " * 300}],
            "options": {"num_ctx": int(settings.get("num_ctx", 8192)), "num_predict": 1, "use_mmap": False},
        }, timeout=300)
    except (InferenceError, ValueError, TypeError, OSError):
        pass


def janitor(idle_seconds: float = 120, every: float = 60) -> None:
    """Keeps TUF small while it waits: after each task (once idle for a while) it hands spare
    memory back to Windows and makes sure TUF's model isn't left loaded when keep_model_minutes is 0."""
    handled = None
    while True:
        time.sleep(every)
        done = orchestrator.last_done
        if orchestrator.busy or done == handled or time.monotonic() - done < idle_seconds:
            continue
        handled = done
        try:
            settings = load_settings()
            if int(settings.get("keep_model_minutes", 0)) == 0 and not orchestrator.busy:
                unload_models([settings.get("model"), settings.get("light_model")])
        except (InferenceError, ValueError, TypeError):
            pass
        try:
            desktop.trim_memory()
        except OSError:
            pass


@app.get("/study/reminder", dependencies=[Depends(require_agent)])
def study_reminder():
    """One tray reminder a day about study deadlines that are close (shown by the island)."""
    import study

    try:
        return {"text": study.reminder()}
    except (OSError, ValueError):
        return {"text": ""}


@app.get("/dashboard", dependencies=[Depends(require_agent)])
def dashboard(response: Response):
    response.headers["Cache-Control"] = "no-store"
    memory = psutil.virtual_memory()
    disk = psutil.disk_usage(os.environ.get("SystemDrive", "C:") + "\\" if os.name == "nt" else "/")
    battery = psutil.sensors_battery() if hasattr(psutil, "sensors_battery") else None
    settings = load_settings()
    running, models = local_models()
    provider = settings.get("provider", "ollama")
    cloud = providers.active_cloud(settings)
    note = ""
    if provider != "ollama" and not cloud:
        note = "The chosen online service needs a key and a model, so TUF is using this PC for now."
    return {
        "system": {
            "cpu": psutil.cpu_percent(interval=0.2), "ram": memory.percent,
            "ram_total_gb": round(memory.total / 2**30, 1),
            "disk_free_gb": round(disk.free / 2**30), "disk_total_gb": round(disk.total / 2**30),
            "battery": battery.percent if battery else None, "plugged": bool(battery and battery.power_plugged),
            "uptime_h": round((time.time() - psutil.boot_time()) / 3600, 1), "gpu": gpu_info(),
        },
        "brain": {"provider": provider if cloud else "ollama",
                  "provider_name": cloud["name"] if cloud else "This PC (Ollama)",
                  "model": cloud["model"] if cloud else local_model(settings),
                  "ollama": running, "local_models": models, "note": note or light_note(settings, models),
                  "low_memory": bool(settings.get("low_memory", True))},
        "busy": orchestrator.busy, "activity": orchestrator.activity,
    }


@app.get("/history", dependencies=[Depends(require_agent)])
def history(response: Response):
    response.headers["Cache-Control"] = "no-store"
    actions = []
    try:
        lines = AUDIT.read_text(encoding="utf-8").splitlines()[-500:]
    except OSError:
        lines = []
    for line in lines:
        try:
            record = json.loads(line)
            event = record.get("event", "")
            if not (event.startswith("approval_") or event in ("tool_done", "tool_failed", "kill_switch")):
                continue
            when = datetime.fromisoformat(record["at"]).astimezone().strftime("%d %b %H:%M")
        except (ValueError, KeyError, TypeError):
            continue
        actions.append({"at": when, "kind": event, "tool": record.get("tool", ""), "summary": record.get("summary", "")})
    return {"messages": orchestrator.history[-20:], "actions": actions[-40:][::-1]}


@app.get("/providers", dependencies=[Depends(require_agent)])
def list_providers(response: Response):
    response.headers["Cache-Control"] = "no-store"
    settings = load_settings()
    _, models = local_models()
    return {"active": settings.get("provider", "ollama"), "local_model": settings["model"],
            "local_models": models, "providers": providers.listing(settings.get("provider", "ollama"))}


@app.post("/providers/save", dependencies=[Depends(require_agent)])
def save_provider(body: ProviderSave):
    try:
        providers.save(body.id, body.key1, body.key2, body.model, body.base_url, body.clear1, body.clear2)
    except providers.ProviderError as exc:
        return {"ok": False, "message": str(exc)}
    audit("api_key_saved", provider=body.id)
    return {"ok": True, "message": "Saved."}


@app.post("/providers/use", dependencies=[Depends(require_agent)])
def use_provider(body: ProviderId):
    if body.id == "ollama":
        save_settings({"provider": "ollama"})
        return {"ok": True, "message": "TUF now thinks on this PC (Ollama)."}
    try:
        e = providers.entry(body.id)
    except providers.ProviderError as exc:
        return {"ok": False, "message": str(exc)}
    if not e["keys"] or not e["model"] or not e["base_url"]:
        return {"ok": False, "message": "Paste a key and choose a model first, then press Use."}
    save_settings({"provider": body.id})
    audit("provider_selected", provider=body.id)
    return {"ok": True, "message": f"TUF now uses {e['name']} ({e['model']})."}


@app.post("/providers/test", dependencies=[Depends(require_agent)])
def test_provider(body: ProviderId):
    try:
        return {"ok": True, "message": providers.test(body.id)}
    except providers.ProviderError as exc:
        return {"ok": False, "message": str(exc)}


@app.post("/providers/models", dependencies=[Depends(require_agent)])
def provider_models(body: ProviderId):
    if body.id == "ollama":
        running, models = local_models()
        return {"ok": running, "models": models, "message": f"{len(models)} models on this PC" if running else "Ollama isn't running."}
    try:
        models = providers.models(body.id)
    except providers.ProviderError as exc:
        return {"ok": False, "models": [], "message": str(exc)}
    return {"ok": True, "models": models, "message": f"{len(models)} models"}


@app.get("/settings", dependencies=[Depends(require_agent)])
def get_settings(response: Response):
    response.headers["Cache-Control"] = "no-store"
    return load_settings()


@app.post("/settings", dependencies=[Depends(require_agent)])
def update_settings(body: SettingsBody):
    changes = {k: v for k, v in body.model_dump().items() if v is not None}
    save_settings(changes)
    audit("settings_changed", fields=sorted(changes))
    return {"ok": True, "message": "Saved. New requests use these settings."}


# ----- ticket queue reviewed in HumanConsole.ps1 -----
def expire_tickets() -> None:
    now = time.monotonic()
    for ticket in [k for k, p in pending.items() if p.expires <= now]:
        proposal_audit("expired", pending.pop(ticket))


@app.post("/propose", dependencies=[Depends(require_agent)])
def propose(action: Action, response: Response):
    if (action.name == "open_app" and action.target not in APPS) or (action.name == "screenshot" and action.target):
        proposal_audit("proposal_denied")
        raise HTTPException(403, "Action or target is outside the allowlist")
    with lock:
        expire_tickets()
        if stopped:
            raise HTTPException(409, "Desktop actions are stopped until agent restart")
        if len(pending) >= 128:
            raise HTTPException(429, "Too many pending proposals")
        ticket = secrets.token_urlsafe(32)
        item = Proposal(action, time.monotonic() + TTL, secrets.token_hex(8))
        proposal_audit("proposed", item)
        pending[ticket] = item
    response.headers["Cache-Control"] = "no-store"
    return {"ticket": ticket, "action": action, "requires_approval": True, "expires_in": TTL}


@app.get("/pending", dependencies=[Depends(require_human)])
def list_pending(response: Response):
    with lock:
        expire_tickets()
        response.headers["Cache-Control"] = "no-store"
        return [{"ticket": k, "action": p.action} for k, p in pending.items()]


def consume(ticket: str) -> Proposal:
    expire_tickets()
    item = pending.pop(ticket, None)
    if item is None:
        proposal_audit("invalid_ticket")
        raise HTTPException(400, "Invalid, expired or spent ticket")
    return item


def execute(action: Action):
    if action.name == "open_app":
        executable = APPS[action.target]
        subprocess.Popen([str(executable)], cwd=executable.parent, shell=False, close_fds=True)
        return {"success": True}
    capture = subprocess.run(
        [sys.executable, str(Path(__file__).with_name("capture.py"))],
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        check=True,
        timeout=12,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    return Response(capture.stdout, media_type="image/png", headers=NO_STORE)


@app.post("/approve", dependencies=[Depends(require_human)])
def approve(decision: Decision):
    with lock:
        item = consume(decision.ticket)
        proposal_audit("approved", item)
        try:
            result = execute(item.action)
        except Exception as exc:
            proposal_audit("execution_failed", item)
            raise HTTPException(503, "Windows could not complete this action in the current desktop session") from exc
        proposal_audit("executed", item)
        return result


@app.post("/reject", dependencies=[Depends(require_human)])
def reject(decision: Decision):
    with lock:
        proposal_audit("rejected", consume(decision.ticket))
    return {"rejected": True}


@app.post("/stop", dependencies=[Depends(require_human)])
def stop_actions():
    global stopped
    orchestrator.stop()
    with lock:
        stopped = True
        cancelled = list(pending.values())
        pending.clear()
        for item in cancelled:
            proposal_audit("cancelled", item)
        audit("desktop_actions_stopped")
    return {"desktop_actions": "stopped"}


threading.Thread(target=janitor, daemon=True, name="tuf-janitor").start()
if os.environ.get("TUF_NO_WARMUP") != "1":
    threading.Thread(target=warm_up, daemon=True, name="tuf-warm-up").start()
