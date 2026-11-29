"""Local network audit: real facts only.

Reference: lib/services/network_audit_service.dart.  That service guesses a
private IP when enumeration fails, invents a MAC/vendor/gateway and a 0-100
"security score", and returns a canned baseline report on any error.  None of
that is a fact about this machine, so it is deliberately omitted here.  This
plugin reports only what psutil and local OS commands actually return, says
"not available" for anything it cannot read, and never opens a connection
unless the caller explicitly asks for reachability checks.
"""
import platform
import re
import socket
import subprocess
import time

from plugins._presentation import show_triage

PLUGIN = {
    "name": "network_audit",
    "description": (
        "Report real local network facts: interfaces, IP addresses, default gateway "
        "and Wi-Fi SSID when a local source provides one. Use for 'audit my network' "
        "or 'what is my IP'. Does not scan devices, assign a security score, or "
        "contact the internet unless check_reachability is requested."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "check_reachability": {
                "type": "BOOLEAN",
                "description": "If true, do quick TCP checks to well-known public hosts.",
            },
        },
        "required": [],
    },
}

# Fixed, well-known hosts.  No caller-supplied address is probed, so this can
# never be turned into a LAN scanner by a phrasing in a voice command.
_WELL_KNOWN = ("one.one.one.one", "dns.google")
_PORT = 443
_TIMEOUT_S = 1.5


def _flag(value):
    if isinstance(value, bool):
        return value
    return str(value or "").lower() in ("true", "yes", "1", "on")


def _addresses():
    try:
        import psutil
        return dict(psutil.net_if_addrs() or {})
    except Exception as exc:
        print(f"[network_audit] could not read interfaces: {exc}")
        return {}


def _stats():
    try:
        import psutil
        return dict(psutil.net_if_stats() or {})
    except Exception:
        return {}


def _gateway():
    """Default gateway from a local OS command, or '' when not discoverable."""
    system = platform.system()
    if system == "Windows":
        cmd = ["netsh", "interface", "ipv4", "show", "config"]
    elif system == "Darwin":
        cmd = ["route", "-n", "get", "default"]
    else:
        cmd = ["ip", "route"]
    try:
        out = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                             text=True, timeout=3, check=False)
        text = out.stdout or ""
    except Exception as exc:
        print(f"[network_audit] gateway lookup unavailable: {exc}")
        return ""
    if system == "Darwin":
        m = re.search(r"^\s*gateway:\s*(\S+)", text, re.M)
    elif system == "Windows":
        m = re.search(r"Default Gateway[^:]*:\s*(\d+\.\d+\.\d+\.\d+)", text)
    else:
        m = re.search(r"^default via (\S+)", text, re.M)
    return m.group(1) if m else ""


def _ssid():
    """Wi-Fi SSID only where the OS exposes it locally; '' means unavailable."""
    if platform.system() != "Windows":
        return ""
    try:
        out = subprocess.run(["netsh", "wlan", "show", "interfaces"],
                             stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                             text=True, timeout=3, check=False)
        text = out.stdout or ""
    except Exception as exc:
        print(f"[network_audit] SSID lookup unavailable: {exc}")
        return ""
    m = re.search(r"^\s*SSID\s*:\s*(.+?)\s*$", text, re.M)
    return m.group(1).strip() if m and m.group(1).strip() else ""


def _probe(host):
    """Measured TCP reachability to one well-known host. No guesswork."""
    started = time.monotonic()
    try:
        with socket.create_connection((host, _PORT), timeout=_TIMEOUT_S):
            return {"host": host, "reachable": True,
                    "ms": round((time.monotonic() - started) * 1000, 1)}
    except Exception:
        return {"host": host, "reachable": False, "ms": None}


def _finding(heading, detail, severity="note", quote="", suggestion=""):
    return {"heading": heading, "detail": detail, "severity": severity,
            "quote": quote, "suggestion": suggestion}


def run(parameters: dict, player=None, session_memory=None) -> str:
    try:
        params = parameters or {}
        do_check = _flag(params.get("check_reachability", False))

        addrs = _addresses()
        stats = _stats()
        findings = []
        if not addrs:
            findings.append(_finding("Interfaces", "psutil did not return any network interfaces."))
        for name in sorted(addrs)[:12]:
            lines = []
            for addr in addrs[name][:8]:
                value = str(getattr(addr, "address", "") or "")
                family = str(getattr(addr, "family", "") or "").replace("AddressFamily.", "")
                if value:
                    lines.append(f"{family}: {value}")
            up = getattr(stats.get(name), "isup", None)
            state = "up" if up is True else ("down" if up is False else "state unknown")
            findings.append(_finding("Interface: %s" % name[:60],
                                     "%s; %s" % (state, ", ".join(lines) or "no addresses reported")))

        gateway = _gateway()
        findings.append(_finding("Default gateway", gateway or "not discovered by a local source"))
        ssid = _ssid()
        findings.append(_finding("Wi-Fi SSID", ssid or "not available locally"))

        if do_check:
            for result in [_probe(h) for h in _WELL_KNOWN]:
                if result["reachable"]:
                    detail = "TCP %d reachable, %s ms (measured)." % (
                        _PORT, result["ms"])
                    severity = "note"
                else:
                    detail = "TCP %d did not connect within %.1f s." % (
                        _PORT, _TIMEOUT_S)
                    severity = "caution"
                findings.append(_finding("Reachability: %s" % result["host"], detail, severity))
        else:
            findings.append(_finding("Reachability",
                                     "Not requested; no connection was opened."))

        summary = (
            "%d interface(s) reported. Default gateway: %s. Wi-Fi SSID: %s. "
            "Reachability checks: %s."
            % (len(addrs), gateway or "not discovered", ssid or "not available locally",
               "done" if do_check else "not requested")
        )
        show_triage(player, "Network audit", summary, findings)

        return ("Sir, %d network interfaces; gateway %s; SSID %s. Reachability %s."
                % (len(addrs), gateway or "not discovered",
                   ssid or "unavailable", "checked" if do_check else "not requested"))
    except Exception as exc:
        print(f"[network_audit] failed: {type(exc).__name__}: {exc}")
        return "Sir, the network audit could not complete: %s" % exc
