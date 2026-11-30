"""HTTP tests for the agent API with temporary credentials and a simulated desktop (Windows venv)."""

import concurrent.futures
import importlib
import json
import os
os.environ["TUF_NO_WARMUP"] = "1"
import socket
import sys
import tempfile
import threading
import time
import unittest
from http.client import HTTPConnection
from pathlib import Path
from subprocess import CompletedProcess
from unittest.mock import patch

TMP = tempfile.TemporaryDirectory()
os.environ.setdefault("TUF_DATA", TMP.name)
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

try:
    import fastapi  # noqa: F401
    import psutil  # noqa: F401
    import uvicorn
except ImportError:  # only runs inside the TUF virtual environment
    uvicorn = None

import config  # noqa: E402


@unittest.skipIf(uvicorn is None, "needs the TUF virtual environment")
class ApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        data = Path(tempfile.mkdtemp(dir=TMP.name))
        cls.agent_key, cls.human_key = "a" * 64, "b" * 64
        (data / "agent.env").write_text("TUF_TOKEN=" + cls.agent_key)
        (data / "approver.env").write_text("TUF_APPROVER_TOKEN=" + cls.human_key)
        with patch.multiple(config, AGENT_KEY=data / "agent.env", APPROVER_KEY=data / "approver.env", AUDIT=data / "audit.jsonl"):
            cls.agent = importlib.import_module("agent")
        cls.audit_path = data / "audit.jsonl"
        sock = socket.socket()
        sock.bind(("127.0.0.1", 0))
        cls.port = sock.getsockname()[1]
        cls.server = uvicorn.Server(uvicorn.Config(cls.agent.app, access_log=False, log_level="error"))
        thread = threading.Thread(target=cls.server.run, kwargs={"sockets": [sock]}, daemon=True)
        thread.start()

        def shutdown():
            cls.server.should_exit = True
            thread.join(timeout=5)
            sock.close()
        cls.addClassCleanup(shutdown)
        deadline = time.monotonic() + 10
        while not cls.server.started:
            if time.monotonic() > deadline:
                raise RuntimeError("Test server startup timed out")
            time.sleep(0.02)

    def setUp(self):
        self.agent.pending.clear()
        self.agent.stopped = False
        self.agent_auth = {"X-Tuf-Token": self.agent_key}
        self.human_auth = {"X-Tuf-Approver": self.human_key}
        self.bound_execute = self.agent.execute
        guard = patch.object(self.agent, "execute", return_value={"simulated": True})
        self.desktop = guard.start()
        self.addCleanup(guard.stop)

    def request(self, path, auth=None, body=None):
        conn = HTTPConnection("127.0.0.1", self.port, timeout=5)
        try:
            headers = {"Content-Type": "application/json", **(auth or {})}
            conn.request("GET" if body is None else "POST", path, None if body is None else json.dumps(body), headers)
            response = conn.getresponse()
            return response.status, json.load(response)
        finally:
            conn.close()

    def propose(self, action=None):
        status, body = self.request("/propose", self.agent_auth, action or {"name": "screenshot"})
        self.assertEqual(status, 200)
        return {"ticket": body["ticket"]}

    def test_status_auth_and_live_percentages(self):
        self.assertEqual(self.request("/status")[0], 401)
        code, sample = self.request("/status", self.agent_auth)
        self.assertEqual(code, 200)
        for name in ("cpu", "ram"):
            self.assertTrue(0 <= sample[name] <= 100)

    def test_task_routes_need_the_agent_key_and_report_activity(self):
        self.assertEqual(self.request("/task", None, {"prompt": "hi"})[0], 401)
        self.assertEqual(self.request("/task", self.human_auth, {"prompt": "hi"})[0], 401)
        with patch.object(self.agent.orchestrator, "run", return_value={"answer": "hello", "model": "m", "steps": 0}):
            code, body = self.request("/task", self.agent_auth, {"prompt": "hi"})
        self.assertEqual((code, body["answer"]), (200, "hello"))
        self.assertEqual(self.request("/task", self.agent_auth, {"prompt": "hi", "extra": 1})[0], 422)
        code, body = self.request("/activity", self.agent_auth)
        self.assertEqual((code, body["busy"]), (200, False))

    def test_dashboard_routes(self):
        self.assertEqual(self.request("/dashboard")[0], 401)
        with patch.object(self.agent, "local_models", return_value=(False, [])), \
             patch.object(self.agent, "gpu_info", return_value=None):
            code, body = self.request("/dashboard", self.agent_auth)
        self.assertEqual(code, 200)
        self.assertTrue(0 <= body["system"]["cpu"] <= 100)
        self.assertEqual(body["brain"]["provider"], "ollama")
        code, body = self.request("/history", self.agent_auth)
        self.assertEqual((code, type(body["messages"]), type(body["actions"])), (200, list, list))

    def test_api_keys_and_settings_from_the_dashboard(self):
        save = {"id": "openrouter", "key1": "sk-or-test-9999", "model": "m/x"}
        self.assertEqual(self.request("/providers/save", None, save)[0], 401)
        code, body = self.request("/providers/save", self.agent_auth, save)
        self.assertEqual((code, body["ok"]), (200, True))
        with patch.object(self.agent, "local_models", return_value=(True, ["qwen3:4b"])):
            code, listing = self.request("/providers", self.agent_auth)
        row = next(p for p in listing["providers"] if p["id"] == "openrouter")
        self.assertEqual(row["key1"], "••••9999")
        self.assertNotIn("sk-or-test", json.dumps(listing))
        self.assertTrue(self.request("/providers/use", self.agent_auth, {"id": "openrouter"})[1]["ok"])
        self.assertFalse(self.request("/providers/use", self.agent_auth, {"id": "groq"})[1]["ok"])
        self.assertTrue(self.request("/providers/use", self.agent_auth, {"id": "ollama"})[1]["ok"])
        self.assertEqual(self.request("/settings", self.agent_auth, {"approval": "trusted", "max_steps": 12})[0], 200)
        code, settings = self.request("/settings", self.agent_auth)
        self.assertEqual((settings["approval"], settings["max_steps"], settings["provider"]), ("trusted", 12, "ollama"))
        self.assertEqual(self.request("/settings", self.agent_auth, {"approval": "never"})[0], 422)
        self.request("/settings", self.agent_auth, {"approval": "ask", "max_steps": 20})

    def test_free_memory(self):
        self.assertEqual(self.request("/free", None, {})[0], 401)
        with patch.object(self.agent.orchestrator, "free_memory", return_value=["unloaded AI model qwen3:4b (2.6 GB)"]):
            code, body = self.request("/free", self.agent_auth, {})
        self.assertEqual((code, body["ok"]), (200, True))
        self.assertIn("qwen3:4b", body["message"])
        self.assertEqual(self.request("/settings", self.agent_auth, {"keep_model_minutes": 61})[0], 422)
        self.assertEqual(self.request("/settings", self.agent_auth, {"keep_model_minutes": 0})[0], 200)
        self.request("/settings", self.agent_auth, {"keep_model_minutes": 2})

    def test_allowlist_and_separate_authority(self):
        for action in ({"name": "open_app", "target": "cmd"}, {"name": "screenshot", "target": "extra"}):
            self.assertEqual(self.request("/propose", self.agent_auth, action)[0], 403)
        ticket = self.propose()
        self.assertEqual(self.request("/pending", self.agent_auth)[0], 401)
        self.assertEqual(self.request("/approve", self.agent_auth, ticket)[0], 401)
        self.assertEqual(self.request("/approve", {"X-Tuf-Approver": self.agent_key}, ticket)[0], 401)
        self.assertEqual(self.request("/approve", self.human_auth, {**ticket, "target": "explorer"})[0], 422)
        self.assertEqual(self.request("/reject", self.human_auth, ticket)[0], 200)
        self.assertEqual(self.request("/approve", self.human_auth, ticket)[0], 400)
        self.desktop.assert_not_called()

    def test_one_execution_even_under_concurrent_approval(self):
        action = {"name": "open_app", "target": "calculator"}
        ticket = self.propose(action)
        with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
            codes = list(pool.map(lambda _: self.request("/approve", self.human_auth, ticket)[0], range(6)))
        self.assertEqual(sorted(codes), [200, 400, 400, 400, 400, 400])
        self.desktop.assert_called_once_with(self.agent.Action(**action))
        audit = self.audit_path.read_text()
        self.assertNotIn(ticket["ticket"], audit)
        self.assertNotIn(self.human_key, audit)

    def test_execution_uses_fixed_programs(self):
        with patch.object(self.agent.subprocess, "Popen") as launch:
            self.bound_execute(self.agent.Action(name="open_app", target="notepad"))
            self.assertEqual(launch.call_args.args[0], [str(self.agent.WINDOWS / "System32" / "notepad.exe")])
            self.assertIs(launch.call_args.kwargs["shell"], False)
        with patch.object(self.agent.subprocess, "run", return_value=CompletedProcess([], 0, b"png")):
            result = self.bound_execute(self.agent.Action(name="screenshot"))
            self.assertEqual((result.body, result.media_type), (b"png", "image/png"))

    def test_expiry_stop_and_failed_execution_consume_ticket(self):
        with patch.object(self.agent, "TTL", -1):
            expired = self.propose()
        self.assertEqual(self.request("/approve", self.human_auth, expired)[0], 400)
        failed = self.propose()
        self.desktop.side_effect = OSError("simulated desktop failure")
        self.assertEqual(self.request("/approve", self.human_auth, failed)[0], 503)
        self.assertEqual(self.request("/approve", self.human_auth, failed)[0], 400)
        cancelled = self.propose()
        self.assertEqual(self.request("/stop", self.human_auth, {})[0], 200)
        self.assertEqual(self.request("/approve", self.human_auth, cancelled)[0], 400)
        self.assertEqual(self.request("/propose", self.agent_auth, {"name": "screenshot"})[0], 409)


class WarmUpTests(unittest.TestCase):
    def test_model_is_warmed_once_then_unloaded(self):
        import agent

        class FakeBrain:
            def __init__(self, settings):
                self.cloud, self.local = None, "qwen3.5:2b-q4_K_M"

        sent = []
        with patch("agent.time.sleep"), patch("agent.Brain", FakeBrain), patch("agent.ensure_ollama", return_value=True), \
                patch("agent.ollama_request", side_effect=lambda path, payload=None, timeout=0: sent.append((path, payload)) or {}):
            agent.warm_up(0)
            agent.orchestrator.busy = True
            try:
                agent.warm_up(0)          # a task is running: it loads the model itself
            finally:
                agent.orchestrator.busy = False
        self.assertEqual(len(sent), 1)
        path, payload = sent[0]
        self.assertEqual((path, payload["model"], payload["keep_alive"], payload["options"]["num_predict"]),
                         ("/api/chat", "qwen3.5:2b-q4_K_M", "0", 1))


if __name__ == "__main__":
    unittest.main()
