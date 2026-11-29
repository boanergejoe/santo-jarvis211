"""Offline tests for task → capability → model routing.

No Ollama process, no network, no Gemini key, no provider call. Registry, config
and model capability answers are patched at their module boundaries.
Run: python tests/test_model_router.py
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

from core import gemini, ollama, router  # noqa: E402
from memory import config_manager  # noqa: E402
from plugins import model_router  # noqa: E402
from providers import engine_pipeline, registry  # noqa: E402

VISION_CAPS = {"tools": False, "vision": True, "structured": None}


class FakeLLM:
    def complete(self, messages, *, tools=None, timeout=0, temperature=None):
        return "an answer", []


class RouterTests(unittest.TestCase):
    def setUp(self):
        router.clear_cache()

    def tearDown(self):
        router.clear_cache()

    def test_unknown_task_falls_back_to_general(self):
        self.assertEqual(router.normalise_task("from a toaster"), "general")
        self.assertEqual(router.normalise_task("CoDiNg"), "coding")
        self.assertEqual(router.category("vision"), "vision")

    def test_ollama_category_default_is_read_without_a_network_call(self):
        with patch.object(ollama, "_urlopen", side_effect=AssertionError("network")):
            self.assertEqual(router.ollama_default(
                "coding", {"defaults": {"coding": "qwen3:8b"}}), "qwen3:8b")
        self.assertEqual(router.ollama_default("coding", {"defaults": {}}), "")

    def test_plan_prefers_job_specific_provider_then_ollama_default(self):
        settings = {"defaults": {"coding": "qwen3:8b"}}
        with patch.object(config_manager, "get_coding_provider", return_value=""), \
             patch.object(config_manager, "get_sidecar_provider",
                          return_value="openai_compat@groq"), \
             patch.object(config_manager, "get_providers",
                          return_value={"creds": {"openai_compat@groq": {},
                                                  router.OLLAMA_SERVICE: {}}}):
            planned = router.plan("coding", cfg=settings)
        capable = [c for c in planned if c.capable]
        self.assertEqual(capable[0].provider, "openai_compat@groq")
        self.assertEqual(capable[0].source, "chosen for side calls")
        self.assertTrue(any(c.provider == router.OLLAMA_SERVICE
                            and c.model == "qwen3:8b" for c in capable))

    def test_a_provider_without_vision_is_skipped_even_when_preferred(self):
        settings = {"defaults": {"vision": "llava:7b"}}
        with patch.object(config_manager, "get_coding_provider", return_value=""), \
             patch.object(config_manager, "get_sidecar_provider",
                          return_value="openai_compat@groq"), \
             patch.object(config_manager, "get_providers",
                          return_value={"creds": {"openai_compat@groq": {},
                                                  router.OLLAMA_SERVICE: {}}}), \
             patch.object(ollama, "capabilities", return_value=VISION_CAPS):
            planned = router.plan("vision", cfg=settings)
        groq = next(c for c in planned if c.provider == "openai_compat@groq")
        self.assertFalse(groq.capable)
        self.assertIn("vision", groq.reason)
        self.assertEqual(router.recommend("vision", cfg=settings).model, "llava:7b")

    def test_unknown_capability_is_never_yes(self):
        unknown = {"tools": None, "vision": None, "structured": None}
        with patch.object(config_manager, "get_coding_provider", return_value=""), \
             patch.object(config_manager, "get_sidecar_provider", return_value=""), \
             patch.object(config_manager, "get_providers",
                          return_value={"creds": {router.OLLAMA_SERVICE: {}}}), \
             patch.object(ollama, "capabilities", return_value=unknown):
            planned = router.plan("vision", cfg={"defaults": {"vision": "llava:7b"}})
        self.assertTrue(planned)
        self.assertFalse(any(c.capable for c in planned))
        self.assertIsNone(router.recommend(
            "vision", cfg={"defaults": {"vision": "llava:7b"}}))

    def test_reported_capability_allows_a_model(self):
        with patch.object(config_manager, "get_coding_provider", return_value=""), \
             patch.object(config_manager, "get_sidecar_provider", return_value=""), \
             patch.object(config_manager, "get_providers",
                          return_value={"creds": {router.OLLAMA_SERVICE: {}}}), \
             patch.object(ollama, "capabilities", return_value=VISION_CAPS):
            best = router.recommend("vision",
                                    cfg={"defaults": {"vision": "llava:7b"}})
        self.assertIsNotNone(best)
        self.assertEqual(best.model, "llava:7b")

    def test_config_for_applies_default_without_mutating_the_panel_config(self):
        stored = {"base_url": "http://127.0.0.1:11434/v1", "model": "old:7b"}
        changed = router.config_for(
            router.OLLAMA_SERVICE, "coding", stored,
            cfg_ollama={"defaults": {"coding": "qwen3:8b"}})
        self.assertEqual(changed["model"], "qwen3:8b")
        self.assertEqual(stored["model"], "old:7b")
        other = router.config_for(
            "openai_compat@groq", "coding", stored,
            cfg_ollama={"defaults": {"coding": "qwen3:8b"}})
        self.assertEqual(other["model"], "old:7b")

    def test_status_is_redacted(self):
        info = router.status(cfg={"defaults": {"general": "qwen3:8b"},
                                  "api_key": "do-not-show"})
        self.assertNotIn("api_key", str(info))
        self.assertEqual(info["defaults"]["general"], "qwen3:8b")


class WiringTests(unittest.TestCase):
    def test_gemini_uses_the_task_default_for_an_ollama_rung(self):
        seen = {}
        with patch.object(config_manager, "get_provider_config",
                          return_value={"base_url": "http://127.0.0.1:11434/v1",
                                        "model": "old:7b"}), \
             patch.object(ollama, "config",
                          return_value={"defaults": {"reasoning": "r1:8b"}}), \
             patch.object(registry, "missing_fields", return_value=[]), \
             patch.object(registry, "build",
                          side_effect=lambda pid, cfg: (
                              seen.update(pid=pid, model=cfg.get("model")) or FakeLLM())), \
             patch.object(gemini, "_provider_rungs",
                          return_value=(gemini.PROVIDER_PREFIX + router.OLLAMA_SERVICE,)), \
             patch.object(gemini, "_provider_first", return_value=True):
            reply = gemini.call("hello", tier=gemini.SMART, key="fake")
        self.assertIsNotNone(reply)
        self.assertEqual(seen["model"], "r1:8b")

    def test_pipeline_llm_slot_uses_the_general_default(self):
        seen = {}
        with patch.object(config_manager, "get_provider_config",
                          return_value={"base_url": "http://127.0.0.1:11434/v1"}), \
             patch.object(ollama, "config",
                          return_value={"defaults": {"general": "qwen3:8b"}}), \
             patch.object(registry, "build",
                          side_effect=lambda pid, cfg: (
                              seen.update(pid=pid, model=cfg.get("model")) or object())), \
             patch.object(engine_pipeline, "PipelineEngine",
                          side_effect=lambda *a, **k: object()):
            engine_pipeline._make({"llm": router.OLLAMA_SERVICE})
        self.assertEqual(seen["model"], "qwen3:8b")

    def test_plugin_recommend_reports_the_capable_model(self):
        chosen = router.Candidate(router.OLLAMA_SERVICE, "qwen3:8b",
                                  "Ollama category default", True, "ok")
        with patch.object(model_router.router, "plan", return_value=[chosen]):
            result = model_router.run({"action": "recommend", "task": "coding"})
        self.assertTrue(result.startswith("status=done"), result)
        self.assertIn("qwen3:8b", result)

    def test_plugin_recommend_fails_honestly_when_nothing_qualifies(self):
        skipped = router.Candidate(router.OLLAMA_SERVICE, "llava:7b",
                                   "Ollama category default", False, "unknown vision")
        with patch.object(model_router.router, "plan", return_value=[skipped]):
            result = model_router.run({"action": "recommend", "task": "vision"})
        self.assertTrue(result.startswith("status=failed"), result)
        self.assertIn("no provider reports", result)


if __name__ == "__main__":
    unittest.main(verbosity=2)
