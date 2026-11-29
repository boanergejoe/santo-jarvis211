"""Environment-only configuration for the Telegram gateway.

Secrets are never written to disk by this module. The bot token comes from
SANTO_TG_BOT_TOKEN only, and the allow-list from SANTO_TG_ALLOWED_USER_IDS.
Non-secret paths may be overridden for tests or unusual installs.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_READ_FOLDER = PROJECT_ROOT
DEFAULT_AUDIT_LOG = Path.home() / ".santo" / "gateway" / "audit.jsonl"


class ConfigError(ValueError):
    """A missing or malformed environment setting. The message has no secrets."""


def parse_allowed_ids(value: str | None) -> frozenset[int]:
    """Parse a comma-separated list of numeric Telegram user IDs."""
    ids: set[int] = set()
    for part in str(value or "").split(","):
        part = part.strip()
        if not part:
            continue
        if not part.isdigit() or int(part) <= 0:
            raise ConfigError(
                "SANTO_TG_ALLOWED_USER_IDS must contain only numeric Telegram user IDs"
            )
        ids.add(int(part))
    return frozenset(ids)


@dataclass(frozen=True)
class GatewayConfig:
    token: str = field(repr=False)
    allowed_user_ids: frozenset[int]
    read_folder: Path
    audit_log: Path

    @property
    def allowed_count(self) -> int:
        return len(self.allowed_user_ids)

    def is_allowed(self, user_id) -> bool:
        try:
            return int(user_id) in self.allowed_user_ids
        except (TypeError, ValueError):
            return False


def load_config(env=None) -> GatewayConfig:
    """Build a config from the environment, or fail with a safe message."""
    env = os.environ if env is None else env

    token = str(env.get("SANTO_TG_BOT_TOKEN") or "").strip()
    if not token:
        raise ConfigError("SANTO_TG_BOT_TOKEN is not set")

    allowed = parse_allowed_ids(env.get("SANTO_TG_ALLOWED_USER_IDS"))
    if not allowed:
        raise ConfigError("SANTO_TG_ALLOWED_USER_IDS is empty")

    raw_folder = str(env.get("SANTO_TG_READ_FOLDER") or DEFAULT_READ_FOLDER)
    read_folder = Path(raw_folder).expanduser().resolve()
    if not read_folder.is_dir():
        raise ConfigError("SANTO_TG_READ_FOLDER must be an existing folder")

    raw_log = str(env.get("SANTO_TG_AUDIT_LOG") or DEFAULT_AUDIT_LOG)
    audit_log = Path(raw_log).expanduser().resolve()

    return GatewayConfig(
        token=token,
        allowed_user_ids=allowed,
        read_folder=read_folder,
        audit_log=audit_log,
    )
