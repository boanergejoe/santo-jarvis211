"""Development Studio: persisted job history, Guardian preflight and real tests.

The coding agent itself is unchanged — this plugin reports what it published and
runs the project's existing test helper behind a fresh confirmation.
"""
from __future__ import annotations

import time
from pathlib import Path

from core import confirm, dev_studio, guardian, outcome

PLUGIN = {
    "name": "dev_studio",
    "description": (
        "Inspect the Development Studio's saved coding-job history, check the policy before a "
        "coding job, or run a project's real test suite. Use for 'what did the coding agent last "
        "change', 'dev studio status', 'can you edit this project', or 'run the project's tests'. "
        "Never claims a test passed unless a result was actually returned."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {"type": "STRING",
                       "enum": ["status", "jobs", "preflight", "test"],
                       "description": "status (default), jobs, preflight, test"},
            "folder": {"type": "STRING", "description": "Project folder for preflight/test"},
        },
        "required": [],
    },
}


def _show(player, title, text):
    if player:
        try:
            player.show_content(title, text[:4000])
        except Exception:
            pass


def run(parameters: dict, player=None, session_memory=None) -> str:
    params = parameters or {}
    action = str(params.get("action") or "status").strip().lower()
    folder = str(params.get("folder") or "").strip()
    try:
        if action in ("status", "jobs"):
            rows = dev_studio.jobs(12)
            text = "\n".join(f"{r['id'][:70]}  {r['status']}  files={r['files_changed']} "
                             f"steps={r['steps']}" for r in rows) or "No coding jobs recorded."
            _show(player, "Development Studio", text)
            return f"action=dev_studio jobs={len(rows)} " + (
                " ".join(f"{k}={v}" for k, v in sorted(dev_studio.status()["by_status"].items()))
                or "no_recorded_status")

        if action == "preflight":
            if not folder:
                return outcome.ask("dev_studio", "Which project folder should I check?")
            data = dev_studio.preflight(Path(folder))
            _show(player, "Coding preflight",
                  "\n".join(f"{k}: {v}" for k, v in data.items()))
            return outcome.done("dev_studio_preflight", decision=data["decision"],
                                exists=str(data["exists"]).lower())

        if action == "test":
            if not folder:
                return outcome.ask("dev_studio", "Which project folder should I test?")
            path = Path(folder).expanduser()
            if not path.exists() or not path.is_dir():
                return outcome.failed("dev_studio_test", "no such project folder")
            verdict = guardian.decide("voice", "dev_studio", {"action": "test"})
            if verdict.decision == "deny":
                return outcome.failed("dev_studio_test", "not allowed: " + verdict.reason)

            def work():
                result = dev_studio.run_tests(path)
                text = "\n".join([
                    f"checked: {result['checked']}", f"ok: {result['ok']}",
                    f"failed: {result['failed']}", result["output"][:2000] or "no output",
                ])
                _show(player, f"Test result — {path.name}", text)
                if not result["checked"]:
                    return outcome.unverified("dev_studio_test", "no test result was returned")
                if result["ok"]:
                    return outcome.done("dev_studio_test", folder=str(path),
                                        failed=result["failed"])
                return outcome.failed("dev_studio_test", "tests did not pass",
                                      folder=str(path), failed=result["failed"])

            return confirm.request(
                key=f"dev_studio:test:{path}:{time.time_ns()}",
                title="Run this project's tests?",
                detail=f"{path}. This executes project test code on this machine.",
                run=work)

        return outcome.failed("dev_studio", "unknown action", action=action)
    except Exception as e:
        return outcome.failed("dev_studio", f"{type(e).__name__}: {e}")
