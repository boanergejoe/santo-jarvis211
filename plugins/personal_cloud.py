"""Personal Cloud (local-first): pairing record and a prepared local outbox.

No transport is implemented and none is claimed. Pairing here is local state,
not a credential for a third-party service. Unpairing always asks on screen.
"""
from __future__ import annotations

from core import confirm, outcome, personal_cloud as cloud

PLUGIN = {
    "name": "personal_cloud",
    "description": (
        "Manage S.A.N.T.O's local pairing record and the prepared sync outbox. Use for "
        "'is my phone/cloud paired', 'set up a local pairing code', 'prepare this note for sync', "
        "'what is waiting to sync' or 'forget the pairing'. Nothing is sent anywhere: this "
        "reports local state only and never claims a device received something."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {"type": "STRING",
                       "enum": ["status", "pair", "unpair", "enqueue", "outbox", "batch"],
                       "description": "status (default), pair, unpair, enqueue, outbox, batch"},
            "label": {"type": "STRING", "description": "A name for this local pairing record"},
            "kind": {"type": "STRING", "description": "Kind of prepared record, e.g. note"},
            "payload": {"type": "STRING", "description": "Bounded text to prepare locally"},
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


def _render(data: dict) -> str:
    return "\n".join([
        f"paired: {data['paired']}",
        f"code: {data['code_masked'] or 'none'}",
        f"label: {data['label'] or 'none'}",
        f"endpoint configured: {data['endpoint_configured']}",
        f"delivery: {data['delivery']} / transport: {data['transport']}",
        f"queued: {data['queued']} prepared: {data['prepared']} delivered: {data['delivered']}",
        data["note"],
    ])


def run(parameters: dict, player=None, session_memory=None) -> str:
    params = parameters or {}
    action = str(params.get("action") or "status").strip().lower()
    try:
        if action == "status":
            data = cloud.status()
            _show(player, "Personal Cloud", _render(data))
            return cloud.status_line()

        if action == "pair":
            data = cloud.pair(str(params.get("label") or ""))
            _show(player, "Local pairing",
                  f"Code: {data['code']}\n{data['note']}")
            return outcome.done("personal_cloud_pair", paired=True,
                                code_masked="*" * 4 + data["code"][-2:])

        if action == "unpair":
            state = cloud.status()
            if not state["paired"]:
                return outcome.failed("personal_cloud_unpair", "nothing is paired")

            def work():
                changed = cloud.unpair()
                return outcome.done("personal_cloud_unpair", changed=str(changed).lower())

            return confirm.request(
                key="personal_cloud:unpair",
                title="Forget the local pairing record?",
                detail="The prepared outbox is kept on this machine. No remote device is contacted.",
                run=work)

        if action == "enqueue":
            payload = str(params.get("payload") or "").strip()
            if not payload:
                return outcome.ask("personal_cloud", "What should I prepare for sync?")
            row = cloud.enqueue(str(params.get("kind") or "note"), payload)
            return outcome.done("personal_cloud_prepare", id=row["id"],
                                delivered="false", transport="not_implemented")

        if action in ("outbox", "batch"):
            rows = cloud.outbox(30) if action == "outbox" else cloud.prepare_batch(30)
            text = "\n".join(f"{r['id']} [{r['kind']}] {r['payload'][:160]}" for r in rows) \
                or "Nothing is prepared."
            _show(player, "Prepared records", text)
            return outcome.done("personal_cloud_outbox", count=len(rows),
                                delivered="false")

        return outcome.failed("personal_cloud", "unknown action", action=action)
    except Exception as e:
        return outcome.failed("personal_cloud", f"{type(e).__name__}: {e}")
