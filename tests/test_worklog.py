"""The work log must explain what the assistant did, without leaking keys."""
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from core import console                     # noqa: E402
from core import plugin_loader               # noqa: E402
from core.worklog import call_steps, excerpt  # noqa: E402


def check(condition, label):
    if not condition:
        raise AssertionError(label)
    print("PASS", label)


def main():
    original = console.DATA_DIR
    with tempfile.TemporaryDirectory(prefix="santo-worklog-") as tmp:
        console.DATA_DIR = Path(tmp)
        try:
            wid = console.begin_work("Search the web", source="test", task_id="t1")
            console.step_work(wid, "query: sunset circuits")
            console.step_work(wid, "Opened the first result")
            done = console.finish_work(wid, "Found three sources", "done")
            check(done["status"] == "done" and len(done["steps"]) == 2,
                  "a work entry records steps and its outcome")
            check(console.work_log()[0]["id"] == wid,
                  "the newest work entry is first")

            failed = console.log_work("Call a contact", "WhatsApp voice call",
                                      status="failed", source="apk",
                                      result="Accessibility service is off")
            check(failed["status"] == "failed" and failed["source"] == "apk",
                  "failures are recorded honestly, per surface")

            steps = call_steps({"q": "prices", "api_key": "AIzaSuperSecretValue1234",
                                "nested": {"token": "abc1234567890"}})
            joined = " ".join(steps)
            check("prices" in joined and "AIzaSuperSecretValue1234" not in joined
                  and "abc1234567890" not in joined,
                  "credentials in tool arguments never reach the log")
            check("AIzaSuperSecretValue1234" not in excerpt(
                "Saved AIzaSuperSecretValue1234 to settings"),
                "credentials in tool results are redacted too")

            snap = console.snapshot()
            check(isinstance(snap.get("work_log"), list) and snap["work_log"],
                  "the console snapshot carries the work log to every surface")

            def fake_run(parameters, player=None, session_memory=None):
                return "searched safely"

            rec = plugin_loader.PluginRecord(
                name="fake_search", description="test", run=fake_run,
                file="fake.py", valid=True)
            registry = plugin_loader.PluginRegistry(
                {"fake_search": rec}, lambda _m: None)
            with patch.object(plugin_loader, "get_plugin_enabled", return_value=True):
                answer = registry.run("fake_search", {
                    "query": "rain", "api_key": "AIzaShouldNeverAppear1234"})
            check(answer == "searched safely",
                  "the wrapper returns the real tool result")
            top = console.work_log()[0]
            check(top["title"] == "Tool · fake_search" and top["status"] == "done"
                  and "rain" in " ".join(top["steps"])
                  and "AIzaShouldNeverAppear1234" not in str(top),
                  "every plugin call is logged with safe, readable steps")
            check(console.clear_work_log() >= 3 and not console.work_log(),
                  "work history can be cleared")
        finally:
            console.DATA_DIR = original


if __name__ == "__main__":
    main()
