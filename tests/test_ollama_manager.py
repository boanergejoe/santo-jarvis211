"""Offline tests for the local Ollama model manager.

No Ollama process, no network, no model download. urllib is patched at the
module boundary; config writes are captured in memory.
Run: python tests/test_ollama_manager.py
"""
from __future__ import annotations

import io
import json
import sys
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

from core import ollama  # noqa: E402
from memory import config_manager  # noqa: E402
from plugins import ollama_manager  # noqa: E402


class Response(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()
        return False


def fake_urlopen(routes):
    """Return a urlopen stand-in keyed by (method, path)."""
    def opener(req, timeout=None):
        key = (req.method, req.full_url.replace(ollama.DEFAULT_BASE_URL, "", 1))
        body = routes.get(key, routes.get(("*", req.full_url), b"{}"))
        return Response(body)
    return opener


class ConfigTests(unittest.TestCase):
    def test_default_endpoint_uses_ipv4_loopback_and_drops_v1(self):
        with patch.object(config_manager, "get_plugin_config",
                          return_value={"base_url": "http://127.0.0.1:11434/v1/"}):
            self.assertEqual(ollama.endpoint("/api/tags"),
                             "http://127.0.0.1:11434/api/tags")

    def test_remote_host_refused_until_explicitly_allowed(self):
        with patch.object(config_manager, "get_plugin_config",
                          return_value={"base_url": "http://example.com:11434"}):
            with self.assertRaises(ollama.OllamaError):
                ollama.endpoint("/api/tags")
        with patch.object(config_manager, "get_plugin_config",
                          return_value={"base_url": "http://example.com:11434",
                                        "local_only": False}):
            self.assertEqual(ollama.endpoint("/api/tags"),
                             "http://example.com:11434/api/tags")

    def test_save_config_only_stores_whitelisted_parameters(self):
        written = {}
        with patch.object(config_manager, "get_plugin_config", return_value={}), \
             patch.object(config_manager, "save_plugin_config",
                          side_effect=lambda ns, vals: written.update(vals)):
            ollama.save_config({"parameters": {"temperature": 0.4, "api_key": "secret"},
                                "timeout": 2.5})
        self.assertEqual(written["parameters"], {"temperature": 0.4})
        self.assertEqual(written["timeout"], 2.5)
        self.assertNotIn("secret", str(written))


class ApiTests(unittest.TestCase):
    def test_models_parses_installed_list(self):
        body = json.dumps({"models": [{
            "name": "qwen3:8b", "size": 123, "modified_at": "2026-01-01T00:00:00Z",
            "digest": "abc", "details": {"family": "qwen3",
                                         "parameter_size": "8B",
                                         "quantization_level": "Q4_K_M"}}]}).encode()
        with patch.object(config_manager, "get_plugin_config", return_value={}), \
             patch.object(ollama, "_urlopen", fake_urlopen({("GET", "/api/tags"): body})):
            rows = ollama.models()
        self.assertEqual(rows[0]["name"], "qwen3:8b")
        self.assertEqual(rows[0]["family"], "qwen3")
        self.assertEqual(rows[0]["quantization"], "Q4_K_M")

    def test_missing_capabilities_are_unknown_not_yes(self):
        with patch.object(config_manager, "get_plugin_config", return_value={}), \
             patch.object(ollama, "_urlopen",
                          fake_urlopen({("POST", "/api/show"): b'{"details":{}}'})):
            caps = ollama.capabilities("qwen3:8b")
        self.assertEqual(caps, {"tools": None, "vision": None, "structured": None})

    def test_reported_capabilities_are_used(self):
        body = b'{"capabilities":["completion","tools","vision"]}'
        with patch.object(config_manager, "get_plugin_config", return_value={}), \
             patch.object(ollama, "_urlopen",
                          fake_urlopen({("POST", "/api/show"): body})):
            caps = ollama.capabilities("llava:7b")
        self.assertTrue(caps["tools"])
        self.assertTrue(caps["vision"])
        # The list is authoritative: no structured/json entry means no.
        self.assertFalse(caps["structured"])

    def test_pull_requires_an_explicit_success_line(self):
        route = {("POST", "/api/pull"): (
            b'{"status":"pulling manifest"}\n'
            b'{"status":"downloading","completed":10}\n'
            b'{"status":"success"}\n')}
        progress = []
        with patch.object(config_manager, "get_plugin_config", return_value={}), \
             patch.object(ollama, "_urlopen", fake_urlopen(route)):
            final = ollama.pull("qwen3:8b", progress.append)
        self.assertEqual(final["status"], "success")
        self.assertEqual(len(progress), 3)

        route[("POST", "/api/pull")] = b'{"status":"pulling manifest"}\n'
        with patch.object(config_manager, "get_plugin_config", return_value={}), \
             patch.object(ollama, "_urlopen", fake_urlopen(route)):
            with self.assertRaises(ollama.OllamaError):
                ollama.pull("qwen3:8b")

    def test_delete_sends_the_model_name(self):
        seen = []
        def opener(req, timeout=None):
            seen.append((req.method, json.loads(req.data.decode())))
            return Response(b"{}")
        with patch.object(config_manager, "get_plugin_config", return_value={}), \
             patch.object(ollama, "_urlopen", opener):
            self.assertTrue(ollama.delete("qwen3:8b"))
        self.assertEqual(seen, [("DELETE", {"name": "qwen3:8b"})])

    def test_set_default_updates_provider_model(self):
        provider = {}
        plugin = {}
        with patch.object(config_manager, "get_plugin_config", return_value={}), \
             patch.object(ollama, "models", return_value=[{"name": "qwen3:8b"}]), \
             patch.object(config_manager, "save_plugin_config",
                          side_effect=lambda ns, vals: plugin.update(vals)), \
             patch.object(config_manager, "save_provider_config",
                          side_effect=lambda pid, vals: provider.update(vals)):
            ollama.set_default("general", "qwen3:8b")
        self.assertEqual(plugin["defaults"]["general"], "qwen3:8b")
        self.assertEqual(provider["model"], "qwen3:8b")


class EmbeddingTests(unittest.TestCase):
    def test_embed_batches_through_the_current_api(self):
        body = json.dumps({"model": "nomic-embed-text",
                           "embeddings": [[0.1, 0.2], [0.3, 0.4]]}).encode()
        with patch.object(config_manager, "get_plugin_config",
                          return_value={"defaults": {"embeddings": "nomic-embed-text"}}), \
             patch.object(ollama, "_urlopen",
                          fake_urlopen({("POST", "/api/embed"): body})):
            result = ollama.embed(["first", "second"])
        self.assertEqual(result["backend"], "ollama")
        self.assertEqual(result["model"], "nomic-embed-text")
        self.assertEqual(len(result["embeddings"]), 2)

    def test_embed_falls_back_only_on_a_missing_route(self):
        calls = []

        def opener(req, timeout=None):
            calls.append(req.full_url.rsplit("/", 1)[-1])
            if req.full_url.endswith("/api/embed"):
                raise HTTPError(req.full_url, 404, "missing", None, Response(b"{}"))
            return Response(b'{"embedding":[1,0,0]}')

        with patch.object(config_manager, "get_plugin_config",
                          return_value={"defaults": {"embeddings": "nomic-embed-text"}}), \
             patch.object(ollama, "_urlopen", opener):
            result = ollama.embed(["first", "second"])
        self.assertEqual(calls, ["embed", "embeddings", "embeddings"])
        self.assertEqual(len(result["embeddings"]), 2)

    def test_embed_without_a_model_fails_honestly(self):
        with patch.object(config_manager, "get_plugin_config", return_value={}):
            with self.assertRaises(ollama.OllamaError) as ctx:
                ollama.embed(["first"])
        self.assertIn("no embedding model", str(ctx.exception))

    def test_a_server_error_is_not_mistaken_for_a_missing_route(self):
        def opener(req, timeout=None):
            raise HTTPError(req.full_url, 500, "broken", None, Response(b"{}"))

        with patch.object(config_manager, "get_plugin_config",
                          return_value={"defaults": {"embeddings": "nomic-embed-text"}}), \
             patch.object(ollama, "_urlopen", opener):
            with self.assertRaises(ollama.OllamaError) as ctx:
                ollama.embed(["first"])
        self.assertIn("HTTP 500", str(ctx.exception))


class PluginTests(unittest.TestCase):
    def test_read_reports_unreachable_without_raising(self):
        info = {"base_url": ollama.DEFAULT_BASE_URL, "host": "127.0.0.1",
                "local_only": True, "timeout": 3.0, "reachable": False,
                "models": 0, "loaded": 0, "defaults": {}, "parameters": {}}
        with patch.object(ollama, "status", return_value=info):
            result = ollama_manager.run({"action": "status"})
        self.assertTrue(result.startswith("status=done"), result)

    def test_delete_requires_a_fresh_confirmation(self):
        gates = []
        def fake_request(**kw):
            gates.append(kw)
            return "[CONFIRMATION_PENDING] confirm on screen"
        with patch.object(ollama_manager.confirm, "request", side_effect=fake_request), \
             patch.object(ollama_manager.ollama, "delete") as delete:
            result = ollama_manager.run(
                {"action": "delete", "model": "qwen3:8b", "confirmed": "yes"})
            self.assertIn("CONFIRMATION_PENDING", result)
            delete.assert_not_called()
            self.assertEqual(len(gates), 1)
            self.assertTrue(gates[0]["key"].startswith("ollama-delete:"))
            self.assertIn("Delete", gates[0]["title"])
            gates[0]["run"]()
            delete.assert_called_once_with("qwen3:8b")


if __name__ == "__main__":
    unittest.main(verbosity=2)
