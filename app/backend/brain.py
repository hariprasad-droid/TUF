"""Model access for TUF: local Ollama by default, an optional OpenAI-compatible cloud API.

This module only produces text and tool-call requests. It cannot execute anything and it
never sees TUF's credentials.
"""

import argparse
import json
import os
import re
import subprocess
import time
import uuid
from dataclasses import dataclass, field
from http.client import HTTPConnection, HTTPException

OLLAMA_HOST, OLLAMA_PORT = "127.0.0.1", 11434
THINK = re.compile(r"<think>.*?(</think>|$)", re.S)
TEXT_TOOL_CALL = re.compile(r"<tool_call>\s*(\{.*?\})\s*</tool_call>", re.S)


class InferenceError(RuntimeError):
    pass


@dataclass
class Reply:
    text: str
    calls: list = field(default_factory=list)  # [{"id", "name", "arguments": dict}]
    model: str = ""


def _call_id() -> str:
    return "call_" + uuid.uuid4().hex[:10]


def clean_text(text: str) -> str:
    text = THINK.sub("", text or "")
    if "</think>" in text:  # thinking models whose prompt already opened <think>
        text = text.rsplit("</think>", 1)[1]
    return TEXT_TOOL_CALL.sub("", text).strip()


FENCE = re.compile(r"^```(?:json)?\s*(.*?)\s*```$", re.S)


def _as_call(data) -> dict | None:
    if not isinstance(data, dict) or set(data) - {"name", "arguments", "parameters"}:
        return None
    name, args = data.get("name"), data.get("arguments", data.get("parameters", {}))
    if isinstance(args, str):
        try:
            args = json.loads(args)
        except ValueError:
            args = {}
    if isinstance(name, str) and re.fullmatch(r"[a-z_][a-z0-9_]{1,40}", name) and isinstance(args, dict):
        return {"id": _call_id(), "name": name, "arguments": args}
    return None


def parse_text_tool_calls(text: str) -> list:
    """Small models sometimes write tool calls as text instead of structured calls: inside
    <tool_call> tags, or as a bare {"name": ..., "arguments": {...}} reply."""
    calls = []
    for raw in TEXT_TOOL_CALL.findall(text or ""):
        try:
            call = _as_call(json.loads(raw))
        except ValueError:
            continue
        if call:
            calls.append(call)
    if calls:
        return calls
    body = THINK.sub("", text or "").rsplit("</think>", 1)[-1].strip()
    fenced = FENCE.match(body)
    if fenced:
        body = fenced.group(1)
    if not body.startswith(("{", "[")):
        return []
    decoder, pos, found = json.JSONDecoder(), 0, []
    try:
        while pos < len(body):
            data, end = decoder.raw_decode(body, pos)
            items = data if isinstance(data, list) else [data]
            parsed = [_as_call(item) for item in items]
            if not items or None in parsed:
                return []
            found += parsed
            pos = end
            while pos < len(body) and body[pos] in " \t\r\n,":
                pos += 1
    except ValueError:
        return []
    return found


def _arguments(value) -> dict:
    if isinstance(value, dict):
        return value
    if isinstance(value, str):
        try:
            parsed = json.loads(value or "{}")
            return parsed if isinstance(parsed, dict) else {}
        except ValueError:
            return {}
    return {}


def ollama_up() -> bool:
    try:
        ollama_request("/api/version", timeout=2)
        return True
    except InferenceError:
        return False


def find_ollama() -> str:
    import shutil

    local = os.path.join(os.environ.get("LOCALAPPDATA", ""), "Programs", "Ollama", "ollama.exe")
    return local if os.path.isfile(local) else (shutil.which("ollama") or "")


def ensure_ollama(wait: float = 30) -> bool:
    """Starts Ollama's server, hidden, when it isn't running (for example after its window was
    closed). Returns True once it answers."""
    if ollama_up():
        return True
    exe = find_ollama() if os.name == "nt" else ""
    if not exe:
        return False
    from config import DATA

    env = dict(os.environ, OLLAMA_FLASH_ATTENTION="1", OLLAMA_KV_CACHE_TYPE="q8_0", OLLAMA_MAX_LOADED_MODELS="1")
    with open(os.path.join(DATA, "ollama-server.log"), "wb") as log:
        subprocess.Popen([exe, "serve"], env=env, stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT,
                         creationflags=0x08000000 | 0x00000200)  # no window, own process group
    end = time.monotonic() + wait
    while time.monotonic() < end:
        time.sleep(0.5)
        if ollama_up():
            return True
    return False


def ollama_request(path: str, payload: dict | None = None, timeout: float = 600) -> dict:
    conn = HTTPConnection(OLLAMA_HOST, OLLAMA_PORT, timeout=timeout)
    try:
        if payload is None:
            conn.request("GET", path)
        else:
            conn.request("POST", path, json.dumps(payload), {"Content-Type": "application/json"})
        response = conn.getresponse()
        body = response.read()
        if response.status != 200:
            try:
                detail = json.loads(body).get("error", "")
            except ValueError:
                detail = body[:200].decode("utf-8", "replace")
            raise InferenceError(f"Ollama returned HTTP {response.status}: {detail}".strip())
        return json.loads(body)
    except (OSError, HTTPException) as exc:
        raise InferenceError("Ollama isn't running and TUF couldn't start it. Open the Ollama app, then try again.") from exc
    except ValueError as exc:
        raise InferenceError("Ollama returned an invalid response.") from exc
    finally:
        conn.close()


def to_ollama(messages: list) -> list:
    out = []
    for m in messages:
        role = m["role"]
        if role == "assistant":
            item = {"role": "assistant", "content": m.get("content", "")}
            if m.get("calls"):
                item["tool_calls"] = [{"function": {"name": c["name"], "arguments": c["arguments"]}} for c in m["calls"]]
            out.append(item)
        elif role == "tool":
            out.append({"role": "tool", "content": m["content"], "tool_name": m["name"]})
        else:
            item = {"role": role, "content": m["content"]}
            if m.get("images"):
                item["images"] = list(m["images"])
            out.append(item)
    return out


def to_openai(messages: list) -> list:
    out = []
    for m in messages:
        role = m["role"]
        if role == "assistant":
            item = {"role": "assistant", "content": m.get("content") or None}
            if m.get("calls"):
                item["tool_calls"] = [
                    {"id": c["id"], "type": "function",
                     "function": {"name": c["name"], "arguments": json.dumps(c["arguments"])}}
                    for c in m["calls"]
                ]
            out.append(item)
        elif role == "tool":
            out.append({"role": "tool", "tool_call_id": m["id"], "content": m["content"]})
        elif m.get("images"):
            parts = [{"type": "text", "text": m["content"]}]
            parts += [{"type": "image_url", "image_url": {"url": "data:image/png;base64," + b}} for b in m["images"]]
            out.append({"role": role, "content": parts})
        else:
            out.append({"role": role, "content": m["content"]})
    return out


_tags = {"at": -1e9, "names": frozenset()}


def installed_models(max_age: float = 30) -> frozenset:
    """Names of the models Ollama has on disk (cached for a short time)."""
    import time

    if time.monotonic() - _tags["at"] > max_age:
        try:
            names = frozenset(m["name"] for m in ollama_request("/api/tags", timeout=5).get("models", []))
        except (InferenceError, KeyError, TypeError):
            return _tags["names"]
        _tags.update(at=time.monotonic(), names=names)
    return _tags["names"]


def local_model(settings: dict) -> str:
    """The Ollama model TUF uses: the small one in low memory mode once it is downloaded."""
    light = (settings.get("light_model") or "").strip()
    if settings.get("low_memory", True) and light:
        names = installed_models()
        # Unknown (Ollama not answering yet) counts as installed: never fall back to the big model by accident.
        if not names or light in names or f"{light}:latest" in names:
            return light
    return settings["model"]


class Brain:
    def __init__(self, settings: dict, cloud: dict | None = None):
        import providers

        self.settings = settings
        self.cloud = cloud if cloud is not None else providers.active_cloud(settings)
        self.local = "" if self.cloud else local_model(settings)
        # True while a task runs, so the model stays loaded between its steps.
        self.hold = False
        self._caps: dict[str, list] = {}
        self._forced: dict[str, bool] = {}

    @property
    def name(self) -> str:
        return self.cloud["model"] if self.cloud else self.local

    def _keep_alive(self, images: bool, model: str = "") -> str:
        """Low RAM: the model leaves memory when TUF is done with it; a separate vision model leaves at once."""
        if images and model != self.local:
            return "0"
        minutes = max(0, int(self.settings.get("keep_model_minutes", 0)))
        if minutes:
            return f"{minutes}m"
        return "3m" if self.hold else "0"

    # ----- local -----
    def capabilities(self, model: str) -> list:
        if model not in self._caps:
            try:
                info = ollama_request("/api/show", {"model": model}, timeout=20)
            except InferenceError as exc:
                if "404" in str(exc):
                    raise InferenceError(f"The model {model} isn't installed. Run: ollama pull {model}") from exc
                raise
            self._caps[model] = info.get("capabilities") or ["completion", "tools"]
            # Thinking-only models (e.g. Qwen3-4B-Thinking-2507) open <think> in their prompt
            # template and always reason; Ollama must be told so it can separate the reasoning.
            template = info.get("template") or ""
            self._forced[model] = "assistant\n<think>" in template
        return self._caps[model]

    def _local(self, model: str, messages: list, tools: list | None, images_ok: bool = False) -> Reply:
        caps = self.capabilities(model)
        if tools and "tools" not in caps:
            raise InferenceError(f"{model} can't use tools. Set \"model\" to qwen3:4b in settings.json.")
        payload = {
            "model": model,
            "messages": to_ollama(messages),
            "stream": False,
            "keep_alive": self._keep_alive(images_ok, model),
            # use_mmap off: otherwise Windows counts the whole model file as used RAM, even
            # when the model runs entirely on the graphics card.
            "options": {"num_ctx": int(self.settings["num_ctx"]), "num_predict": 1536, "temperature": 0.2,
                        "use_mmap": False},
        }
        if "thinking" in caps:
            payload["think"] = self._forced.get(model, False) or (bool(self.settings.get("think")) and not images_ok)
            if payload["think"]:
                # Thinking-only models reason at length; hybrid ones need less, which also keeps
                # prompt + reply inside the context window.
                payload["options"]["num_predict"] = 4096 if self._forced.get(model) else 2048
                # Thinking needs the model's own sampling settings: a low temperature makes thinking
                # models repeat themselves until they run out of room.
                del payload["options"]["temperature"]
        if tools:
            payload["tools"] = tools
        body = ollama_request("/api/chat", payload)
        msg = body.get("message") or {}
        content = msg.get("content") or ""
        calls = []
        for tc in msg.get("tool_calls") or []:
            fn = tc.get("function") or {}
            if isinstance(fn.get("name"), str):
                calls.append({"id": _call_id(), "name": fn["name"], "arguments": _arguments(fn.get("arguments"))})
        if not calls:
            calls = parse_text_tool_calls(content)
            if calls and not TEXT_TOOL_CALL.search(content):
                content = ""  # the whole reply was a tool call written as plain JSON
        text = clean_text(content)
        if not calls and not text:
            if payload.get("think") and not self._forced.get(model):
                # Some models put the whole answer in their thinking; ask again without thinking.
                retry = dict(payload, think=False, options=dict(payload["options"], num_predict=1536, temperature=0.2))
                body = ollama_request("/api/chat", retry)
                msg = body.get("message") or {}
                content = msg.get("content") or ""
                for tc in msg.get("tool_calls") or []:
                    fn = tc.get("function") or {}
                    if isinstance(fn.get("name"), str):
                        calls.append({"id": _call_id(), "name": fn["name"], "arguments": _arguments(fn.get("arguments"))})
                if not calls:
                    calls = parse_text_tool_calls(content)
                    if calls and not TEXT_TOOL_CALL.search(content):
                        content = ""
                text = clean_text(content)
        if not calls and not text:
            if body.get("done_reason") == "length":
                raise InferenceError("The model used up its reply length. Try a shorter request.")
            raise InferenceError("The model returned an empty answer.")
        return Reply(text, calls, body.get("model", model))

    # ----- cloud (OpenAI-compatible services from the dashboard's API keys page) -----
    def _cloud(self, messages: list, tools: list | None) -> Reply:
        import providers

        payload = {"model": self.cloud["model"], "messages": to_openai(messages), "temperature": 0.2}
        if tools:
            payload["tools"] = tools
        try:
            body = providers.call(self.cloud, "/chat/completions", payload)
        except providers.ProviderError as exc:
            raise InferenceError(str(exc)) from exc
        try:
            msg = body["choices"][0]["message"]
        except (KeyError, IndexError, TypeError) as exc:
            raise InferenceError("The cloud model returned an invalid response.") from exc
        calls = [
            {"id": tc.get("id") or _call_id(), "name": tc["function"]["name"], "arguments": _arguments(tc["function"].get("arguments"))}
            for tc in msg.get("tool_calls") or [] if isinstance(tc.get("function", {}).get("name"), str)
        ]
        text = clean_text(msg.get("content") or "")
        if not calls and not text:
            raise InferenceError("The cloud model returned an empty answer.")
        return Reply(text, calls, self.cloud["model"])

    # ----- public -----
    def chat(self, messages: list, tools: list | None = None) -> Reply:
        if self.cloud:
            return self._cloud(messages, tools)
        return self._local(self.local, messages, tools)

    def vision_model(self) -> str | None:
        preferred = (self.settings.get("vision_model") or "").strip()
        if preferred:
            return preferred
        # A main model that can see (like qwen3.5) looks at the screen itself: no second model to load.
        if self.local:
            try:
                if "vision" in self.capabilities(self.local):
                    return self.local
            except InferenceError:
                pass
        try:
            names = [m["name"] for m in ollama_request("/api/tags", timeout=10).get("models", [])]
        except (InferenceError, KeyError, TypeError):
            return None
        names.sort(key=lambda n: ("vl" not in n.lower(), n))
        for name in names:
            try:
                if "vision" in self.capabilities(name):
                    return name
            except InferenceError:
                continue
        return None

    def look(self, prompt: str, png_b64: str) -> str:
        """Images always go to the local vision model, never to the cloud."""
        model = self.vision_model()
        if not model:
            raise InferenceError("No vision model is installed. Run: ollama pull qwen3-vl:4b")
        reply = self._local(model, [{"role": "user", "content": prompt, "images": [png_b64]}], None, images_ok=True)
        return reply.text


def unload_models(only=None) -> list:
    """Frees the memory Ollama is using right now (only the named models, if given).
    Models load again by themselves when needed."""
    freed = []
    try:
        loaded = ollama_request("/api/ps", timeout=5).get("models") or []
    except InferenceError:
        return freed
    wanted = None if only is None else {n for n in only if n} | {f"{n}:latest" for n in only if n}
    for model in loaded:
        name = model.get("name") or model.get("model")
        if not name or (wanted is not None and name not in wanted):
            continue
        try:
            ollama_request("/api/generate", {"model": name, "keep_alive": 0}, timeout=60)
            freed.append(f"{name} ({(model.get('size') or 0) / 2**30:.1f} GB)")
        except InferenceError:
            continue
    return freed


def ask_local(prompt: str) -> dict:
    from config import load_settings

    if not 1 <= len(prompt.strip()) <= 8000:
        raise ValueError("Use a prompt between 1 and 8000 characters.")
    settings = dict(load_settings(), provider="ollama")
    ensure_ollama()
    reply = Brain(settings).chat([{"role": "user", "content": prompt}])
    return {"model": reply.model, "answer": reply.text}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Test inference directly against local Ollama.")
    parser.add_argument("prompt", nargs="?", default="What is 7 times 6? Reply with just the number.")
    try:
        print(json.dumps(ask_local(parser.parse_args().prompt), ensure_ascii=True))
    except (InferenceError, ValueError) as exc:
        parser.exit(1, f"{exc}\n")
