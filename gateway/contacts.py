"""Private contact store for the Telegram gateway.

The file lives at ``config/contacts.private.json`` and is git-ignored. It is
written atomically, best-effort restricted to the current user, and never
imported by the desktop UI, the microphone or any messaging/calling library.

Nothing here sends a message or places a call. Contacts are only available to
the gateway's already allow-listed owner, and revealing a saved detail goes
through the inline Yes/No approval layer first.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import tempfile
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_CONTACTS_FILE = PROJECT_ROOT / "config" / "contacts.private.json"

_KEY_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,47}$")
_LOOKUP_RE = re.compile(
    r"^\s*(?:who\s+is|lookup|find\s+contact|contact)\s+([A-Za-z0-9_-]{1,48})\s*\??\s*$",
    re.I,
)
_FIELDS = ("name", "phone", "telegram", "whatsapp")
_MAX_VALUE = 120


class ContactsError(ValueError):
    """A safe, non-secret message about a bad contact operation."""


def normalize_key(name) -> str:
    key = str(name or "").strip().lower().replace(" ", "-")
    if not _KEY_RE.match(key):
        raise ContactsError(
            "Contact names use letters, numbers, '-' and '_' only, up to 48 characters"
        )
    return key


def lookup_key(text) -> str:
    """Return a contact key for a lookup request, or '' for other text."""
    match = _LOOKUP_RE.match(str(text or ""))
    return match.group(1).lower() if match else ""


def clean_value(name: str, value) -> str:
    if value is None:
        return ""
    text = str(value).strip()
    if len(text) > _MAX_VALUE or any(ch in text for ch in "\r\n\t\x00"):
        raise ContactsError(f"Contact field '{name}' is empty, too long or has a line break")
    return text


def empty_document() -> dict:
    return {"version": 1, "contacts": {}}


class ContactStore:
    def __init__(self, path: Path | None = None):
        self.path = Path(path or DEFAULT_CONTACTS_FILE)

    def load(self) -> dict:
        if not self.path.exists():
            return empty_document()
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise ContactsError(
                f"The private contact file could not be read: {type(exc).__name__}"
            ) from None
        if not isinstance(data, dict):
            raise ContactsError("The private contact file is malformed")
        contacts = data.get("contacts")
        if not isinstance(contacts, dict):
            raise ContactsError("The private contact file has no contacts object")
        return {"version": 1, "contacts": contacts}

    def save(self, document: dict) -> None:
        """Write through a temp file and rename; no half-written private file."""
        payload = json.dumps(document, ensure_ascii=False, indent=2, sort_keys=True)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp_name = tempfile.mkstemp(prefix="contacts.", suffix=".tmp",
                                        dir=str(self.path.parent))
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                handle.write(payload + "\n")
            try:
                os.chmod(tmp_name, 0o600)  # ignored on Windows; file stays in config/
            except OSError:
                pass
            os.replace(tmp_name, self.path)
        except Exception:
            try:
                os.unlink(tmp_name)
            except OSError:
                pass
            raise

    def add(self, key, name="", phone="", telegram="", whatsapp="") -> str:
        key = normalize_key(key)
        document = self.load()
        entry = dict(document["contacts"].get(key) or {})
        for field, value in (("name", name), ("phone", phone),
                             ("telegram", telegram), ("whatsapp", whatsapp)):
            cleaned = clean_value(field, value)
            if cleaned:
                entry[field] = cleaned
        if not any(entry.get(field) for field in _FIELDS):
            raise ContactsError("A contact needs at least one saved detail")
        document["contacts"][key] = entry
        self.save(document)
        return key

    def remove(self, key) -> bool:
        key = normalize_key(key)
        document = self.load()
        if key not in document["contacts"]:
            return False
        document["contacts"].pop(key)
        self.save(document)
        return True

    def names(self) -> list[str]:
        return sorted(str(key) for key in self.load()["contacts"])

    def has(self, key) -> bool:
        try:
            return normalize_key(key) in self.load()["contacts"]
        except ContactsError:
            return False

    def detail(self, key) -> str:
        key = normalize_key(key)
        entry = self.load()["contacts"].get(key)
        if not isinstance(entry, dict):
            raise ContactsError("No contact is saved under that name")
        lines = [f"Contact: {key}"]
        for field in _FIELDS:
            value = entry.get(field)
            if value:
                lines.append(f"- {field}: {clean_value(field, value)}")
        if len(lines) == 1:
            raise ContactsError("That contact has no saved detail")
        return "\n".join(lines)


def main(argv=None) -> int:
    """Local-only manager: ``python -m gateway.contacts``.

    Contacts are never added from Telegram chat text. Private values stay on
    this machine and are never printed by ``list``.
    """
    parser = argparse.ArgumentParser(
        description="Manage private S.A.N.T.O gateway contacts on this computer"
    )
    sub = parser.add_subparsers(dest="command", required=True)

    add = sub.add_parser("add", help="add or update a contact")
    add.add_argument("key", help="short name, e.g. john")
    add.add_argument("--name", default="", help="display name")
    add.add_argument("--phone", default="", help="phone number")
    add.add_argument("--telegram", default="", help="Telegram username")
    add.add_argument("--whatsapp", default="", help="WhatsApp number")

    remove = sub.add_parser("remove", help="remove a contact")
    remove.add_argument("key")

    sub.add_parser("list", help="list saved names only")

    args = parser.parse_args(argv)
    store = ContactStore()
    try:
        if args.command == "add":
            key = store.add(args.key, args.name, args.phone,
                            args.telegram, args.whatsapp)
            print(f"Saved contact: {key}")
        elif args.command == "remove":
            print("Removed." if store.remove(args.key) else "No such contact.")
        else:
            names = store.names()
            print("\n".join(names) if names else "No contacts saved.")
    except ContactsError as exc:
        print(f"Contact error: {exc}")
        return 2
    except OSError as exc:
        print(f"Contact file error: {type(exc).__name__}")
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
