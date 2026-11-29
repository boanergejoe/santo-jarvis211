"""A minimal, deliberately boring Model Context Protocol client.

TRANSPORT
    One local subprocess per configured server, speaking newline-delimited
    JSON-RPC 2.0 over stdin/stdout. stderr is *always* piped and drained on a
    daemon thread; nothing is ever sent to DEVNULL. A reader thread puts parsed
    responses on a queue so request() can wait with a real deadline.

WHERE SERVERS COME FROM
    *Only* memory.config_manager.get_plugin_config("mcp_tools")["servers"].
    There is no API to pass a command/args/env from a tool call, so text coming
    out of a model can name a configured server and call one of its tools, but
    can never define a new server, change a command, or inject an environment
    variable. Names on both sides must match ^[A-Za-z0-9_-]{1,64}$.

FAILURE MODE
    Every public function returns a clear string (or an empty list for
    list_servers) instead of raising. A plugin must be able to call this module
    without wrapping it in its own exception net. Environment *values* are
    redacted from status output, logs and error strings.
"""
from __future__ import annotations

import hashlib
import json
import os
import queue
import re
import subprocess
import threading
import time
from typing import Any, Callable, Optional

from memory import config_manager

PLUGIN_NAMESPACE = "mcp_tools"
TOOL_POLICY_KEY = "tool_policy"   # {"server.tool": {"enabled": bool} | bool}
NAME_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
_ENV_KEY_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
PROTOCOL_VERSION = "2024-11-05"
DEFAULT_TIMEOUT = 30.0
MIN_TIMEOUT = 1.0
MAX_TIMEOUT = 300.0
_MAX_TEXT = 800

_log_callback: Optional[Callable[[str], None]] = None
_secrets: frozenset = frozenset()


def _valid_name(value: Any) -> bool:
    return isinstance(value, str) and bool(NAME_RE.fullmatch(value))


def policy_tool(server: Any, tool: Any) -> str:
    """Stable access-policy identity for one MCP tool.

    `access_policy` keeps tool names to 64 characters, so long server/tool
    pairs get a short deterministic suffix rather than a collision.
    """
    if not _valid_name(server) or not _valid_name(tool):
        return "mcp_tools"
    identity = f"mcp:{server}:{tool}"
    if len(identity) <= 64:
        return identity
    suffix = hashlib.sha1(identity.encode("utf-8")).hexdigest()[:11]
    return identity[:52] + ":" + suffix


def _read_tool_policy() -> dict:
    """Per-tool enablement from config. No server/tool is invented here."""
    try:
        cfg = config_manager.get_plugin_config(PLUGIN_NAMESPACE)
    except Exception:
        return {}
    value = cfg.get(TOOL_POLICY_KEY) if isinstance(cfg, dict) else None
    return dict(value) if isinstance(value, dict) else {}


def tool_enabled(policy: dict, server: str, tool: str) -> tuple[bool, str]:
    """One tool's state. Unknown tools are enabled; an invalid rule is ignored."""
    if not _valid_name(server) or not _valid_name(tool):
        return False, "invalid server or tool name"
    entry = (policy or {}).get(f"{server}.{tool}", None)
    if isinstance(entry, dict):
        if "enabled" in entry:
            value = bool(entry["enabled"])
            return value, "" if value else "disabled in MCP settings"
        return True, ""
    if isinstance(entry, bool):
        return entry, "" if entry else "disabled in MCP settings"
    return True, ""


def set_tool_enabled(server: Any, tool: Any, enabled: bool) -> str:
    """Persist one tool's enablement. Never raises; never touches other keys."""
    if not _valid_name(server) or not _valid_name(tool):
        return "MCP: invalid server or tool name (letters, digits, - or _ only)."
    try:
        policy = _read_tool_policy()
        key = f"{server}.{tool}"
        entry = dict(policy.get(key)) if isinstance(policy.get(key), dict) else {}
        entry["enabled"] = bool(enabled)
        policy[key] = entry
        config_manager.save_plugin_config(PLUGIN_NAMESPACE, {TOOL_POLICY_KEY: policy})
    except Exception as exc:
        return f"MCP: could not save the tool setting: {_scrub(exc)}"
    return (f"MCP tool {tool} on {server} is now "
            f"{'enabled' if enabled else 'disabled'}.")


def _clean_tools(server: str, result: dict) -> list[dict]:
    """Structured, bounded tools/list result. Invalid tool names are skipped."""
    tools = result.get("tools", []) if isinstance(result, dict) else []
    if not isinstance(tools, list):
        return []
    clean = []
    for item in tools:
        if not isinstance(item, dict) or not _valid_name(item.get("name")):
            _log(server, "skipped a tool with an invalid name")
            continue
        clean.append({
            "name": str(item["name"]),
            "description": " ".join(str(item.get("description") or "").split())[:240],
        })
    return clean


def set_log_callback(callback: Optional[Callable[[str], None]]) -> None:
    """Optional sink for [mcp:<server>] lines. None restores printing."""
    global _log_callback
    _log_callback = callback


def _scrub(text: Any) -> str:
    """Replace any configured environment value before text is shown or logged."""
    result = str(text)
    for secret in sorted(_secrets, key=len, reverse=True):
        if secret:
            result = result.replace(secret, "<redacted>")
    return result


def _log(server: str, message: str) -> None:
    line = f"[mcp:{server}] {_scrub(message)}"
    callback = _log_callback
    if callback is not None:
        try:
            callback(line)
            return
        except Exception:
            pass
    try:
        print(line, flush=True)
    except Exception:
        pass                      # logging must never break the bridge


def _parse_spec(spec: Any) -> tuple[Optional[dict], str]:
    """Validate one server definition. Returns (clean spec, '') or (None, why)."""
    if not isinstance(spec, dict):
        return None, "server definition must be an object"

    command = spec.get("command", "")
    if not isinstance(command, str) or not command.strip():
        return None, "missing or invalid command"

    args = spec.get("args", [])
    if args is None:
        args = []
    if not isinstance(args, list) or any(not isinstance(a, str) for a in args):
        return None, "args must be a list of strings"

    env_in = spec.get("env", {})
    if env_in is None:
        env_in = {}
    if not isinstance(env_in, dict):
        return None, "env must be an object"
    env = {}
    for key, value in env_in.items():
        if not isinstance(key, str) or not _ENV_KEY_RE.fullmatch(key):
            return None, f"invalid environment variable name {key!r}"
        if isinstance(value, (dict, list)) or value is None:
            return None, f"invalid value for environment variable {key}"
        env[key] = str(value)

    cwd = spec.get("cwd", "")
    if cwd is None:
        cwd = ""
    if not isinstance(cwd, str):
        return None, "cwd must be a string"

    timeout = spec.get("timeout", DEFAULT_TIMEOUT)
    try:
        timeout = float(timeout)
    except (TypeError, ValueError):
        return None, "timeout must be a number of seconds"
    if timeout != timeout or timeout <= 0:      # NaN or nonsense
        return None, "timeout must be a number of seconds"
    timeout = min(MAX_TIMEOUT, max(MIN_TIMEOUT, timeout))

    return {
        "command": command.strip(),
        "args": list(args),
        "env": env,
        "cwd": cwd.strip(),
        "timeout": timeout,
    }, ""


def _read_servers() -> tuple[dict, str]:
    """Read and validate server definitions. Config is the only source."""
    global _secrets
    try:
        cfg = config_manager.get_plugin_config(PLUGIN_NAMESPACE)
    except Exception as exc:
        return {}, f"could not read MCP settings: {exc}"
    if not isinstance(cfg, dict):
        return {}, "MCP settings are not an object"

    raw = cfg.get("servers", {})
    if raw is None:
        raw = {}
    if not isinstance(raw, dict):
        return {}, '"servers" must be an object'

    servers: dict[str, dict] = {}
    problems: list[str] = []
    for name, spec in raw.items():
        if not _valid_name(name):
            problems.append(f"invalid server name {name!r}")
            continue
        clean, error = _parse_spec(spec)
        if error:
            problems.append(f"{name}: {error}")
            continue
        servers[name] = clean

    _secrets = frozenset(
        value for spec in servers.values() for value in spec["env"].values()
        if len(value) >= 3)
    return servers, "; ".join(problems)


class _MCPError(Exception):
    """Internal, always converted to a string at the public boundary."""


class _Server:
    """One configured stdio server: process, reader thread, stderr drain."""

    def __init__(self, name: str, spec: dict):
        self.name = name
        self.spec = spec
        self.timeout = spec["timeout"]
        self.error = ""
        self._proc = None
        self._initialized = False
        self._queue: queue.Queue = queue.Queue()
        self._call_lock = threading.RLock()
        self._next_id = 0
        self.tools: list[dict] | None = None   # cached tools/list for this process

    # -- process ------------------------------------------------------------
    def start(self) -> str:
        """Launch and initialize if needed. '' on success, else an error string."""
        with self._call_lock:
            if self._proc is not None and self._initialized \
                    and self._proc.poll() is None:
                return ""
            self.close()
            env = os.environ.copy()
            env.update(self.spec["env"])
            command = [self.spec["command"]] + self.spec["args"]
            try:
                proc = subprocess.Popen(
                    command,
                    stdin=subprocess.PIPE,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,     # never DEVNULL: it is drained below
                    text=True,
                    bufsize=1,
                    cwd=self.spec["cwd"] or None,
                    env=env,
                )
            except Exception as exc:
                self.error = f"could not start {self.spec['command']!r}: {exc}"
                _log(self.name, self.error)
                return self.error

            self._proc = proc
            self._queue = queue.Queue()
            self.tools = None          # a fresh process may advertise fresh tools
            self.error = ""
            self._log_started(proc)
            threading.Thread(target=self._read_stdout, args=(proc,),
                             daemon=True, name=f"mcp-{self.name}-out").start()
            threading.Thread(target=self._drain_stderr, args=(proc,),
                             daemon=True, name=f"mcp-{self.name}-err").start()
            try:
                self.request("initialize", {
                    "protocolVersion": PROTOCOL_VERSION,
                    "capabilities": {},
                    "clientInfo": {"name": "S.A.N.T.O", "version": "1.0"},
                })
                self._write({"jsonrpc": "2.0", "method": "notifications/initialized",
                             "params": {}})
                self._initialized = True
                _log(self.name, "initialized")
            except _MCPError as exc:
                self.error = str(exc)
                _log(self.name, self.error)
                self.close()
                return self.error
        return ""

    def _log_started(self, proc) -> None:
        _log(self.name, f"started {self.spec['command']} "
                        f"({' '.join(self.spec['args'])})"
                        f"{' in ' + self.spec['cwd'] if self.spec['cwd'] else ''}"
                        f" pid={getattr(proc, 'pid', '?')}")

    def close(self) -> None:
        """Stop the process and release any waiter."""
        proc, self._proc = self._proc, None
        self._initialized = False
        if proc is None:
            return
        for stream in (getattr(proc, "stdin", None),):
            if stream is not None:
                try:
                    stream.close()
                except Exception:
                    pass
        try:
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=1)
                except Exception:
                    proc.kill()
        except Exception:
            pass
        self._queue.put(("closed", proc))     # wake request() with a clear error

    def connected(self) -> bool:
        proc = self._proc
        return bool(proc is not None and self._initialized
                    and proc.poll() is None)

    # -- threads ------------------------------------------------------------
    def _read_stdout(self, proc) -> None:
        stream = proc.stdout
        try:
            for line in stream or ():
                line = line.strip()
                if not line:
                    continue
                try:
                    message = json.loads(line)
                except Exception:
                    _log(self.name, "ignored a non-JSON line on stdout")
                    continue
                if isinstance(message, dict) and "id" in message:
                    self._queue.put(message)
                else:
                    _log(self.name, "ignored a server notification on stdout")
        except Exception as exc:
            _log(self.name, f"stdout reader stopped: {exc}")
        finally:
            self._queue.put(("closed", proc))

    def _drain_stderr(self, proc) -> None:
        try:
            for line in proc.stderr or ():
                line = line.rstrip("\r\n")
                if line:
                    _log(self.name, line)
        except Exception as exc:
            _log(self.name, f"stderr reader stopped: {exc}")

    # -- JSON-RPC -----------------------------------------------------------
    def _write(self, payload: dict) -> None:
        proc = self._proc
        if proc is None or proc.stdin is None:
            raise _MCPError("server is not running")
        try:
            proc.stdin.write(json.dumps(payload, ensure_ascii=False) + "\n")
            proc.stdin.flush()
        except Exception as exc:
            raise _MCPError(f"could not write to server: {exc}")

    def request(self, method: str, params: dict) -> dict:
        self._next_id += 1
        request_id = self._next_id
        self._write({"jsonrpc": "2.0", "id": request_id,
                     "method": method, "params": params})
        deadline = time.monotonic() + self.timeout
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise _MCPError(f"{method} timed out after {self.timeout:g}s")
            try:
                item = self._queue.get(timeout=remaining)
            except queue.Empty:
                raise _MCPError(f"{method} timed out after {self.timeout:g}s")
            if isinstance(item, tuple) and item[0] == "closed":
                if item[1] is self._proc:
                    raise _MCPError(f"server closed during {method}")
                continue                     # stale signal from an older process
            if not isinstance(item, dict) or item.get("id") != request_id:
                continue                     # a response to another request
            if "error" in item:
                error = item["error"]
                if isinstance(error, dict):
                    error = f"{error.get('code', '?')}: {error.get('message', error)}"
                raise _MCPError(f"{method} failed: {error}")
            result = item.get("result", {})
            return result if isinstance(result, dict) else {"value": result}


class _Bridge:
    """Process-wide cache of server sessions, guarded by one re-entrant lock."""

    def __init__(self):
        self._lock = threading.RLock()
        self._sessions: dict[str, _Server] = {}
        self._servers: dict[str, dict] = {}
        self._config_error = ""

    def _refresh(self) -> tuple[dict, str]:
        self._servers, self._config_error = _read_servers()
        return self._servers, self._config_error

    def _session(self, name: Any) -> tuple[Optional[_Server], str]:
        if not _valid_name(name):
            return None, "invalid server name (use letters, digits, - or _)"
        servers, config_error = self._refresh()
        spec = servers.get(name)
        if spec is None:
            if config_error:
                return None, config_error
            return None, (f"MCP server '{name}' is not configured; "
                          "no server was defined from the request")
        session = self._sessions.get(name)
        if session is not None and session.spec != spec:
            session.close()
            self._sessions.pop(name, None)
            session = None
        if session is None:
            session = _Server(name, spec)
            self._sessions[name] = session
        return session, ""

    def status_data(self) -> dict:
        with self._lock:
            servers, config_error = self._refresh()
            items = {}
            for name, spec in sorted(servers.items()):
                session = self._sessions.get(name)
                if session is not None and session.spec != spec:
                    session.close()
                    self._sessions.pop(name, None)
                    session = None
                items[name] = {
                    "command": spec["command"],
                    "args": list(spec["args"]),
                    "cwd": spec["cwd"],
                    "timeout": spec["timeout"],
                    "env": {key: "<redacted>" for key in spec["env"]},
                    "connected": bool(session and session.connected()),
                    "tools": (len(session.tools)
                              if session is not None and session.tools is not None
                              else 0),
                    "error": _scrub(session.error) if session else "",
                }
            return {
                "configured": len(items),
                "connected": sum(1 for item in items.values() if item["connected"]),
                "servers": items,
                "error": _scrub(config_error),
            }

    def list_servers(self) -> list[str]:
        with self._lock:
            servers, _ = self._refresh()
            return sorted(servers)

    def list_tools(self, server: Any) -> str:
        with self._lock:
            session, error = self._session(server)
            if error:
                return f"MCP: {_scrub(error)}"
            error = session.start()
            if error:
                return f"MCP server '{server}' could not start: {_scrub(error)}"
            try:
                result = session.request("tools/list", {})
            except _MCPError as exc:
                return f"MCP tools/list failed: {_scrub(exc)}"
            tools = result.get("tools", [])
            if not isinstance(tools, list):
                return f"MCP server '{server}' returned an invalid tools list."
            clean = []
            for tool in tools:
                if not isinstance(tool, dict) or not _valid_name(tool.get("name")):
                    _log(session.name, "skipped a tool with an invalid name")
                    continue
                clean.append(tool)
            if not clean:
                return f"MCP server '{server}' has no tools available."
            lines = [f"{t['name']}: {str(t.get('description', '')).strip()[:120]}"
                     for t in clean]
            return f"Tools on {server}: " + "; ".join(lines)

    def tool_catalog(self, server: Any) -> dict:
        """Structured discovery: name, description and enabled state per tool."""
        name = str(server or "")
        with self._lock:
            session, error = self._session(server)
            if error:
                return {"server": name, "tools": [], "error": _scrub(error)}
            error = session.start()
            if error:
                return {"server": name, "tools": [],
                        "error": f"could not start {_scrub(error)}"}
            if session.tools is None:
                try:
                    result = session.request("tools/list", {})
                except _MCPError as exc:
                    return {"server": name, "tools": [],
                            "error": f"tools/list failed: {_scrub(exc)}"}
                session.tools = _clean_tools(session.name, result)
            policy = _read_tool_policy()
            items = []
            for entry in session.tools:
                allowed, reason = tool_enabled(policy, name, entry["name"])
                items.append({**entry, "enabled": allowed, "reason": reason})
            return {"server": name, "tools": items, "error": ""}

    def call_tool(self, server: Any, tool: Any, arguments: Any = None) -> str:
        if not _valid_name(tool):
            return "MCP: invalid tool name (use letters, digits, - or _)"
        allowed, reason = tool_enabled(_read_tool_policy(), str(server or ""),
                                       str(tool))
        if not allowed:
            return (f"MCP tool '{tool}' on '{server}' is {reason}; "
                    "nothing was called.")
        if arguments is None:
            arguments = {}
        if not isinstance(arguments, dict):
            return "MCP: tool arguments must be an object"
        with self._lock:
            session, error = self._session(server)
            if error:
                return f"MCP: {_scrub(error)}"
            error = session.start()
            if error:
                return f"MCP server '{server}' could not start: {_scrub(error)}"
            try:
                result = session.request("tools/call", {
                    "name": tool,
                    "arguments": arguments,
                })
            except _MCPError as exc:
                return f"MCP tools/call failed: {_scrub(exc)}"
            return _format_result(result)

    def close(self) -> str:
        with self._lock:
            count = len(self._sessions)
            for session in list(self._sessions.values()):
                session.close()
            self._sessions.clear()
            return f"Closed {count} MCP server connection(s)."


def _format_result(result: dict) -> str:
    """Turn an MCP CallToolResult into one short spoken string."""
    parts = []
    content = result.get("content", [])
    if isinstance(content, list):
        for item in content:
            if isinstance(item, dict) and isinstance(item.get("text"), str):
                parts.append(item["text"])
            elif isinstance(item, str):
                parts.append(item)
    text = "\n".join(parts).strip()
    if not text and result.get("structuredContent") is not None:
        try:
            text = json.dumps(result["structuredContent"], ensure_ascii=False)
        except Exception:
            text = ""
    if not text:
        text = "the tool returned no text"
    prefix = "The tool reported an error: " if result.get("isError") else ""
    return _scrub(prefix + text)[:_MAX_TEXT]


_bridge = _Bridge()


# -- public API: no exceptions, no secrets, no server definitions accepted ----

def status() -> str:
    """Short, redacted snapshot of configured and connected servers."""
    try:
        data = _bridge.status_data()
    except Exception as exc:
        return f"MCP status unavailable: {_scrub(exc)}"
    parts = [f"{data['configured']} MCP server(s) configured, "
             f"{data['connected']} connected."]
    if data["error"]:
        parts.append(f"Config problem: {data['error']}")
    for name, info in data["servers"].items():
        line = f"{name}: {'connected' if info['connected'] else 'not connected'} ({info['command']})"
        if info["env"]:
            line += " env " + ", ".join(f"{k}=<redacted>" for k in info["env"]) \
                    + " (values redacted)"
        if info["error"]:
            line += " - " + info["error"]
        parts.append(line)
    return " ".join(parts)


def list_servers() -> list[str]:
    """Configured server names, sorted. Empty when none are configured."""
    try:
        return _bridge.list_servers()
    except Exception as exc:
        _log("bridge", f"list_servers failed: {_scrub(exc)}")
        return []


def list_tools(server: str) -> str:
    """Short description of one server's tools, or a clear error string."""
    try:
        return _bridge.list_tools(server)
    except Exception as exc:
        return f"MCP tools/list failed: {_scrub(exc)}"


def tool_catalog(server: str) -> dict:
    """Structured tool list for one configured server. Never raises."""
    try:
        return _bridge.tool_catalog(server)
    except Exception as exc:
        return {"server": str(server or ""), "tools": [],
                "error": f"MCP tools/list failed: {_scrub(exc)}"}


def catalog() -> dict:
    """Structured snapshot for the HUD: servers, tools and config problems."""
    try:
        data = _bridge.status_data()
        servers = []
        for name, info in data["servers"].items():
            found = _bridge.tool_catalog(name)
            servers.append({
                "name": name, "command": info["command"],
                "connected": info["connected"],
                "tools": found["tools"], "error": found["error"],
            })
        return {"servers": servers, "error": data["error"]}
    except Exception as exc:
        return {"servers": [], "error": f"MCP catalog unavailable: {_scrub(exc)}"}


def call_tool(server: str, tool: str, arguments: dict | None = None) -> str:
    """Call one configured tool. Never raises; returns a short result string."""
    try:
        return _bridge.call_tool(server, tool, arguments)
    except Exception as exc:
        return f"MCP tools/call failed: {_scrub(exc)}"


def close() -> str:
    """Close every cached server connection. Safe to call repeatedly."""
    try:
        return _bridge.close()
    except Exception as exc:
        return f"Could not close MCP connections: {_scrub(exc)}"
