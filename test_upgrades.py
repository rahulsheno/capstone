"""Unit tests for Lumen upgrade modules (offline, no network or Ollama required)."""
import json
import sys
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

from playwright.sync_api import sync_playwright

import core
import memory_rag
import dom_agent
import mcp_client
import agent
import scheduler
import spaces_app
import voice_whisper
import movies
import preferences
import task_form
from engine import Engine, Gate, Cancelled


MOCK_MCP_SERVER = r"""
import json, sys
for line in sys.stdin:
    req = json.loads(line)
    rid = req.get("id")
    method = req.get("method")
    if method == "initialize":
        resp = {"jsonrpc": "2.0", "id": rid, "result": {"protocolVersion": "2024-11-05", "capabilities": {}}}
    elif method == "tools/list":
        resp = {"jsonrpc": "2.0", "id": rid, "result": {"tools": [{"name": "echo", "description": "Echo text"}]}}
    elif method == "tools/call":
        args = req.get("params", {}).get("arguments", {})
        resp = {"jsonrpc": "2.0", "id": rid, "result": {"content": [{"type": "text", "text": "echo:" + str(args.get("msg", ""))}]}}
    else:
        continue
    sys.stdout.write(json.dumps(resp) + "\n")
    sys.stdout.flush()
"""


class UpgradeTests(unittest.TestCase):
    def setUp(self):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        self.home = Path(td.name)
        self.store = core.Store(self.home / "vault.db")
        self.addCleanup(self.store.db.close)

    def test_memory_rag_lexical_and_vector(self):
        k1 = self.store.save("memory", "I prefer concise bullet points for technical reports.")
        k2 = self.store.save("memory", "My favorite pizza topping is margherita.")
        hits = memory_rag.retrieve(self.store, "how should I write reports?", limit=1, use_ollama=False)
        self.assertEqual(hits, ["I prefer concise bullet points for technical reports."])

        with patch("memory_rag.embed", side_effect=lambda txt, model: [1.0, 0.0] if "report" in txt else [0.0, 1.0]):
            self.assertTrue(memory_rag.index_memory(self.store, k1, "technical reports", use_ollama=True))
            self.assertTrue(memory_rag.index_memory(self.store, k2, "pizza topping", use_ollama=True))
            hits = memory_rag.retrieve(self.store, "pizza dinner", limit=1, use_ollama=True)
            self.assertEqual(hits, ["My favorite pizza topping is margherita."])

    def test_dom_agent_snapshot_filters_sensitive_and_matches(self):
        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            page = browser.new_page()
            try:
                page.set_content("""
                    <label for="city">Where are you travelling?</label>
                    <input id="city" type="text" placeholder="Enter city name">
                    <input id="pwd" type="password" aria-label="Password">
                    <input id="cc" type="text" name="card_number" placeholder="Card number">
                    <button id="go">Check options</button>
                """)
                controls = dom_agent.snapshot_page(page)
                names = [c["name"] for c in controls]
                self.assertIn("Where are you travelling?", names)
                self.assertIn("Check options", names)
                self.assertNotIn("Password", names)
                self.assertNotIn("Card number", names)

                match = dom_agent.find_field_with_ai(
                    page, "Destination", "Hotel", "qwen3.5:2b",
                    lambda model, prompt, structured: json.dumps({"index": 0}),
                )
                self.assertIsNotNone(match)
                loc, item = match
                self.assertEqual(item["selector"], "#city")
                loc.fill("Mysuru")
                self.assertEqual(loc.input_value(), "Mysuru")
            finally:
                browser.close()

    def test_mcp_client_end_to_end(self):
        srv = self.home / "mock_mcp.py"
        srv.write_text(MOCK_MCP_SERVER, encoding="utf-8")
        mcp_client.save_server(self.store, "demo", sys.executable, [str(srv)])
        _, cfg = mcp_client.find_server(self.store, "demo")
        tools = mcp_client.probe_tools(cfg, timeout=8)
        self.assertEqual([t["name"] for t in tools], ["echo"])
        out = mcp_client.call_server_tool(self.store, "demo", "echo", {"msg": "hello"}, timeout=8)
        self.assertEqual(out, "echo:hello")

    def test_agent_loop_recovers_and_respects_cancel(self):
        events = []
        eng = Engine(self.home, lambda k, v: (events.append((k, v)), v[1].set() if k == "approval" else None))
        self.addCleanup(eng.close)
        gate = Gate(eng.emit)
        replies = [
            {"role": "assistant", "tool_calls": [{"function": {"name": "folder", "arguments": {"arg": "invalid"}}}]},
            {"role": "assistant", "content": "I could not open that folder because it is unsupported."},
        ]
        with patch("agent.chat_tools", side_effect=replies), patch.object(eng, "step", side_effect=ValueError("bad folder")):
            ans, executed = agent.run_agent(eng, "open bad folder", gate, lambda m: events.append(("log", m)))
        self.assertIn("unsupported", ans.lower())
        self.assertEqual(executed, [])

        gate.stop.set()
        with self.assertRaises(Cancelled):
            agent.run_agent(eng, "anything", gate, lambda m: None)

    def test_scheduler_due_and_advance(self):
        now = datetime(2026, 12, 30, 10, 0)
        key = scheduler.save_schedule(self.store, "goal", 7, "Daily review", "ask Check goal", interval_minutes=60)
        self.store.update("schedule", key, {
            **dict(scheduler.list_schedules(self.store))[key],
            "next_run": (now - timedelta(minutes=5)).isoformat(timespec="minutes"),
        })
        due = scheduler.due_schedules(self.store, now=now)
        self.assertEqual(len(due), 1)
        self.assertEqual(due[0][1]["label"], "Daily review")
        self.assertTrue(scheduler.schedule_summary(self.store, "goal", 7).startswith("Next:"))
        self.assertEqual(scheduler.due_schedules(self.store, now=now), [])

    def test_spaces_app_csp_and_strip_external(self):
        html = spaces_app._ensure_csp('<html><head></head><body><script src="https://evil.example/a.js"></script><p>Hi</p></body></html>')
        self.assertIn("Content-Security-Policy", html)
        self.assertNotIn("evil.example", html)
        starter = spaces_app.starter_app("Budget", "Track spend")
        spaces_app.save_space_app(self.store, 1, "Budget", starter)
        self.assertEqual(spaces_app.get_space_app(self.store, 1)["title"], "Budget")

    def test_voice_and_dynamic_cities_and_defaults(self):
        self.assertEqual(voice_whisper.active_engine({"voice_engine": "Windows SAPI"}), "sapi")
        self.assertFalse(preferences.DEFAULTS["whatsapp"])
        self.assertFalse(preferences.DEFAULTS["persistent_profile"])
        self.assertEqual(movies.parse_request("Book 2 tickets for King tomorrow in Ahmedabad")["City"], "Ahmedabad")
        self.assertEqual(movies.city_slug("New Delhi!"), "new-delhi")
        with patch("task_form.infer", return_value='{"intent":"Hotel"}'):
            self.assertEqual(task_form.classify_intent("I need somewhere nice to stay next weekend", preferences.DEFAULTS), "Hotel")
        with patch("task_form.infer") as mock_infer:
            self.assertIsNone(task_form.classify_intent("recall", preferences.DEFAULTS))
            mock_infer.assert_not_called()

    def test_core_configurable_model_validation(self):
        with self.assertRaises(ValueError):
            core.infer("bad model; rm -rf", "hi")



    def test_gemini_client_vault_and_cloud_routing(self):
        import gemini_client
        gemini_client.save_api_key(self.store, "test-secret-key-xyz")
        self.assertEqual(gemini_client.get_api_key(self.store), "test-secret-key-xyz")
        self.assertIn("encrypted", gemini_client.key_status(self.store).lower())
        self.assertNotIn(b"test-secret-key-xyz", (self.home / "vault.db").read_bytes())
        out = self.home / "exp.json"
        preferences.export_data(self.store, out)
        self.assertNotIn("test-secret-key-xyz", out.read_text())

        events = []
        eng = Engine(self.home, lambda k, v: (events.append((k, v)), v[1].set() if k == "approval" else None))
        self.addCleanup(eng.close)
        gate = Gate(eng.emit)
        with patch("gemini_client.generate", return_value='{"order":[1,0]}') as gem, patch("engine.infer") as ollama, patch("engine.launch"), patch("engine.wait_for"):
            eng.run("calculator\nrecall", None, True, gate)
            gem.assert_called_once()
            ollama.assert_not_called()
        approvals = [v[0] for k, v in events if k == "approval"]
        self.assertTrue(any("Gemini API" in a for a in approvals))
        gemini_client.clear_api_key(self.store)



    def test_gemini_only_mode_and_settings_summary(self):
        import gemini_client
        events = []
        eng = Engine(self.home, lambda k, v: (events.append((k, v)), v[1].set() if k == "approval" else None))
        self.addCleanup(eng.close)
        preferences.persist(self.store, {
            **preferences.DEFAULTS,
            "local_ai": False, "cloud": True, "cloud_provider": "Gemini API",
            "cloud_model": "gemini-3.5-flash-lite", "agent_mode": False, "streaming": False,
        })
        gemini_client.save_api_key(self.store, "fake-key")
        with patch("gemini_client.generate", return_value='{"steps":[["ask","hi"]]}') as gem, patch("engine.infer") as ollama:
            eng.run("say hello please", None, True, Gate(eng.emit))
            self.assertEqual(gem.call_count, 2)
            ollama.assert_not_called()
        self.assertEqual(events[-1][1][0], "Complete")

        # Adaptive Agent with local_ai=False and cloud=True
        events.clear()
        preferences.persist(self.store, {
            **preferences.load(self.store),
            "agent_mode": True,
        })
        with patch("gemini_client.chat_tools", return_value={"role": "assistant", "content": "Found it!"}) as gchat, patch("agent.chat_tools") as ochat:
            eng.run("say hello via agent", None, True, Gate(eng.emit))
            gchat.assert_called_once()
            ochat.assert_not_called()
        self.assertEqual(events[-1][1][0], "Complete")



    def test_date_context_and_find_routing_and_threading(self):
        from unittest.mock import patch as _patch
        import gemini_client
        events = []
        eng = Engine(self.home, lambda k, v: (events.append((k, v)), v[1].set() if k == "approval" else None))
        self.addCleanup(eng.close)
        gemini_client.save_api_key(eng.store, "thread-safe-key")
        preferences.persist(eng.store, {
            **preferences.DEFAULTS,
            "local_ai": False, "cloud": True, "cloud_provider": "Gemini API",
            "cloud_model": "gemini-3.5-flash-lite", "agent_mode": True, "streaming": False,
        })
        seen = {}
        def fake_chat(messages, tools=None, model=None, api_key=None, store=None, timeout=60):
            # Must receive resolved api_key, NEVER sqlite3 store across threads
            self.assertEqual(api_key, "thread-safe-key")
            self.assertIsNone(store)
            seen["system"] = messages[0]["content"]
            return {"role": "assistant", "content": "Today is checked."}
        with _patch("gemini_client.chat_tools", side_effect=fake_chat):
            eng.run("find the nearest kfc", None, True, Gate(eng.emit))
        self.assertIn("Current local date and time:", seen["system"])
        self.assertEqual(events[-1][1][0], "Complete")


if __name__ == "__main__":
    unittest.main()
