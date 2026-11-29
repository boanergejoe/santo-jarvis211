"""Tests for the portable reference gaps ported after v1.1.11.

No network, model, display or real config file is used. Every plugin is called
with patched helpers so the suite runs on headless Linux CI.
"""
from __future__ import annotations

import sys
import tempfile
import unittest
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from core import gemini
from core.tasks.engine import TaskEngine
from memory import config_manager
from plugins import (brain_dump, commute_traffic, context_evolution, crypto_quote,
                     email_triage, form_filler, interpreter, notes_knowledge,
                     screen_summarizer, screen_time, skill_recorder, smart_home,
                     telegram_bridge, todo_list)

NEW_PLUGINS = (todo_list, notes_knowledge, smart_home, email_triage, skill_recorder,
               screen_time, form_filler, interpreter, commute_traffic,
               telegram_bridge, context_evolution, screen_summarizer, crypto_quote)


class FakePlayer:
    def __init__(self):
        self.content = []
        self.reviews = []
        self.triages = []
        self.logs = []

    def show_content(self, title, text):
        self.content.append((title, text))

    def show_review(self, title, summary, findings, unclear=None):
        self.reviews.append((title, summary, findings, unclear))

    def show_triage(self, title, summary, findings, unclear=None):
        self.triages.append((title, summary, findings, unclear))
        self.reviews.append((title, summary, findings, unclear))

    def write_log(self, text):
        self.logs.append(text)


@contextmanager
def fake_config(initial=None):
    """In-memory replacement for config_manager's plugin namespace."""
    data = {str(ns): dict(values) for ns, values in (initial or {}).items()}

    def get_config(ns):
        return dict(data.get(str(ns), {}))

    def get_setting(ns, key, default=None):
        return data.get(str(ns), {}).get(key, default)

    def save_config(ns, values):
        data.setdefault(str(ns), {}).update(values or {})

    with patch.object(config_manager, "get_plugin_config", side_effect=get_config), \
         patch.object(config_manager, "get_plugin_setting", side_effect=get_setting), \
         patch.object(config_manager, "save_plugin_config", side_effect=save_config):
        yield data


class _Reply:
    def __init__(self, payload=None):
        self._payload = payload or {}

    def raise_for_status(self):
        return None

    def json(self):
        return self._payload


class MetadataTests(unittest.TestCase):
    def test_all_new_plugins_are_valid_drop_ins(self):
        for mod in NEW_PLUGINS:
            with self.subTest(module=mod.__name__):
                self.assertEqual(mod.PLUGIN["name"], mod.__name__.rsplit(".", 1)[-1])
                self.assertEqual(mod.PLUGIN["parameters"]["type"], "OBJECT")
                self.assertTrue(callable(mod.run))
                self.assertTrue(mod.PLUGIN["description"].strip())


class TodoAndNotesTests(unittest.TestCase):
    def test_todo_add_list_done_and_remove(self):
        with fake_config():
            player = FakePlayer()
            added = todo_list.run({"action": "add", "text": "Email Ana",
                                   "priority": "high"}, player=player)
            self.assertIn("Email Ana", added)
            listed = todo_list.run({"action": "list"}, player=player)
            self.assertIn("1 pending", listed)
            self.assertEqual(len(player.content), 1)
            tid = config_manager.get_plugin_config("todo_list")["items"][0]["id"]
            todo_list.run({"action": "done", "id": tid})
            self.assertIn("no pending", todo_list.run({"action": "list"}))
            todo_list.run({"action": "remove", "id": tid})
            self.assertEqual(config_manager.get_plugin_config("todo_list")["items"], [])

    def test_notes_add_search_and_delete(self):
        with fake_config():
            player = FakePlayer()
            todo_list.run({"action": "add", "text": "x"})  # separate namespace sanity
            notes_knowledge.run({"action": "add", "title": "Trip",
                                 "text": "Book the 9am train", "tags": "travel"}, player=player)
            found = notes_knowledge.run({"action": "find", "text": "train"}, player=player)
            self.assertIn("1 note", found)
            nid = config_manager.get_plugin_config("notes_knowledge")["notes"][0]["id"]
            notes_knowledge.run({"action": "delete", "id": nid})
            self.assertIn("no saved notes", notes_knowledge.run({"action": "list"}))


class SmartHomeTests(unittest.TestCase):
    def test_discovery_uses_only_real_entities(self):
        states = [{"entity_id": "light.kitchen", "state": "off",
                   "attributes": {"friendly_name": "Kitchen light"}}]
        with fake_config({"smart_home": {"url": "https://ha.example", "token": "secret"}}):
            player = FakePlayer()
            with patch("requests.get", return_value=_Reply(states)) as get, \
                 patch("requests.post", return_value=_Reply()) as post:
                self.assertIn("1 real", smart_home.run({"action": "discover"}, player=player))
                self.assertIn("turn on sent", smart_home.run(
                    {"action": "turn_on", "entity_id": "light.kitchen"}))
            self.assertEqual(get.call_count, 1)
            self.assertEqual(post.call_count, 1)
            self.assertEqual(post.call_args.kwargs["json"], {"entity_id": "light.kitchen"})
            self.assertNotIn("secret", str(player.content))

    def test_unconfigured_smart_home_invents_nothing(self):
        with fake_config():
            self.assertIn("not configured", smart_home.run({"action": "discover"}))


class EmailTriageTests(unittest.TestCase):
    def test_model_result_becomes_a_review_and_a_draft(self):
        data = {"category": "Urgent", "summary": "Needs an answer today",
                "action_items": ["Confirm Thursday"], "reply": "Confirmed — Thursday works."}
        player = FakePlayer()
        with patch.object(gemini, "as_json", return_value=data):
            result = email_triage.run({"text": "URGENT: confirm Thursday"}, player=player)
        self.assertIn("nothing was sent", result)
        self.assertEqual(len(player.triages), 1)
        self.assertEqual(player.content[0][1], "Confirmed — Thursday works.")

    def test_heuristic_fallback_is_labelled(self):
        player = FakePlayer()
        with patch.object(gemini, "as_json", return_value=None):
            result = email_triage.run({"text": "Please confirm the appointment"}, player=player)
        self.assertIn("drafted a reply", result)
        self.assertIn("Local keyword triage", str(player.triages))


class SkillAndScreenTimeTests(unittest.TestCase):
    def test_skill_record_replay_and_outcome(self):
        with fake_config():
            player = FakePlayer()
            with patch.object(skill_recorder, "_frame_digest", return_value="abc123"), \
                 patch.object(gemini, "text", return_value="1. Open the app\n2. Click Export"):
                saved = skill_recorder.run({"action": "record", "name": "Export report",
                                            "steps": "Open app, click Export",
                                            "consent": True}, player=player)
                replay = skill_recorder.run({"action": "replay", "name": "Export report"},
                                            player=player)
            self.assertIn("verified frame", saved)
            self.assertIn("not executed", replay)
            skill_recorder.run({"action": "outcome", "name": "Export report",
                                "result": "File appeared in Downloads"})
            skills = config_manager.get_plugin_config("skill_recorder")["skills"]
            self.assertEqual(skills[0]["outcomes"][0]["result"], "File appeared in Downloads")

    def test_screen_time_reports_only_observed_samples(self):
        import time as _time

        now = _time.time()
        samples = [{"t": now - 120, "title": "Doc A"},
                   {"t": now - 60, "title": "Doc A"},
                   {"t": now, "title": "Terminal"}]
        with fake_config({"screen_time": {"samples": samples}}):
            player = FakePlayer()
            result = screen_time.run({"action": "report"}, player=player)
            self.assertIn("is on screen", result)
            self.assertIn("Doc A", player.content[0][1])
        with fake_config():
            self.assertIn("no foreground-window samples", screen_time.run({"action": "report"}))


class FormAndInterpreterTests(unittest.TestCase):
    def test_form_filler_uses_real_values_and_asks_for_missing(self):
        with patch("memory.memory_manager.search_memory",
                   return_value="identity/Full name: Ada Lovelace") as search:
            player = FakePlayer()
            result = form_filler.run({"fields": "full name, email, company",
                                      "values": '{"email": "ada@example.com"}'}, player=player)
        self.assertIn("still need", result.lower())
        self.assertIn("company", result.lower())
        self.assertIn("full name", [c.args[0] for c in search.call_args_list])
        self.assertIn("Ada Lovelace", player.content[0][1])

    def test_interpreter_start_swap_and_translate(self):
        with fake_config():
            player = FakePlayer()
            started = interpreter.run({"action": "start", "source_language": "English",
                                       "target_language": "Spanish"})
            self.assertIn("interpreter active", started)
            with patch.object(gemini, "text", return_value="Hola, Ana."):
                translated = interpreter.run({"action": "translate", "text": "Hello, Ana."},
                                             player=player)
            self.assertIn("Hola", translated)
            self.assertEqual(player.content[0][0], "INTERPRETER — Spanish")
            swapped = interpreter.run({"action": "swap"})
            self.assertIn("Spanish to English", swapped)
            self.assertIn("off", interpreter.run({"action": "stop"}))


class CommuteAndCryptoTests(unittest.TestCase):
    def test_commute_uses_live_route_and_refuses_fabrication(self):
        with fake_config({"commute": {"home_address": "A", "work_address": "B"}}):
            player = FakePlayer()
            with patch.object(commute_traffic, "_geocode",
                              side_effect=[(1.0, 2.0, "A"), (3.0, 4.0, "B")]), \
                 patch.object(commute_traffic, "_route",
                              return_value={"seconds": 1200, "metres": 12500}):
                result = commute_traffic.run({}, player=player)
            self.assertIn("20 minutes", result)
            self.assertIn("12.5 km", result)
        with fake_config():
            self.assertIn("need a start", commute_traffic.run({}))

    def test_crypto_quote_reports_only_api_fields(self):
        player = FakePlayer()
        reply = _Reply({"bitcoin": {"usd": 67000.5}})
        with patch("requests.get", return_value=reply):
            result = crypto_quote.run({"coins": "btc", "currency": "usd"}, player=player)
        self.assertIn("67000.5 USD", result)
        self.assertIn("CoinGecko", result)


class TelegramAndContextTests(unittest.TestCase):
    def test_telegram_bridge_requires_allow_list(self):
        with fake_config({"telegram_bridge": {"bot_token": "t"}}):
            self.assertIn("allowed chat ID", telegram_bridge.run({"action": "start"}))

    def test_telegram_bridge_answers_only_allowed_chats(self):
        cfg = {"telegram_bridge": {"bot_token": "t", "allowed_chat_ids": "42"}}
        update = {"update_id": 7, "message": {"chat": {"id": 42},
                                              "text": "/ask Hello there"}}
        with fake_config(cfg):
            with patch.object(telegram_bridge, "_api",
                              side_effect=[{"ok": True, "result": [update]},
                                           {"ok": True, "result": []}]) as api, \
                 patch.object(telegram_bridge._stop, "is_set", side_effect=[False, True]), \
                 patch.object(gemini, "text", return_value="Hi!"):
                telegram_bridge._poll(telegram_bridge._config())
            sent = [c for c in api.call_args_list if c.args[1] == "sendMessage"]
            self.assertTrue(sent)
            self.assertEqual(sent[0].kwargs["payload"]["text"], "Hi!")

    def test_context_proposals_are_saved_separately(self):
        data = {"summary": "Add a rule", "problem": "Unclear", "proposal": "Always verify."}
        with tempfile.TemporaryDirectory() as temp:
            with fake_config(), \
                 patch.object(context_evolution.config_manager, "BASE_DIR", Path(temp)), \
                 patch.object(context_evolution, "_read", return_value="# Rules"), \
                 patch.object(gemini, "as_json", return_value=data):
                player = FakePlayer()
                made = context_evolution.run({"action": "propose", "reason": "clearer rules"},
                                             player=player)
                self.assertIn("for review", made)
                pid = config_manager.get_plugin_config("context_evolution")["proposals"][0]["id"]
                saved = context_evolution.run({"action": "save", "id": pid})
                self.assertIn(".proposed.md", saved)
                self.assertIn("Always verify.", (Path(temp) / "memory" / "context_proposals" /
                                                 f"{pid}-AGENTS.md.proposed.md").read_text())


class ScreenSummarizerTests(unittest.TestCase):
    def test_screen_summary_uses_real_capture(self):
        player = FakePlayer()
        with patch.object(screen_summarizer, "_screen_parts", return_value=["image-part"]), \
             patch.object(gemini, "text", return_value="Headline\n- point"):
            result = screen_summarizer.run({}, player=player)
        self.assertIn("screen summary", result)
        self.assertEqual(player.content[0][1], "Headline\n- point")

    def test_no_source_produces_no_summary(self):
        with patch.object(screen_summarizer, "_screen_parts", side_effect=RuntimeError("no display")):
            self.assertIn("no summary was invented", screen_summarizer.run({}))


class TaskTranscriptControlTests(unittest.TestCase):
    def test_pause_resume_and_clear_keep_the_task(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            eng = TaskEngine(root / "tasks", root / "reports", [root / "agents"],
                             autostart=False, log=lambda *_a: None)
            t = eng.start("Research something", agent="general")
            tid = t["id"]
            self.assertTrue(eng.pause(tid))
            self.assertEqual(eng.get(tid)["status"], "paused")
            self.assertTrue(eng.resume(tid))
            self.assertEqual(eng.get(tid)["status"], "queued")
            eng.store.save_turns(tid, [{"role": "user", "text": "hello"}])
            self.assertTrue(eng.clear_transcript(tid))
            self.assertEqual(eng.store.load_turns(tid), [])
            self.assertIsNotNone(eng.get(tid))
            eng.shutdown()

    def test_cancel_and_finish_also_accept_a_paused_task(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            eng = TaskEngine(root / "tasks", root / "reports", [root / "agents"],
                             autostart=False, log=lambda *_a: None)
            tid = eng.start("Stop this held task")["id"]
            self.assertTrue(eng.pause(tid))
            self.assertTrue(eng.cancel(tid))
            self.assertEqual(eng.get(tid)["status"], "cancelled")

            wid = eng.start("Write up this held task")["id"]
            eng.store.save_turns(wid, [{"role": "user", "text": "hello"}])
            self.assertTrue(eng.pause(wid))
            self.assertTrue(eng.cancel(wid, finish=True))
            held = eng.get(wid)
            self.assertEqual(held["status"], "queued")
            self.assertTrue(held["wrap_up"])
            self.assertEqual(len(eng.store.load_turns(wid)), 1)
            eng.shutdown()


class FallbackSmokeTests(unittest.TestCase):
    def test_no_player_never_raises(self):
        for mod in NEW_PLUGINS:
            with self.subTest(module=mod.__name__):
                with fake_config():
                    self.assertIsInstance(mod.run({}, player=None), str)


if __name__ == "__main__":
    unittest.main(verbosity=2)
