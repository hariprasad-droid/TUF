"""Cloud AI services and their API keys.

Keys live in %LOCALAPPDATA%\\TUF\\private\\keys.json (readable only by you and SYSTEM).
Each service holds up to two keys; key 2 is tried automatically when key 1 fails.
The dashboard only ever receives masked keys (last four characters).
"""

import json
import os
import tempfile
import urllib.error
import urllib.request

from config import PRIVATE

KEYS_FILE = PRIVATE / "keys.json"

# All of these speak the OpenAI-compatible chat/completions API.
# Ollama Cloud runs the big Ollama models (gpt-oss:120b, qwen3-coder, deepseek...) on ollama.com.
CATALOG = [
    {"id": "ollama_cloud", "name": "Ollama Cloud", "base_url": "https://ollama.com/v1", "signup": "https://ollama.com/settings/keys",
     "model": "gpt-oss:120b"},
    {"id": "openrouter", "name": "OpenRouter", "base_url": "https://openrouter.ai/api/v1", "signup": "https://openrouter.ai/keys"},
    {"id": "nvidia", "name": "NVIDIA NIM", "base_url": "https://integrate.api.nvidia.com/v1", "signup": "https://build.nvidia.com"},
    {"id": "kimi", "name": "Kimi (Moonshot)", "base_url": "https://api.moonshot.ai/v1", "signup": "https://platform.moonshot.ai"},
    {"id": "openai", "name": "OpenAI", "base_url": "https://api.openai.com/v1", "signup": "https://platform.openai.com/api-keys"},
    {"id": "gemini", "name": "Google Gemini", "base_url": "https://generativelanguage.googleapis.com/v1beta/openai", "signup": "https://aistudio.google.com/apikey"},
    {"id": "groq", "name": "Groq", "base_url": "https://api.groq.com/openai/v1", "signup": "https://console.groq.com/keys"},
    {"id": "deepseek", "name": "DeepSeek", "base_url": "https://api.deepseek.com/v1", "signup": "https://platform.deepseek.com/api_keys"},
    {"id": "mistral", "name": "Mistral", "base_url": "https://api.mistral.ai/v1", "signup": "https://console.mistral.ai/api-keys"},
    {"id": "together", "name": "Together AI", "base_url": "https://api.together.xyz/v1", "signup": "https://api.together.ai/settings/api-keys"},
    {"id": "anthropic", "name": "Anthropic (Claude)", "base_url": "https://api.anthropic.com/v1", "signup": "https://console.anthropic.com/settings/keys"},
    {"id": "custom", "name": "Custom (OpenAI-compatible)", "base_url": "", "signup": ""},
]
BY_ID = {p["id"]: p for p in CATALOG}


class ProviderError(RuntimeError):
    pass


def _load() -> dict:
    try:
        data = json.loads(KEYS_FILE.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _store(data: dict) -> None:
    PRIVATE.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile("w", dir=PRIVATE, delete=False, encoding="utf-8") as fp:
        json.dump(data, fp, indent=1)
        tmp = fp.name
    os.replace(tmp, KEYS_FILE)


def mask(key: str) -> str:
    return ("••••" + key[-4:]) if key else ""


def entry(provider_id: str) -> dict:
    if provider_id not in BY_ID:
        raise ProviderError("Unknown service.")
    saved = _load().get(provider_id) or {}
    base_url = saved.get("base_url", "") if provider_id == "custom" else BY_ID[provider_id]["base_url"]
    return {"id": provider_id, "name": BY_ID[provider_id]["name"], "base_url": base_url,
            "keys": [k for k in (saved.get("key1", ""), saved.get("key2", "")) if k],
            "key1": saved.get("key1", ""), "key2": saved.get("key2", ""),
            "model": saved.get("model") or BY_ID[provider_id].get("model", "")}


def listing(active: str) -> list:
    out = []
    for p in CATALOG:
        e = entry(p["id"])
        out.append({"id": p["id"], "name": p["name"], "base_url": e["base_url"], "signup": p["signup"],
                    "key1": mask(e["key1"]), "key2": mask(e["key2"]), "model": e["model"],
                    "custom": p["id"] == "custom", "active": p["id"] == active})
    return out


def save(provider_id: str, key1: str = "", key2: str = "", model: str | None = None, base_url: str | None = None,
         clear1: bool = False, clear2: bool = False) -> None:
    if provider_id not in BY_ID:
        raise ProviderError("Unknown service.")
    data = _load()
    item = dict(data.get(provider_id) or {})
    for slot, value, clear in (("key1", key1, clear1), ("key2", key2, clear2)):
        value = (value or "").strip()
        if clear:
            item.pop(slot, None)
        elif value:
            if len(value) > 500 or any(c.isspace() for c in value):
                raise ProviderError("That doesn't look like an API key (no spaces, up to 500 characters).")
            item[slot] = value
    if model is not None:
        item["model"] = model.strip()[:200]
    if provider_id == "custom" and base_url is not None:
        url = base_url.strip().rstrip("/")
        if url and not url.lower().startswith(("https://", "http://127.0.0.1", "http://localhost")):
            raise ProviderError("The base URL must start with https://")
        item["base_url"] = url
    data[provider_id] = item
    _store(data)


def active_cloud(settings: dict) -> dict | None:
    """The cloud service settings.json points at, if it has a key, a model and a URL."""
    provider_id = settings.get("provider", "ollama")
    if provider_id not in BY_ID:
        return None
    e = entry(provider_id)
    if not e["keys"] or not e["model"] or not e["base_url"]:
        return None
    return e


def _request(e: dict, key: str, path: str, payload: dict | None, timeout: float) -> dict:
    headers = {"Authorization": "Bearer " + key, "Content-Type": "application/json"}
    if e["id"] == "anthropic":
        headers.update({"x-api-key": key, "anthropic-version": "2023-06-01"})
    if e["id"] == "openrouter":
        headers.update({"HTTP-Referer": "https://localhost/tuf", "X-Title": "TUF"})
    data = json.dumps(payload).encode() if payload is not None else None
    request = urllib.request.Request(e["base_url"] + path, data, headers=headers, method="POST" if data else "GET")
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.load(response)


def call(e: dict, path: str, payload: dict | None = None, timeout: float = 180) -> dict:
    """Tries key 1, then key 2 when key 1 is rejected, rate-limited or the service errors."""
    if not e["keys"]:
        raise ProviderError(f"Add an API key for {e['name']} in the dashboard.")
    last = ""
    for number, key in enumerate(e["keys"], 1):
        try:
            return _request(e, key, path, payload, timeout)
        except urllib.error.HTTPError as exc:
            last = f"{e['name']} rejected key {number} (HTTP {exc.code})"
            if exc.code not in (401, 402, 403, 429) and exc.code < 500:
                break
        except (OSError, ValueError) as exc:
            last = f"{e['name']} is unreachable ({exc.__class__.__name__})"
    raise ProviderError(last + ".")


def models(provider_id: str) -> list:
    e = entry(provider_id)
    if not e["base_url"]:
        raise ProviderError("Enter the base URL first.")
    if provider_id == "ollama_cloud":
        # ollama.com lists its models on the native API; it also checks the key.
        body = call(dict(e, base_url=e["base_url"].removesuffix("/v1")), "/api/tags", None, timeout=30)
    else:
        body = call(e, "/models", None, timeout=30)
    items = body.get("data") or body.get("models") or []
    names = []
    for item in items:
        name = item.get("id") or item.get("name") if isinstance(item, dict) else item
        if isinstance(name, str):
            names.append(name.removeprefix("models/"))
    return sorted(set(names))[:400]


def test(provider_id: str) -> str:
    e = entry(provider_id)
    if not e["model"]:
        raise ProviderError("Choose a model first (List models helps).")
    body = call(e, "/chat/completions", {"model": e["model"], "max_tokens": 20,
                                          "messages": [{"role": "user", "content": "Reply with just: OK"}]}, timeout=60)
    try:
        text = body["choices"][0]["message"].get("content") or ""
    except (KeyError, IndexError, TypeError):
        text = ""
    return f"{e['name']} answered: {text.strip()[:60] or '(empty reply)'}"
