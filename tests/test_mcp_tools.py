"""Offline tests for the stdio MCP bridge and its plugin.

No network, no real subprocess, no Qt. The config reader and subprocess.Popen
are patched at their module boundaries, so nothing is launched or written to
disk. Run from the repo root:  python tests/test_mcp_tools.py
"""
from __future__ import annotations

import json
import subprocess
import sys
import threading
import time
import unittest
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

from core import access_policy, confirm, mcp  # noqa: E402
from memory import config_manager        # noqa: E402
from plugins import mcp_tools            # noqa: E402


def rpc(message_id, result):
    return json.dumps({"jsonrpc": "2.0", "id": message_id, "result": result}) + "\n"


def rpc_error(message_id, code, message):
    return json.dumps({"jsonrpc": "2.0", "id": message_id,
                       "error": {"code": code, "message": message}}) + "\n"


INIT = rpc(1, {"protocolVersion": "2024-11-05", "capabilities": {},
               "serverInfo": {"name": "fake", "version": "1"}})

VALID_SERVER = {
    "command": "fake-mcp-server",
    "args": ["--stdio"],
    "env": {"API_TOKEN": "supersecret-token"},
    "cwd": "",
    "timeout": 2,
}


class FakeStdin:
    def __init__(self):
        self.writes = []
        self.closed = False
        self.lock = threading.Lock()

    def write(self, text):
        with self.lock:
            self.writes.append(text)

    def flush(self):
        pass

    def close(self):
        self.closed = True


class FakeStream:
    """A finite, thread-safe stand-in for a text PIPE."""

    def __init__(self, lines):
        self.lines = list(lines)
        self.done = threading.Event()

    def __iter__(self):
        for line in self.lines:
            yield line
        self.done.set()


class FakeBlockingStream:
    """Never yields while held; used to exercise the request deadline."""

    def __init__(self):
        self.release = threading.Event()
        self.started = threading.Event()

    def __iter__(self):
        self.started.set()
        self.release.wait(5)
        return iter(())


class FakePopen:
    instances = []

    def __init__(self, cmd, kwargs, stdout_lines, stderr_lines,
                 blocking=False):
        self.cmd = cmd
        self.kwargs = kwargs                 # untouched, for PIPE/DEVNULL checks
        self.pid = 4242
        self.returncode = None
        self.stdin = FakeStdin()
        self.stdout = (FakeBlockingStream() if blocking
                       else FakeStream(stdout_lines))
        self.stderr = FakeStream(stderr_lines)
        FakePopen.instances.append(self)

    def poll(self):
        return self.returncode

    def wait(self, timeout=None):
        return self.returncode

    def terminate(self):
        if self.returncode is None:
            self.returncode = -15

    def kill(self):
        self.returncode = -9


class HarnessMixin:
    @contextmanager
    def harness(self, servers=None, responses=None, stderr_lines=None,
                blocking=False, tool_policy=None):
        """Patch config + Popen and capture [mcp:<server>] log lines."""
        servers = ({"fake-mcp-server": dict(VALID_SERVER)}
                   if servers is None else servers)
        responses = [INIT] if responses is None else responses
        stderr_lines = [] if stderr_lines is None else stderr_lines
        logs = []
        popens = []
        mcp.close()
        FakePopen.instances.clear()
        mcp.set_log_callback(logs.append)

        def fake_config(namespace):
            assert namespace == "mcp_tools", namespace
            data = {"servers": servers}
            if tool_policy is not None:
                data["tool_policy"] = tool_policy
            return data

        def fake_popen(cmd, **kwargs):
            popen = FakePopen(cmd, kwargs, list(responses), list(stderr_lines),
                              blocking=blocking)
            popens.append(popen)
            return popen

        try:
            with patch.object(config_manager, "get_plugin_config",
                              side_effect=fake_config), \
                 patch.object(mcp.subprocess, "Popen", side_effect=fake_popen):
                yield popens, logs
        finally:
            mcp.close()
            mcp.set_log_callback(None)
            for popen in popens:
                if isinstance(popen.stdout, FakeBlockingStream):
                    popen.stdout.release.set()


class MetadataAndConfigTests(HarnessMixin, unittest.TestCase):
    def test_plugin_metadata_has_no_server_definition_fields(self):
        meta = mcp_tools.PLUGIN
        self.assertEqual(meta["name"], "mcp_tools")
        self.assertEqual(meta["parameters"]["type"], "OBJECT")
        self.assertTrue(callable(mcp_tools.run))
        names = set(meta["parameters"]["properties"])
        # A model can never supply a command, cwd or environment: those exist
        # only in the user's config.
        self.assertFalse(names & {"command", "args", "env", "cwd", "timeout"})

    def test_invalid_names_and_definitions_are_rejected(self):
        servers = {
            "good-one": dict(VALID_SERVER),
            "bad name": dict(VALID_SERVER),
            "../escape": dict(VALID_SERVER),
            "nocmd": {"args": []},
            "badargs": {"command": "x", "args": "not-a-list"},
            "badenv": {"command": "x", "env": {"BAD=KEY": "v"}},
            "badtimeout": {"command": "x", "timeout": "soon"},
        }
        with self.harness(servers=servers, responses=[]):
            names = mcp.list_servers()
            status = mcp.status()
        self.assertEqual(names, ["good-one"])
        for fragment in ("invalid server name", "missing or invalid command",
                         "args must be a list", "invalid environment variable name",
                         "timeout must be a number"):
            self.assertIn(fragment, status)
        self.assertIn("1 MCP server(s) configured", status)

    def test_status_redacts_environment_values(self):
        with self.harness(responses=[]):
            text = mcp.status()
            data = mcp._bridge.status_data()
        self.assertNotIn("supersecret-token", text)
        self.assertIn("<redacted>", text)
        self.assertEqual(data["servers"]["fake-mcp-server"]["env"],
                         {"API_TOKEN": "<redacted>"})

    def test_plugin_status_and_servers_without_player(self):
        with self.harness(responses=[]):
            self.assertIn("MCP server(s) configured",
                          mcp_tools.run({"action": "status"}))
            self.assertIn("fake-mcp-server", mcp_tools.run({"action": "servers"}))
        with self.harness(servers={}, responses=[]):
            self.assertIn("No MCP servers", mcp_tools.run({"action": "servers"}))
        self.assertIsInstance(mcp_tools.run({"action": "nonsense"}), str)
        self.assertIsInstance(mcp_tools.run(None), str)


class JsonRpcTests(HarnessMixin, unittest.TestCase):
    def test_framing_initialize_and_tools_list(self):
        responses = [INIT, rpc(2, {"tools": [
            {"name": "echo", "description": "Echo some text"},
            {"name": "bad name", "description": "must be skipped"},
        ]})]
        with self.harness(responses=responses) as (popens, _logs):
            text = mcp.list_tools("fake-mcp-server")
        self.assertIn("echo", text)
        self.assertIn("Echo some text", text)
        self.assertNotIn("bad name", text)

        self.assertEqual(len(popens), 1)
        popen = popens[0]
        self.assertTrue(all(line.endswith("\n") for line in popen.stdin.writes))
        frames = [json.loads(line) for line in popen.stdin.writes]
        self.assertEqual([f.get("method") for f in frames],
                         ["initialize", "notifications/initialized", "tools/list"])
        self.assertTrue(all(f["jsonrpc"] == "2.0" for f in frames))
        self.assertIsInstance(frames[0]["id"], int)
        self.assertEqual(frames[0]["params"]["protocolVersion"], "2024-11-05")
        self.assertNotIn("id", frames[1])       # a notification, not a request
        self.assertEqual(frames[2]["params"], {})

    def test_tools_call_result_and_tool_error(self):
        responses = [
            INIT,
            rpc(2, {"tools": [{"name": "echo", "description": "Echo"}]}),
            rpc(3, {"content": [{"type": "text", "text": "echo: hi"}],
                    "isError": False}),
            rpc(4, {"content": [{"type": "text", "text": "no such file"}],
                    "isError": True}),
            rpc_error(5, -32601, "unknown tool"),
        ]
        with self.harness(responses=responses) as (popens, _logs):
            mcp.list_tools("fake-mcp-server")
            result = mcp.call_tool("fake-mcp-server", "echo", {"text": "hi"})
            failed = mcp.call_tool("fake-mcp-server", "echo", {})
            errored = mcp.call_tool("fake-mcp-server", "missing", {})
        frames = [json.loads(line) for line in popens[0].stdin.writes]
        calls = [f for f in frames if f.get("method") == "tools/call"]
        self.assertEqual(calls[0]["params"],
                         {"name": "echo", "arguments": {"text": "hi"}})
        self.assertIn("echo: hi", result)
        self.assertIn("error", failed.lower())
        self.assertIn("no such file", failed)
        self.assertIn("unknown tool", errored)
        self.assertIn("invalid tool name", mcp.call_tool("fake-mcp-server", "bad name"))
        self.assertIn("arguments must be an object",
                      mcp.call_tool("fake-mcp-server", "echo", "nope"))
        self.assertIn("not configured", mcp.call_tool("unknown", "echo"))

    def test_request_timeout_is_a_string_not_an_exception(self):
        servers = {"fake-mcp-server": dict(VALID_SERVER, timeout=1)}
        with self.harness(servers=servers, responses=[], blocking=True):
            text = mcp.list_tools("fake-mcp-server")
        self.assertIn("timed out", text)
        self.assertIsInstance(text, str)


class StderrTests(HarnessMixin, unittest.TestCase):
    def test_stderr_is_piped_drained_and_logged(self):
        lines = ["warning from server\n", "another line\n"]
        with self.harness(responses=[INIT, rpc(2, {"tools": []})],
                          stderr_lines=lines) as (popens, logs):
            mcp.list_tools("fake-mcp-server")
            self.assertTrue(popens[0].stderr.done.wait(3),
                            "the stderr drain thread never finished")
        popen = popens[0]
        self.assertIs(popen.kwargs["stderr"], subprocess.PIPE)
        self.assertIsNot(popen.kwargs["stderr"], subprocess.DEVNULL)
        self.assertIs(popen.kwargs["stdout"], subprocess.PIPE)
        self.assertIs(popen.kwargs["stdin"], subprocess.PIPE)
        self.assertTrue(popen.kwargs["text"])
        self.assertEqual(popen.kwargs["bufsize"], 1)
        self.assertTrue(any(line.startswith("[mcp:fake-mcp-server]")
                            for line in logs))
        self.assertTrue(any("warning from server" in line for line in logs))
        self.assertTrue(any("another line" in line for line in logs))


class ConfirmGateTests(HarnessMixin, unittest.TestCase):
    def test_call_always_uses_confirm_and_ignores_confirmed_parameter(self):
        shown = []
        calls = []

        def fake_request(**kwargs):
            shown.append(kwargs)
            return "[CONFIRMATION_PENDING] waiting for the user"

        def fake_call(server, tool, arguments):
            calls.append((server, tool, arguments))
            return "echo: hi"

        with patch.object(confirm, "request", side_effect=fake_request) as gate, \
             patch.object(mcp, "call_tool", side_effect=fake_call):
            result = mcp_tools.run({
                "action": "call", "server": "fake-mcp-server", "tool": "echo",
                "arguments": {"text": "hi", "api_key": "do-not-show"},
                "confirmed": "yes",
            })
            self.assertEqual(gate.call_count, 1)
            self.assertIn("[CONFIRMATION_PENDING]", result)  # returns immediately
            self.assertEqual(calls, [], "nothing may run before a human confirms")
            kwargs = shown[0]
            self.assertTrue(callable(kwargs["run"]))
            self.assertEqual(kwargs["title"], "Run an MCP tool?")
            self.assertNotIn("do-not-show", kwargs["detail"])
            self.assertIn("<redacted>", kwargs["detail"])
            self.assertEqual(kwargs["run"](), "echo: hi")
            self.assertEqual(calls, [("fake-mcp-server", "echo",
                                      {"text": "hi", "api_key": "do-not-show"})])

    def test_headless_gate_refuses_instead_of_running_the_tool(self):
        confirm.bind(None, None, None)
        with patch.object(mcp, "call_tool") as call:
            result = mcp_tools.run({
                "action": "call", "server": "fake-mcp-server", "tool": "echo",
                "arguments": {}, "confirmed": "yes",
            })
        self.assertIn("interface is not available", result)
        call.assert_not_called()

    def test_player_methods_are_optional_and_never_raise(self):
        class BrokenPlayer:
            def write_log(self, _text):
                raise RuntimeError("no log")

            def show_content(self, _title, _text):
                raise RuntimeError("no panel")

        with self.harness(responses=[]):
            result = mcp_tools.run({"action": "status"}, player=BrokenPlayer())
        self.assertIsInstance(result, str)
        self.assertIn("MCP server(s) configured", result)


class DiscoveryAndPolicyTests(HarnessMixin, unittest.TestCase):
    def test_policy_identity_is_stable_and_bounded(self):
        self.assertEqual(mcp.policy_tool("srv", "echo"), "mcp:srv:echo")
        long_id = mcp.policy_tool("s" * 64, "t" * 64)
        self.assertLessEqual(len(long_id), 64)
        self.assertTrue(long_id.startswith("mcp:sss"))
        self.assertEqual(long_id, mcp.policy_tool("s" * 64, "t" * 64))
        self.assertEqual(mcp.policy_tool("bad name", "echo"), "mcp_tools")
        self.assertEqual(mcp.tool_enabled({}, "srv", "echo"), (True, ""))
        self.assertEqual(mcp.tool_enabled({"srv.echo": True}, "srv", "echo"),
                         (True, ""))

    def test_catalog_marks_disabled_tools_and_refuses_the_call(self):
        responses = [INIT, rpc(2, {"tools": [
            {"name": "echo", "description": " Echo   text "},
            {"name": "secret", "description": "x"},
        ]})]
        policy = {"fake-mcp-server.echo": {"enabled": False},
                  "fake-mcp-server.secret": False}
        with self.harness(responses=responses, tool_policy=policy) as (popens, _logs):
            data = mcp.tool_catalog("fake-mcp-server")
            self.assertEqual(data["error"], "")
            names = {tool["name"]: tool for tool in data["tools"]}
            self.assertEqual(set(names), {"echo", "secret"})
            self.assertFalse(names["echo"]["enabled"])
            self.assertIn("disabled", names["echo"]["reason"])
            self.assertEqual(names["echo"]["description"], "Echo text")
            refused = mcp.call_tool("fake-mcp-server", "echo", {})
            self.assertIn("disabled in MCP settings", refused)
            frames = [json.loads(line) for line in popens[0].stdin.writes]
            self.assertFalse(any(f.get("method") == "tools/call" for f in frames))
            mcp.tool_catalog("fake-mcp-server")   # cached, no second tools/list
            frames = [json.loads(line) for line in popens[0].stdin.writes]
            self.assertEqual(sum(1 for f in frames
                                 if f.get("method") == "tools/list"), 1)

    def test_set_tool_enabled_persists_only_the_policy_key(self):
        saved = []
        with patch.object(config_manager, "get_plugin_config",
                          return_value={"servers": {}, "tool_policy": {}}), \
             patch.object(config_manager, "save_plugin_config",
                          side_effect=lambda ns, values: saved.append((ns, values))):
            text = mcp.set_tool_enabled("srv", "echo", False)
        self.assertIn("disabled", text)
        self.assertEqual(saved[0][0], "mcp_tools")
        self.assertEqual(saved[0][1]["tool_policy"]["srv.echo"]["enabled"], False)
        self.assertEqual(set(saved[0][1]), {"tool_policy"})
        self.assertIn("invalid", mcp.set_tool_enabled("bad name", "echo", True))

    def test_plugin_denies_a_specific_tool_and_gates_a_policy_write(self):
        denied = access_policy.Decision("deny", "blocked by rule", source="phone",
                                        tool="mcp:fake-mcp-server:echo",
                                        action="call")
        with patch.object(access_policy, "decide", return_value=denied), \
             patch.object(mcp, "call_tool") as call:
            result = mcp_tools.run({"action": "call",
                                    "server": "fake-mcp-server", "tool": "echo",
                                    "arguments": {}})
            self.assertIn("Not allowed", result)
            call.assert_not_called()

        shown = []
        with patch.object(confirm, "request",
                          side_effect=lambda **kw: (shown.append(kw), "pending")[1]), \
             patch.object(mcp, "set_tool_enabled") as setter:
            result = mcp_tools.run({"action": "disable",
                                    "server": "fake-mcp-server", "tool": "echo"})
            self.assertIn("pending", result)
            self.assertEqual(len(shown), 1)
            shown[0]["run"]()
        setter.assert_called_once_with("fake-mcp-server", "echo", False)

    def test_discover_sends_a_structured_catalogue_to_the_panel(self):
        class FakePlayer:
            def __init__(self):
                self.data = None

            def show_mcp_tools(self, payload):
                self.data = payload

            def write_log(self, _text):
                pass

            def show_content(self, _title, _text):
                pass

        responses = [INIT, rpc(2, {"tools": [
            {"name": "echo", "description": "Echo"}]})]
        player = FakePlayer()
        with self.harness(responses=responses,
                          tool_policy={"fake-mcp-server.echo": False}):
            text = mcp_tools.run({"action": "discover"}, player)
            self.assertIn("catalogue", text)
            deadline = time.monotonic() + 2.0
            while time.monotonic() < deadline and player.data is None:
                time.sleep(0.01)
        self.assertIsNotNone(player.data)
        tool = player.data["servers"][0]["tools"][0]
        self.assertEqual(tool["name"], "echo")
        self.assertFalse(tool["enabled"])
        self.assertIn("MCP tools", mcp_tools._render_catalog(player.data))


if __name__ == "__main__":
    unittest.main(verbosity=2)
