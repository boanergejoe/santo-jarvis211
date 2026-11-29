"""Offline tests for the element-based screen agent.

No Qt, no real clicks, no model calls, no screen capture. The accessibility
View is built by hand from real Element objects; screenact, gemini and the
confirmation gate are patched at their module boundaries.
Run: python tests/test_screen_agent.py
"""
from __future__ import annotations

import sys
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

from core import access_policy, confirm, gemini, screenact, screenview  # noqa: E402
from memory import config_manager  # noqa: E402
from plugins import _screen_agent_core as agent_core  # noqa: E402
from plugins import screen_agent  # noqa: E402


def element(eid=1, role="button", name="Save", value="", protected=False):
    return screenview.Element(eid=eid, role=role, name=name, value=value,
                              left=10, top=20, width=60, height=30, protected=protected)


def view_with(*elements, app="explorer"):
    return screenview.View(app=app, title="Files", source="uia", degraded=False,
                           reason="", elements=list(elements))


CONFIG = {"enabled": True, "dry_run": False, "max_steps": 2, "max_elements": 20,
          "tier": "SMART", "allow_apps": [], "deny_apps": ["whatsapp", "telegram", "messenger"],
          "allow_ocr_fallback": True, "view_budget_s": 0.2,
          "require_confirm_for_clicks": False, "require_confirm_for_destructive": True}


def ok_act(action="click", target="Save", origin="element"):
    return screenact.Act(ok=True, action=action, target=target, origin=origin,
                         detail="at 40,35")


class SnapshotTests(unittest.TestCase):
    def test_snapshot_drops_protected_values(self):
        snap = agent_core.snapshot(view_with(element(eid=1, name="Password", value="hunter2",
                                                     protected=True)))
        text = str(snap)
        self.assertNotIn("hunter2", text)
        self.assertTrue(snap["elements"][0].get("protected"))

    def test_find_prefers_exact_interactable_match(self):
        view = view_with(element(eid=1, name="Save now"), element(eid=2, name="Save"))
        with patch.object(config_manager, "get_plugin_config", return_value=CONFIG):
            found = agent_core.find_element(view, "Save")
        self.assertIsNotNone(found)
        self.assertEqual(found.eid, 2)

    def test_app_deny_list_blocks_private_apps(self):
        with patch.object(config_manager, "get_plugin_config", return_value=CONFIG):
            reason = agent_core._app_refusal(view_with(app="WhatsApp"), CONFIG)
        self.assertIn("deny list", reason)


class PerformTests(unittest.TestCase):
    def setUp(self):
        self.cfg = dict(CONFIG)

    def test_click_uses_element_and_expected_process(self):
        view = view_with(element(name="Save"))
        with patch.object(screenview, "look", return_value=view), \
             patch.object(screenact, "click", return_value=ok_act()) as click, \
             patch.object(config_manager, "get_plugin_config", return_value=self.cfg):
            result = agent_core.perform("click", {"name": "Save"})
        self.assertIn("status=done", result)
        self.assertIsInstance(click.call_args.args[0], screenview.Element)
        self.assertEqual(click.call_args.kwargs["expect_process"], "explorer")

    def test_missing_element_asks_instead_of_guessing_coordinates(self):
        with patch.object(screenview, "look", return_value=view_with(element(name="Cancel"))), \
             patch.object(screenact, "click") as click, \
             patch.object(config_manager, "get_plugin_config", return_value=self.cfg):
            result = agent_core.perform("click", {"name": "Save"})
        self.assertIn("status=ask", result)
        click.assert_not_called()

    def test_destructive_click_is_confirm_gated_and_model_cannot_approve(self):
        view = view_with(element(name="Delete"))
        with patch.object(screenview, "look", return_value=view), \
             patch.object(screenact, "click", return_value=ok_act("click", "Delete")) as click, \
             patch.object(confirm, "request", return_value="[CONFIRMATION_PENDING] ...") as ask, \
             patch.object(config_manager, "get_plugin_config", return_value=self.cfg):
            result = agent_core.perform("click", {"name": "Delete", "confirmed": "yes"})
        self.assertIn("CONFIRMATION_PENDING", result)
        ask.assert_called_once()
        click.assert_not_called()

    def test_policy_deny_stops_before_screen_access(self):
        with patch.object(access_policy, "decide", return_value=access_policy.Decision(
                              "deny", "blocked by rule", source="voice",
                              tool="screen_agent", action="click")), \
             patch.object(screenview, "look") as look_mock, \
             patch.object(config_manager, "get_plugin_config", return_value=self.cfg):
            result = agent_core.perform("click", {"name": "Save"})
        self.assertIn("status=failed", result)
        self.assertIn("blocked by rule", result)
        look_mock.assert_not_called()

    def test_policy_uses_trusted_source_not_a_model_argument(self):
        seen = []
        real_decide = access_policy.decide

        def capture(source, tool, parameters=None, **kw):
            seen.append(source)
            return real_decide(source, tool, parameters, **kw)

        with patch.object(access_policy, "decide", side_effect=capture), \
             patch.object(screenview, "look", return_value=view_with(element(name="Save"))), \
             patch.object(screenact, "click", return_value=ok_act()), \
             patch.object(config_manager, "get_plugin_config", return_value=self.cfg), \
             access_policy.source_context("phone"):
            agent_core.perform("click", {"name": "Save", "source": "voice"})
        self.assertEqual(seen, ["phone"])

    def test_type_failure_is_reported_honestly(self):
        refused = screenact.Act(ok=False, action="type", error="protected field")
        with patch.object(screenview, "look", return_value=view_with()), \
             patch.object(screenact, "type_text", return_value=refused), \
             patch.object(config_manager, "get_plugin_config", return_value=self.cfg):
            result = agent_core.perform("type", {"text": "hello"})
        self.assertIn("status=failed", result)
        self.assertIn("protected field", result)

    def test_dry_run_changes_nothing(self):
        cfg = {**self.cfg, "dry_run": True}
        with patch.object(screenview, "look", return_value=view_with()), \
             patch.object(screenact, "click") as click, \
             patch.object(config_manager, "get_plugin_config", return_value=cfg):
            result = agent_core.perform("click", {"name": "Save"})
        self.assertIn("status=unverified", result)
        click.assert_not_called()


class GoalTests(unittest.TestCase):
    def test_none_from_planner_fails_honestly(self):
        with patch.object(screenview, "look", return_value=view_with()), \
             patch.object(gemini, "as_json", return_value=None), \
             patch.object(config_manager, "get_plugin_config", return_value=CONFIG):
            result = agent_core.run_goal("send the file", cfg=dict(CONFIG))
        self.assertIn("status=failed", result)
        self.assertIn("no usable step", result)

    def test_unknown_model_action_fails_safely(self):
        with patch.object(screenview, "look", return_value=view_with()), \
             patch.object(gemini, "as_json", return_value={"action": "rm_rf"}), \
             patch.object(config_manager, "get_plugin_config", return_value=CONFIG):
            result = agent_core.run_goal("clean up", cfg=dict(CONFIG))
        self.assertIn("status=failed", result)
        self.assertIn("unknown planner action", result)

    def test_done_after_one_step(self):
        view = view_with()
        cfg = dict(CONFIG)
        with patch.object(screenview, "look", return_value=view), \
             patch.object(gemini, "as_json", return_value={"action": "done"}), \
             patch.object(config_manager, "get_plugin_config", return_value=cfg):
            result = agent_core.run_goal("check the screen", cfg=cfg)
        self.assertIn("status=done", result)
        self.assertIn("steps=0", result)

    def test_max_steps_cap(self):
        view = view_with(element(name="Save"))
        cfg = dict(CONFIG)
        choice = {"action": "click", "element_id": 1, "name": "Save"}
        with patch.object(screenview, "look", return_value=view), \
             patch.object(gemini, "as_json", return_value=choice), \
             patch.object(screenact, "click", return_value=ok_act()), \
             patch.object(config_manager, "get_plugin_config", return_value=cfg):
            result = agent_core.run_goal("click it twice", cfg=cfg)
        self.assertIn("status=failed", result)
        self.assertIn("within 2 steps", result)

    def test_plugin_accepts_player_none(self):
        with patch.object(config_manager, "get_plugin_config", return_value=CONFIG):
            result = screen_agent.run({"action": "status"})
        self.assertIn("status=done", result)

    def test_stop_before_first_action_changes_nothing(self):
        stop = threading.Event()
        stop.set()
        with patch.object(screenview, "look") as look, \
             patch.object(gemini, "as_json") as plan:
            result = agent_core._run_goal_inner("open the report", None,
                                               dict(CONFIG), stop)
        self.assertIn("stopped by the user", result)
        look.assert_not_called()
        plan.assert_not_called()

    def test_stop_goal_signals_the_running_goal(self):
        gid, stop = agent_core.new_goal("open the report")
        try:
            with patch.object(config_manager, "get_plugin_config", return_value=CONFIG):
                result = screen_agent.run({"action": "stop", "goal_id": gid})
            self.assertIn("status=done", result)
            self.assertTrue(stop.is_set())
            self.assertEqual(agent_core.goal_status(gid)[0]["state"], "stopping")
            self.assertIn("goal_status", screen_agent.run({"action": "goal_status",
                                                           "goal_id": gid}))
            self.assertIn("no such goal", screen_agent.run({"action": "goal_status",
                                                            "goal_id": "missing"}))
        finally:
            agent_core.finish_goal(gid, "test finished", stopped=True)

    def test_start_goal_returns_immediately_and_reports_progress(self):
        cfg = dict(CONFIG)
        with patch.object(screenview, "look", return_value=view_with()), \
             patch.object(gemini, "as_json", return_value={"action": "done"}), \
             patch.object(config_manager, "get_plugin_config", return_value=cfg):
            result = screen_agent.run({"action": "run_goal", "goal": "check the screen"})
            self.assertIn("status=started", result)
            self.assertIn("id=", result)
            gid = result.split("id=")[1].split()[0].strip('"')
            deadline = time.monotonic() + 2.0
            while time.monotonic() < deadline:
                state = agent_core.goal_status(gid)[0]["state"]
                if state == "finished":
                    break
                time.sleep(0.01)
            self.assertEqual(agent_core.goal_status(gid)[0]["state"], "finished")
            self.assertIn("status=done", agent_core.goal_status(gid)[0]["result"])


class NoQtTests(unittest.TestCase):
    def test_worker_files_do_not_import_qt(self):
        for path in ("plugins/screen_agent.py", "plugins/_screen_agent_core.py"):
            text = (ROOT / path).read_text(encoding="utf-8")
            self.assertNotIn("PyQt6", text, path)


if __name__ == "__main__":
    unittest.main(verbosity=2)
