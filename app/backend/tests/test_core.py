"""Task loop, model adapters and tool checks with a simulated desktop and model.

Run from the backend folder:  python -m unittest discover -s tests
"""

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

TMP = tempfile.TemporaryDirectory()
os.environ["TUF_DATA"] = TMP.name
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import brain  # noqa: E402
import config  # noqa: E402
import desktop  # noqa: E402
import providers  # noqa: E402
import tools  # noqa: E402
from brain import InferenceError, Reply  # noqa: E402
from orchestrator import Busy, Orchestrator  # noqa: E402


class FakeBrain:
    name = "fake-model"

    def __init__(self, replies):
        self.replies = list(replies)
        self.seen = []

    def chat(self, messages, schemas):
        self.seen.append([dict(m) for m in messages])
        item = self.replies.pop(0)
        if isinstance(item, Exception):
            raise item
        return item

    def look(self, prompt, png):
        return '{"x": 500, "y": 250}'


def call(name, **arguments):
    return {"id": "call_" + name, "name": name, "arguments": arguments}


class FakeTools:
    """Three tools, one per risk level, that record what ran."""

    def __init__(self):
        self.ran = []
        self.apps = None
        self.brain = None

    def schemas(self):
        return []

    def get(self, name):
        risks = {"look": "read", "open": "act", "wipe": "high", "peek": "screen"}
        if name == "bad":
            return tools.Tool("bad", "", {}, [], "act", lambda a: (_ for _ in ()).throw(tools.ToolError("nope")))
        if name not in risks:
            return None
        return tools.Tool(name, "", {}, [], risks[name], lambda a, n=name: (f"do {n}", lambda: self.ran.append(n) or f"{n} ok"))


class OrchestratorTests(unittest.TestCase):
    def make(self, replies, decisions=("yes",), settings=None):
        self.brain = FakeBrain(replies)
        self.tools = FakeTools()
        self.asked = []
        answers = list(decisions)

        def approver(summary, risk):
            self.asked.append((summary, risk))
            return answers.pop(0) if answers else "yes"

        self.events = []
        orch = Orchestrator(approver=approver, audit=lambda e, **f: self.events.append(e),
                            brain_factory=lambda s: self.brain, toolbox_factory=lambda b, s: self.tools,
                            kill_switch=lambda: False)
        orch.history = []
        patcher = patch("orchestrator.load_settings", return_value=dict(config.DEFAULTS, **(settings or {})))
        patcher.start()
        self.addCleanup(patcher.stop)
        return orch

    def test_read_tools_run_without_asking_and_actions_ask(self):
        orch = self.make([Reply("", [call("look")]), Reply("", [call("open")]), Reply("All done.")])
        result = orch.run("open something")
        self.assertEqual(result["answer"], "All done.")
        self.assertEqual(self.tools.ran, ["look", "open"])
        self.assertEqual(self.asked, [("do open", "act")])
        tool_messages = [m for m in self.brain.seen[-1] if m["role"] == "tool"]
        self.assertEqual([m["content"] for m in tool_messages], ["look ok", "open ok"])

    def test_declined_action_never_runs(self):
        orch = self.make([Reply("", [call("wipe")]), Reply("Okay, I left it.")], decisions=["no"])
        self.assertEqual(orch.run("delete it")["answer"], "Okay, I left it.")
        self.assertEqual(self.tools.ran, [])
        last = [m for m in self.brain.seen[-1] if m["role"] == "tool"][-1]
        self.assertIn("declined", last["content"])

    def test_cancel_in_popup_stops_the_task(self):
        orch = self.make([Reply("", [call("open"), call("open")])], decisions=["cancel"])
        self.assertEqual(orch.run("go")["answer"], "Stopped.")
        self.assertEqual(self.tools.ran, [])
        self.assertFalse(orch.busy)

    def test_trusted_mode_still_asks_for_high_risk_and_screen(self):
        orch = self.make([Reply("", [call("open"), call("wipe"), call("peek")]), Reply("ok")],
                         decisions=["yes", "yes"], settings={"approval": "trusted"})
        orch.run("x")
        self.assertEqual([r for _, r in self.asked], ["high", "screen"])
        self.assertEqual(self.tools.ran, ["open", "wipe", "peek"])

    def test_full_access_asks_only_for_irreversible_actions(self):
        orch = self.make([Reply("ok")], settings={"approval": "full"})
        full = dict(config.DEFAULTS, approval="full")
        ask = orch.needs_approval
        self.assertFalse(ask("act", full, "open_app"))
        self.assertFalse(ask("high", full, "write_text_file", {"mode": "create"}))
        self.assertFalse(ask("high", full, "move_path"))
        self.assertFalse(ask("high", full, "run_command", {"command": "Get-Process | Sort-Object WS | Select -Last 5"}))
        self.assertTrue(ask("high", full, "delete_path", {"path": "x"}))
        self.assertTrue(ask("high", full, "power", {"action": "restart"}))
        self.assertTrue(ask("high", full, "write_text_file", {"mode": "overwrite"}))
        for command in ("Remove-Item C:\\x -Recurse", "del notes.txt", "Stop-Computer", "shutdown /s /t 0", "rm -r x", "Format-Volume D"):
            self.assertTrue(ask("high", full, "run_command", {"command": command}), command)
        orch.web_seen = True       # after reading a web page, PowerShell asks again
        self.assertTrue(ask("high", full, "run_command", {"command": "Get-Date"}))
        trusted = dict(full, approval="trusted")
        self.assertTrue(ask("high", trusted, "run_command", {"command": "Get-Date"}))
        self.assertFalse(ask("act", trusted, "open_app"))
        self.assertTrue(ask("act", dict(full, approval="ask"), "open_app"))

    def test_full_access_runs_without_popups(self):
        orch = self.make([Reply("", [call("open"), call("wipe")]), Reply("ok")], settings={"approval": "full"})
        orch.run("x")
        self.assertEqual(self.asked, [])
        self.assertEqual(self.tools.ran, ["open", "wipe"])

    def test_screen_capture_can_skip_asking(self):
        orch = self.make([Reply("", [call("peek")]), Reply("ok")], settings={"ask_before_screen": False})
        orch.run("x")
        self.assertEqual(self.asked, [])

    def test_unknown_tool_and_bad_arguments_go_back_to_the_model(self):
        orch = self.make([Reply("", [call("nope"), call("bad")]), Reply("sorry")])
        orch.run("x")
        results = [m["content"] for m in self.brain.seen[-1] if m["role"] == "tool"]
        self.assertIn("no tool named nope", results[0])
        self.assertEqual(results[1], "Error: nope")

    def test_too_many_calls_in_one_turn_are_skipped(self):
        orch = self.make([Reply("", [call("look")] * 6), Reply("ok")])
        orch.run("x")
        self.assertEqual(len(self.tools.ran), 4)
        results = [m["content"] for m in self.brain.seen[-1] if m["role"] == "tool"]
        self.assertEqual(len(results), 6)  # every call gets a reply (needed by OpenAI-style APIs)

    def test_step_limit(self):
        orch = self.make([Reply("", [call("look")])] * 3, settings={"max_steps": 3})
        self.assertIn("step limit", orch.run("x")["answer"])

    def test_model_errors_become_an_answer(self):
        orch = self.make([InferenceError("Ollama is not running")])
        self.assertIn("Ollama is not running", orch.run("x")["answer"])

    def test_one_task_at_a_time(self):
        orch = self.make([Reply("ok")])
        orch.lock.acquire()
        with self.assertRaises(Busy):
            orch.run("x")
        orch.lock.release()

    def test_kill_switch_stops_before_the_next_step(self):
        orch = self.make([Reply("", [call("open")]), Reply("never")])
        orch.kill_switch = lambda: True
        original = orch.approver

        def slow_approver(summary, risk):
            import time
            time.sleep(0.3)
            return original(summary, risk)

        orch.approver = slow_approver
        self.assertEqual(orch.run("x")["answer"], "Stopped.")
        self.assertEqual(self.tools.ran, [])

    def test_answer_without_tools_is_sent_back_once(self):
        orch = self.make([Reply("I copied it to your clipboard."), Reply("", [call("open")]), Reply("Done for real.")])
        result = orch.run("put hello on my clipboard")
        self.assertEqual((result["answer"], result["steps"]), ("Done for real.", 1))
        self.assertIn("Instruction from TUF", self.brain.seen[1][-1]["content"])
        self.assertEqual(self.tools.ran, ["open"])
        orch = self.make([Reply("Question 1: what does a LEFT JOIN return?"), Reply("Please answer the question I asked.")])
        self.assertEqual(orch.run("quiz me on sql joins")["answer"], "Question 1: what does a LEFT JOIN return?")
        orch = self.make([Reply("I checked: your battery is at 70%."), Reply("", [call("open")]), Reply("Battery: 64%.")])
        self.assertEqual(orch.run("how is my laptop doing")["answer"], "Battery: 64%.")     # claimed a fact it never checked
        for prompt, first in (("hi", "Hello! How can I help?"), ("which file do you mean", "Which folder should I look in?"),
                              ("Explain what a primary key is in two sentences.", "A primary key uniquely identifies each row."),
                              ("Quiz me on SQL joins", "Question: what does an INNER JOIN return?")):
            orch = self.make([Reply(first)])
            self.assertEqual(orch.run(prompt)["answer"], first)   # greetings and questions back aren't nudged

    def test_finished_work_is_reported_when_the_last_reply_fails(self):
        orch = self.make([Reply("", [call("open"), call("wipe")])])
        original = self.brain.chat

        def chat(messages, tools=None):
            if len(self.brain.seen) >= 1:
                raise brain.InferenceError("The model used up its reply length.")
            return original(messages, tools)

        self.brain.chat = chat
        answer = orch.run("play a song")["answer"]
        self.assertTrue(answer.startswith("Done: "), answer)
        self.assertIn("used up its reply length", answer)
        orch = self.make([])
        self.brain.chat = lambda *a, **k: (_ for _ in ()).throw(brain.InferenceError("Ollama isn't running"))
        self.assertEqual(orch.run("hi")["answer"], "I couldn't reach the AI model: Ollama isn't running")

    def test_local_model_leaves_memory_when_the_task_ends(self):
        orch = self.make([Reply("Done.")])
        self.brain.local, self.brain.cloud, self.brain.settings = "qwen3:1.7b", None, dict(config.DEFAULTS)
        with patch("brain.unload_models", return_value=[]) as unload:
            orch.run("hi")
            self.assertTrue(self.brain.hold)
            unload.assert_called_once_with(["qwen3:1.7b"])
        orch = self.make([Reply("Done.")])
        self.brain.local, self.brain.cloud = "qwen3:1.7b", None
        self.brain.settings = dict(config.DEFAULTS, keep_model_minutes=3)
        with patch("brain.unload_models", return_value=[]) as unload:
            orch.run("hi")
            unload.assert_not_called()

    def test_history_is_kept_and_sent_back(self):
        orch = self.make([Reply("first"), Reply("second")])
        orch.run("hi")
        orch.run("thanks")
        roles = [m["role"] for m in self.brain.seen[-1]]
        self.assertEqual(roles, ["system", "user", "assistant", "user"])
        saved = json.loads(config.HISTORY.read_text(encoding="utf-8"))
        self.assertEqual(saved[-1]["content"], "second")


class BrainTests(unittest.TestCase):
    def test_text_tool_calls_and_thinking_are_handled(self):
        text = '<think>plan</think>Sure.<tool_call>{"name": "open_app", "arguments": {"name": "notepad"}}</tool_call>'
        self.assertEqual(brain.clean_text(text), "Sure.")
        calls = brain.parse_text_tool_calls(text)
        self.assertEqual((calls[0]["name"], calls[0]["arguments"]), ("open_app", {"name": "notepad"}))

    def test_tool_calls_written_as_plain_json(self):
        p = brain.parse_text_tool_calls
        self.assertEqual([(c["name"], c["arguments"]) for c in p('{"name": "system_status", "arguments": {"battery": true}}')],
                         [("system_status", {"battery": True})])
        self.assertEqual([c["name"] for c in p('```json\n[{"name": "list_windows", "arguments": {}}, {"name": "open_app", "parameters": {"name": "x"}}]\n```')],
                         ["list_windows", "open_app"])
        for text in ('Your battery is 80%.', '{"name": "Hari", "age": 3}', '{"name": "Hari Prasad", "arguments": {}}',
                     'Here: {"name": "open_app", "arguments": {}}', '{"name": "open_app", "arguments": {}} and more'):
            self.assertEqual(p(text), [], text)

        def fake(path, payload=None, timeout=0):
            if path == "/api/show":
                return {"capabilities": ["completion", "tools"]}
            return {"done": True, "message": {"content": '{"name": "list_windows", "arguments": {}}'}}

        with patch("brain.ollama_request", fake):
            reply = brain.Brain(dict(config.DEFAULTS)).chat([{"role": "user", "content": "x"}], [{"type": "function"}])
        self.assertEqual((reply.text, reply.calls[0]["name"]), ("", "list_windows"))

    def test_empty_thinking_answer_is_asked_again_without_thinking(self):
        sent = []

        def fake(path, payload=None, timeout=0):
            if path == "/api/show":
                return {"capabilities": ["completion", "tools", "thinking"]}
            if payload is None:
                return {"models": []}
            sent.append(payload)
            if payload.get("think"):
                return {"done": True, "message": {"content": "", "thinking": "the answer is 4"}}
            return {"done": True, "message": {"content": "4"}}

        with patch("brain.ollama_request", fake):
            reply = brain.Brain(dict(config.DEFAULTS)).chat([{"role": "user", "content": "2+2"}])
        self.assertEqual(reply.text, "4")
        self.assertEqual([p["think"] for p in sent], [True, False])

    def test_forced_thinking_models(self):
        leaked = 'Okay, the user said "hi". No tools needed.\n</think>\n\nHi there! I\'m TUF.'
        self.assertEqual(brain.clean_text(leaked), "Hi there! I'm TUF.")
        sent = {}

        def fake(path, payload=None, timeout=0):
            sent[path] = payload
            if path == "/api/show":
                return {"capabilities": ["completion", "tools", "thinking"],
                        "template": "...<|im_start|>assistant\n<think>\n{{ end }}"}
            return {"model": "qwen3:4b", "done": True, "message": {"content": "Hello!", "thinking": "plan"}}

        with patch("brain.ollama_request", fake):
            reply = brain.Brain(dict(config.DEFAULTS)).chat([{"role": "user", "content": "hi"}])
        self.assertEqual(reply.text, "Hello!")
        self.assertIs(sent["/api/chat"]["think"], True)
        self.assertEqual(sent["/api/chat"]["options"]["num_predict"], 4096)

    def test_adapters(self):
        messages = [{"role": "user", "content": "hi", "images": ["AAA"]},
                    {"role": "assistant", "content": "", "calls": [{"id": "call_open_app", "name": "open_app", "arguments": {"name": "x"}}]},
                    {"role": "tool", "name": "open_app", "id": "call_open_app", "content": "done"}]
        ollama = brain.to_ollama(messages)
        self.assertEqual(ollama[0]["images"], ["AAA"])
        self.assertEqual(ollama[1]["tool_calls"][0]["function"]["arguments"], {"name": "x"})
        self.assertEqual(ollama[2], {"role": "tool", "content": "done", "tool_name": "open_app"})
        openai = brain.to_openai(messages)
        self.assertEqual(openai[0]["content"][1]["image_url"]["url"], "data:image/png;base64,AAA")
        self.assertEqual(json.loads(openai[1]["tool_calls"][0]["function"]["arguments"]), {"name": "x"})
        self.assertEqual(openai[2]["tool_call_id"], "call_open_app")

    def test_local_chat_reads_structured_tool_calls(self):
        responses = {
            "/api/show": {"capabilities": ["completion", "tools", "thinking"]},
            "/api/chat": {"model": "qwen3:4b", "done": True,
                          "message": {"content": "", "tool_calls": [{"function": {"name": "list_windows", "arguments": {}}}]}},
        }
        sent = {}

        def fake(path, payload=None, timeout=0):
            sent[path] = payload
            return responses[path]

        with patch("brain.ollama_request", fake):
            reply = brain.Brain(dict(config.DEFAULTS)).chat([{"role": "user", "content": "x"}], [{"type": "function"}])
        self.assertEqual(reply.calls[0]["name"], "list_windows")
        self.assertIs(sent["/api/chat"]["think"], True)                 # thinks by default
        self.assertEqual(sent["/api/chat"]["options"]["num_predict"], 2048)
        self.assertEqual(sent["/api/chat"]["tools"], [{"type": "function"}])
        with patch("brain.ollama_request", fake):
            brain.Brain(dict(config.DEFAULTS, think=False)).chat([{"role": "user", "content": "x"}])
        self.assertIs(sent["/api/chat"]["think"], False)

    def setUp(self):
        brain._tags.update(at=-1e9, names=frozenset())

    def test_low_memory_model_settings(self):
        sent = []

        def fake(path, payload=None, timeout=0):
            if path == "/api/show":
                return {"capabilities": ["completion", "tools", "vision"]}
            if path == "/api/tags":
                return {"models": []}
            if path == "/api/ps":
                return {"models": [{"name": "qwen3:4b", "size": 3 * 2**30}, {"name": "other:7b", "size": 2**30}]}
            sent.append((path, payload))
            return {"model": "m", "done": True, "message": {"content": "ok"}}

        with patch("brain.ollama_request", fake):
            b = brain.Brain(dict(config.DEFAULTS, vision_model="v"))
            b.chat([{"role": "user", "content": "x"}])
            b.hold = True
            b.chat([{"role": "user", "content": "x"}])
            b.look("what?", "AAA")
            brain.Brain(dict(config.DEFAULTS, keep_model_minutes=5)).chat([{"role": "user", "content": "x"}])
            self.assertEqual(brain.unload_models(["qwen3:4b"]), ["qwen3:4b (3.0 GB)"])
        self.assertEqual(sent[0][1]["keep_alive"], "0")       # a lone request frees the model at once
        self.assertEqual(sent[1][1]["keep_alive"], "3m")      # stays loaded between the steps of a task
        self.assertEqual(sent[2][1]["keep_alive"], "0")       # vision model leaves memory at once
        self.assertEqual(sent[3][1]["keep_alive"], "5m")      # user asked to keep it for 5 minutes
        self.assertEqual((sent[0][1]["options"]["num_ctx"], sent[0][1]["options"]["use_mmap"]), (16384, False))
        self.assertEqual(sent[4], ("/api/generate", {"model": "qwen3:4b", "keep_alive": 0}))
        self.assertEqual(len(sent), 5)                        # other:7b (not TUF's) stays loaded

    def test_main_model_that_can_see_looks_at_the_screen_itself(self):
        sent = []

        def fake(path, payload=None, timeout=0):
            if path == "/api/tags":
                return {"models": [{"name": "qwen3.5:2b"}, {"name": "qwen3-vl:2b-instruct"}]}
            if path == "/api/show":
                return {"capabilities": ["completion", "tools", "vision", "thinking"]}
            sent.append(payload)
            return {"done": True, "message": {"content": "A button."}}

        with patch("brain.ollama_request", fake):
            b = brain.Brain(dict(config.DEFAULTS, light_model="qwen3.5:2b"))
            b.hold = True
            self.assertEqual(b.look("what?", "AAA"), "A button.")
        self.assertEqual((sent[0]["model"], sent[0]["keep_alive"]), ("qwen3.5:2b", "3m"))

    def test_unknown_models_never_fall_back_to_the_big_model(self):
        def down(path, payload=None, timeout=0):
            raise brain.InferenceError("Ollama isn't running")

        with patch("brain.ollama_request", down):
            self.assertEqual(brain.local_model(config.DEFAULTS), config.DEFAULTS["light_model"])
            self.assertFalse(brain.ensure_ollama(wait=0.1))   # not Windows here: nothing to start

    def test_thinking_uses_the_models_own_temperature(self):
        sent = []

        def fake(path, payload=None, timeout=0):
            if path == "/api/show":
                return {"capabilities": ["completion", "tools", "thinking"]}
            if payload is None:
                return {"models": []}
            sent.append(payload)
            return {"done": True, "message": {"content": "ok"}}

        with patch("brain.ollama_request", fake):
            brain.Brain(dict(config.DEFAULTS)).chat([{"role": "user", "content": "x"}])
            brain.Brain(dict(config.DEFAULTS, think=False)).chat([{"role": "user", "content": "x"}])
        self.assertNotIn("temperature", sent[0]["options"])
        self.assertEqual(sent[1]["options"]["temperature"], 0.2)

    def test_light_model_is_used_once_downloaded(self):
        tags = {"models": [{"name": "qwen3:4b"}]}

        def fake(path, payload=None, timeout=0):
            if path == "/api/tags":
                return tags
            raise AssertionError(path)

        with patch("brain.ollama_request", fake):
            self.assertEqual(brain.local_model(config.DEFAULTS), "qwen3:4b")
            tags["models"].append({"name": "qwen3.5:2b-q4_K_M"})
            brain._tags.update(at=-1e9)
            self.assertEqual(brain.local_model(config.DEFAULTS), "qwen3.5:2b-q4_K_M")
            self.assertEqual(brain.Brain(dict(config.DEFAULTS)).name, "qwen3.5:2b-q4_K_M")
            self.assertEqual(brain.local_model(dict(config.DEFAULTS, low_memory=False)), "qwen3:4b")

    def test_old_memory_hungry_settings_are_migrated(self):
        config.SETTINGS.parent.mkdir(parents=True, exist_ok=True)
        try:
            config.SETTINGS.write_text(json.dumps({"model": "qwen3:4b", "num_ctx": 8192, "keep_model_minutes": 2, "think": False}))
            s = config.load_settings()
            self.assertEqual((s["num_ctx"], s["keep_model_minutes"], s["low_memory"], s["think"]), (16384, 0, True, True))
            config.SETTINGS.write_text(json.dumps({"num_ctx": 4096, "keep_model_minutes": 7, "settings_version": 2}))
            s = config.load_settings()
            self.assertEqual((s["num_ctx"], s["keep_model_minutes"]), (4096, 7))
            config.SETTINGS.write_text(json.dumps({"num_ctx": 8192, "settings_version": 2}))
            self.assertEqual(config.load_settings()["num_ctx"], 8192)   # chosen on purpose after the update
        finally:
            config.SETTINGS.unlink(missing_ok=True)

    def test_empty_local_answer_is_an_error(self):
        def fake(path, payload=None, timeout=0):
            if path == "/api/show":
                return {"capabilities": ["completion", "tools"]}
            return {"done": True, "done_reason": "length", "message": {"content": "<think>long"}}

        with patch("brain.ollama_request", fake), self.assertRaises(InferenceError):
            brain.Brain(dict(config.DEFAULTS)).chat([{"role": "user", "content": "x"}])


class ToolTests(unittest.TestCase):
    def setUp(self):
        self.apps = tools.Apps()
        self.apps.items = [("Notepad", "notepad-id"), ("Google Chrome", "chrome-id"),
                           ("Visual Studio Code", "code-id"), ("Calculator", "calc-id"), ("Settings", "settings-id")]
        self.apps.loaded = 1e18
        self.box = tools.Toolbox(FakeBrain([]), dict(config.DEFAULTS), self.apps)

    def test_every_tool_has_a_valid_schema(self):
        for schema in self.box.schemas():
            fn = schema["function"]
            self.assertTrue(fn["description"])
            self.assertTrue(set(fn["parameters"]["required"]) <= set(fn["parameters"]["properties"]))
        self.assertGreaterEqual(len(self.box.tools), 25)

    def test_app_matching(self):
        self.assertEqual(self.apps.find("chrome")[0][0], "Google Chrome")
        self.assertEqual(self.apps.find("vs code")[0][0], "Visual Studio Code")
        self.assertEqual(self.apps.find("calc")[0][0], "Calculator")
        self.assertEqual(self.apps.find("notepad")[0][0], "Notepad")
        self.assertEqual(self.apps.find("zzzz"), [])

    def test_open_app_summary_names_the_real_app(self):
        summary, _ = self.box.get("open_app").prepare({"name": "chrome"})
        self.assertEqual(summary, "Open Google Chrome")
        with self.assertRaises(tools.ToolError):
            self.box.get("open_app").prepare({"name": "zzzz"})

    def test_credentials_and_system_folders_are_protected(self):
        with self.assertRaises(tools.ToolError):
            self.box.get("read_text_file").prepare({"path": str(config.PRIVATE / "approver.env")})
        with self.assertRaises(tools.ToolError):
            self.box.get("write_text_file").prepare({"path": str(config.APP / "agent.py"), "content": "x"})

    def test_write_create_refuses_to_overwrite(self):
        target = Path(TMP.name) / "notes" / "a.txt"
        summary, run = self.box.get("write_text_file").prepare({"path": str(target), "content": "hello"})
        self.assertIn("Create file", summary)
        run()
        self.assertEqual(target.read_text(encoding="utf-8"), "hello")
        with self.assertRaises(tools.ToolError):
            self.box.get("write_text_file").prepare({"path": str(target), "content": "again"})
        _, run = self.box.get("write_text_file").prepare({"path": str(target), "content": "!", "mode": "append"})
        run()
        self.assertEqual(target.read_text(encoding="utf-8"), "hello!")

    def test_type_text_targets_the_front_app_window(self):
        with patch.object(desktop, "front_app_window", return_value=42), \
             patch.object(desktop, "window_title", return_value="Untitled - Notepad"), \
             patch.object(desktop, "foreground", return_value=42), \
             patch.object(desktop, "type_text") as typed:
            summary, run = self.box.get("type_text").prepare({"text": "hello", "press_enter": True})
            self.assertEqual(summary, "Type into 'Untitled - Notepad': \"hello\" then Enter")
            run()
            typed.assert_called_once_with("hello\n")

    def test_bad_keys_are_rejected_before_asking(self):
        with self.assertRaises(tools.ToolError):
            self.box.get("press_keys").prepare({"keys": "ctrl+banana"})

    def test_parse_point_formats(self):
        self.assertEqual(tools.parse_point('{"x": 10, "y": 20}'), (10.0, 20.0))
        self.assertEqual(tools.parse_point('[{"bbox_2d": [0, 0, 100, 50], "label": "ok"}]'), (50.0, 25.0))
        self.assertEqual(tools.parse_point('{"point_2d": [300, 400]}'), (300.0, 400.0))
        self.assertIsNone(tools.parse_point('{"x": null, "y": null}'))
        self.assertIsNone(tools.parse_point("not here"))

    def test_find_on_screen_scales_to_pixels(self):
        with patch.object(desktop, "screenshot_b64", return_value=("png", (1280, 720), (1921, 1081))):
            _, run = self.box.get("find_on_screen").prepare({"description": "OK button"})
            self.assertIn("(960, 270)", run())

    def test_open_url_only_web(self):
        with self.assertRaises(tools.ToolError):
            self.box.get("open_url").prepare({"url": "file:///C:/Windows"})
        summary, _ = self.box.get("open_url").prepare({"url": "youtube.com"})
        self.assertIn("https://youtube.com", summary)

    def test_scripts_are_not_opened_from_files(self):
        script = Path(TMP.name) / "x.bat"
        script.write_text("echo hi")
        with self.assertRaises(tools.ToolError):
            self.box.get("open_path").prepare({"path": str(script)})

    def test_key_parsing(self):
        self.assertEqual(desktop.parse_combo("ctrl+shift+s"), [0x11, 0x10, 0x53])
        self.assertEqual(desktop.parse_combo("alt+f4"), [0x12, 0x73])
        self.assertEqual(desktop.utf16_units("😀"), [0xD83D, 0xDE00])


class ProviderTests(unittest.TestCase):
    def setUp(self):
        providers.KEYS_FILE.unlink(missing_ok=True)

    def test_keys_are_saved_masked_and_cleared(self):
        providers.save("openrouter", key1="sk-or-v1-abcdef1234", key2="sk-or-v1-zzzz9876", model="some/model")
        row = next(p for p in providers.listing("openrouter") if p["id"] == "openrouter")
        self.assertEqual((row["key1"], row["key2"], row["model"], row["active"]), ("••••1234", "••••9876", "some/model", True))
        self.assertNotIn("abcdef", json.dumps(providers.listing("ollama")))
        providers.save("openrouter", clear1=True)
        self.assertEqual(providers.entry("openrouter")["keys"], ["sk-or-v1-zzzz9876"])
        with self.assertRaises(providers.ProviderError):
            providers.save("openrouter", key1="has space")

    def test_active_cloud_needs_key_and_model(self):
        providers.save("groq", key1="gsk_1")
        self.assertIsNone(providers.active_cloud({"provider": "groq"}))
        providers.save("groq", model="m")
        self.assertEqual(providers.active_cloud({"provider": "groq"})["base_url"], "https://api.groq.com/openai/v1")
        self.assertIsNone(providers.active_cloud({"provider": "ollama"}))

    def test_key_two_is_used_when_key_one_fails(self):
        import urllib.error

        providers.save("nvidia", key1="bad-key", key2="good-key", model="m")
        used = []

        def fake(e, key, path, payload, timeout):
            used.append(key)
            if key == "bad-key":
                raise urllib.error.HTTPError("u", 429, "rate limited", {}, None)
            return {"choices": [{"message": {"content": "OK"}}]}

        with patch("providers._request", fake):
            self.assertIn("OK", providers.test("nvidia"))
        self.assertEqual(used, ["bad-key", "good-key"])

    def test_ollama_cloud_key(self):
        row = next(p for p in providers.listing("ollama") if p["id"] == "ollama_cloud")
        self.assertEqual((row["name"], row["model"], row["signup"]), ("Ollama Cloud", "gpt-oss:120b", "https://ollama.com/settings/keys"))
        self.assertIsNone(providers.active_cloud({"provider": "ollama_cloud"}))  # no key yet
        providers.save("ollama_cloud", key1="abc123.ollamakey")
        cloud = providers.active_cloud({"provider": "ollama_cloud"})
        self.assertEqual((cloud["base_url"], cloud["model"]), ("https://ollama.com/v1", "gpt-oss:120b"))
        self.assertIsNone(providers.active_cloud({"provider": "ollama"}))  # "ollama" still means this PC
        calls = []

        def fake(e, key, path, payload, timeout):
            calls.append((e["base_url"], path, key))
            return {"models": [{"name": "qwen3-coder:480b"}, {"name": "gpt-oss:120b"}]}

        with patch("providers._request", fake):
            self.assertEqual(providers.models("ollama_cloud"), ["gpt-oss:120b", "qwen3-coder:480b"])
        self.assertEqual(calls, [("https://ollama.com", "/api/tags", "abc123.ollamakey")])

    def test_custom_service_needs_https(self):
        with self.assertRaises(providers.ProviderError):
            providers.save("custom", base_url="http://example.com/v1")
        providers.save("custom", base_url="https://example.com/v1/")
        self.assertEqual(providers.entry("custom")["base_url"], "https://example.com/v1")

    def test_brain_uses_the_active_cloud_service(self):
        providers.save("openai", key1="sk-1", model="gpt-x")
        sent = {}

        def fake(e, path, payload=None, timeout=0):
            sent.update(e=e["id"], path=path, model=payload["model"])
            return {"choices": [{"message": {"content": "", "tool_calls": [
                {"id": "c1", "function": {"name": "list_windows", "arguments": "{}"}}]}}]}

        with patch("providers.call", fake):
            reply = brain.Brain(dict(config.DEFAULTS, provider="openai")).chat([{"role": "user", "content": "x"}], [])
        self.assertEqual(sent, {"e": "openai", "path": "/chat/completions", "model": "gpt-x"})
        self.assertEqual(reply.calls[0]["name"], "list_windows")


if __name__ == "__main__":
    unittest.main()
