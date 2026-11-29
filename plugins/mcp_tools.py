"""Talk to locally configured MCP servers through the S.A.N.T.O confirmation gate.

This plugin never defines a server. Server commands, arguments, working
directories and environment variables come only from
config_manager.get_plugin_config("mcp_tools")["servers"] — see core/mcp.py.
A voice command can only name a configured server and one of its tools.

Every tool call is parked behind core.confirm.request. There is no "confirmed"
parameter, no remembered approval and no way for the model to approve its own
request: the on-screen button is the only thing that runs the callable.
"""
from __future__ import annotations

import re
import threading
import time

from core import confirm, mcp

PLUGIN = {
    "name": "mcp_tools",
    "description": (
        "Inspect and call tools on MCP servers configured by the user on this "
        "machine. Use for 'MCP status', 'list MCP servers', 'list tools on <server>' "
        "or 'call <tool> on <server>'. Tool calls always need an on-screen "
        "confirmation. This plugin cannot add, edit or define MCP servers, and "
        "must not be used for ordinary file, app or web tasks."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {
                "type": "STRING",
                "description": "One of: status, servers, tools, call.",
            },
            "server": {
                "type": "STRING",
                "description": "Name of a configured MCP server, for tools and call.",
            },
            "tool": {
                "type": "STRING",
                "description": "Name of a tool on that server, for call.",
            },
            "arguments": {
                "type": "OBJECT",
                "description": "JSON object of arguments for the tool, for call.",
            },
        },
        "required": ["action"],
    },
}

_SENSITIVE = re.compile(r"(key|token|secret|password|passwd|credential|auth)", re.I)


def _log(player, text: str) -> None:
    if player is None:
        return
    try:
        player.write_log(f"S.A.N.T.O: {text}")
    except Exception:
        pass


def _show(player, title: str, text: str) -> None:
    if player is not None:
        try:
            player.show_content(title, text)
        except Exception:
            pass
    _log(player, text)


def _short(text: str, limit: int = 240) -> str:
    flat = " ".join(str(text).split())
    return flat if len(flat) <= limit else flat[:limit - 1] + "…"


def _safe_arguments(arguments: dict) -> dict:
    """A copy safe to put on a confirmation banner; the real call uses the original."""
    safe = {}
    for key, value in arguments.items():
        safe[str(key)] = "<redacted>" if _SENSITIVE.search(str(key)) else value
    return safe


def _background(fn, *args) -> None:
    threading.Thread(target=fn, args=args, daemon=True,
                     name="mcp-tools-list").start()


def run(parameters: dict, player=None, session_memory=None) -> str:
    try:
        params = parameters if isinstance(parameters, dict) else {}
        action = str(params.get("action", "status") or "status").strip().lower()

        if action == "status":
            text = mcp.status()
            _show(player, "MCP status", text)
            return _short(text)

        if action == "servers":
            names = mcp.list_servers()
            text = ("Configured MCP servers: " + ", ".join(names) + "."
                    if names else
                    "No MCP servers are configured yet; add them under plugin "
                    "settings for mcp_tools.")
            _show(player, "MCP servers", text)
            return _short(text)

        if action == "tools":
            server = str(params.get("server", "") or "").strip()
            if not server:
                return "Which configured MCP server should I list tools for?"
            result_box = {}

            def _list(name=server):
                result_box["text"] = mcp.list_tools(name)
                _show(player, f"MCP tools - {name}", result_box["text"])

            _background(_list)       # startup + tools/list can take seconds
            return f"Checking the tools on {server}; the list will appear shortly."

        if action == "call":
            server = str(params.get("server", "") or "").strip()
            tool = str(params.get("tool", "") or "").strip()
            if not server or not tool:
                return "I need both a configured MCP server and a tool name to call."
            arguments = params.get("arguments", {})
            if arguments is None:
                arguments = {}
            if not isinstance(arguments, dict):
                return "MCP tool arguments must be an object."

            # A fresh key every time: a late CONFIRM from an earlier request can
            # never authorize a different tool call.
            key = f"mcp:{server}:{tool}:{time.monotonic_ns()}"
            shown = _safe_arguments(arguments)
            detail = (f"Call tool '{tool}' on MCP server '{server}' "
                      f"with arguments {_short(str(shown), 160)}.")

            def _do(s=server, t=tool, a=arguments):
                try:
                    return mcp.call_tool(s, t, a)
                except Exception as exc:      # belt and braces: mcp already guards
                    return f"MCP tool call failed: {exc}"

            # Always the gate. A `confirmed` parameter from the model is ignored.
            return confirm.request(
                key=key,
                title="Run an MCP tool?",
                detail=detail,
                run=_do,
            )

        return "Unknown MCP action. I can do status, servers, tools or call."

    except Exception as exc:
        return f"MCP tools failed: {_short(str(exc), 160)}"
