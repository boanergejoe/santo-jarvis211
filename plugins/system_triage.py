"""System triage from real local readings.

Reference: lib/services/system_diagnostics_service.dart and
charging_telemetry_service.dart.  Those return canned battery voltage,
wattage and temperature values when the native Android channel is missing;
none of those invented facts are ported.  Here, every number comes from
actions.system_monitor.get_system_status, psutil, or the OS battery sensor.
Missing sensors are reported as "not available", never as a fake alert, and
there is no overall score.
"""
from plugins._presentation import show_triage

PLUGIN = {
    "name": "system_triage",
    "description": (
        "Give a triage card of the computer's real CPU, memory, temperature, GPU, "
        "battery and network-interface readings. Use for 'system triage', 'check my "
        "battery', or 'how is the machine doing'. Reports 'not available' for sensors "
        "the machine does not expose; it does not invent alerts or a health score."
    ),
    "parameters": {"type": "OBJECT", "properties": {}, "required": []},
}

_FALLBACK_LIMITS = {"cpu": 90.0, "ram": 90.0, "temp": 85.0, "gpu": 95.0}


def _finding(heading, detail, severity="note", quote="", suggestion=""):
    return {"heading": heading, "detail": detail, "severity": severity,
            "quote": quote, "suggestion": suggestion}


def _limits():
    try:
        from actions import system_monitor
        return dict(system_monitor.DEFAULT_THRESHOLDS)
    except Exception:
        return dict(_FALLBACK_LIMITS)


def _system_status():
    try:
        from actions import system_monitor
        return dict(system_monitor.get_system_status() or {})
    except Exception as exc:
        print(f"[system_triage] system monitor unavailable: {exc}")
        return None


def _battery():
    try:
        import psutil
        return psutil.sensors_battery()
    except Exception as exc:
        print(f"[system_triage] battery sensor unavailable: {exc}")
        return None


def _net_facts():
    try:
        import psutil
        addrs = dict(psutil.net_if_addrs() or {})
        stats = dict(psutil.net_if_stats() or {})
        up = sum(1 for name in addrs
                 if getattr(stats.get(name), "isup", False) is True)
        return "%d interface(s), %d up" % (len(addrs), up)
    except Exception:
        return "not available"


def _metric(name, value, unit, limit, findings):
    if value is None:
        findings.append(_finding(name, "not available on this machine"))
        return False
    try:
        number = float(value)
    except (TypeError, ValueError):
        findings.append(_finding(name, "not available on this machine"))
        return False
    severe = limit is not None and number >= limit
    detail = "%s%s" % (value, unit)
    if severe:
        detail += " at or above this app's %s%s limit" % (limit, unit)
    findings.append(_finding(name, detail, "serious" if severe else "note"))
    return severe


def run(parameters: dict, player=None, session_memory=None) -> str:
    try:
        limits = _limits()
        status = _system_status()
        findings = []
        serious = 0
        pieces = []

        if status is None:
            findings.append(_finding("System metrics",
                                     "actions.system_monitor.get_system_status was unavailable."))
        else:
            for heading, key, unit, limit_key in (
                    ("CPU", "cpu_percent", "%", "cpu"),
                    ("RAM", "ram_percent", "%", "ram"),
                    ("CPU temperature", "cpu_temp_c", " C", "temp"),
                    ("GPU", "gpu_percent", "%", "gpu")):
                if _metric(heading, status.get(key), unit, limits.get(limit_key), findings):
                    serious += 1
                if status.get(key) is not None:
                    pieces.append("%s %s%s" % (heading, status[key], unit.strip()))
            if status.get("uptime"):
                findings.append(_finding("Uptime", str(status["uptime"])))
            if status.get("process_count") is not None:
                findings.append(_finding("Processes", str(status["process_count"])))

        battery = _battery()
        if battery is None:
            findings.append(_finding("Battery", "not available on this machine"))
        else:
            percent = getattr(battery, "percent", None)
            plugged = getattr(battery, "power_plugged", None)
            secs = getattr(battery, "secsleft", None)
            detail = "%s%%; %s" % (
                percent if percent is not None else "level not reported",
                "plugged in" if plugged is True else
                ("running on battery" if plugged is False else "charging state not reported"))
            if isinstance(secs, int) and secs > 0:
                detail += "; about %d min left (OS estimate)" % (secs // 60)
            severity = "note"
            if plugged is False and isinstance(percent, (int, float)):
                if percent <= 15:
                    severity = "serious"
                    serious += 1
                elif percent <= 30:
                    severity = "caution"
            findings.append(_finding("Battery", detail, severity))
            pieces.append("battery %s%%" % percent if percent is not None else "battery level unknown")

        findings.append(_finding("Network interfaces", _net_facts()))

        if serious:
            summary = "%d reading(s) at or above their limit. See the card." % serious
            spoken = "Sir, %d real reading(s) crossed a limit. Details are on the panel." % serious
        else:
            summary = "No reading crossed a limit. Missing sensors are marked not available."
            spoken = "Sir, no limit crossed. " + ", ".join(pieces[:4]) + ". Details on the panel."

        show_triage(player, "System triage", summary, findings)
        return spoken[:220]
    except Exception as exc:
        print(f"[system_triage] failed: {type(exc).__name__}: {exc}")
        return "Sir, the system triage could not complete: %s" % exc
