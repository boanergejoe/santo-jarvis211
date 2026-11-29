"""Run the Telegram gateway: ``python -m gateway``."""
from __future__ import annotations

import logging

from core import worklog
from gateway.config import ConfigError, load_config
from gateway.telegram.bot import GatewayBot


def main() -> int:
    # PTB logs request URLs at DEBUG; keep logs at WARNING so a token can never
    # be printed by a verbose library logger.
    logging.basicConfig(
        level=logging.WARNING,
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("telegram").setLevel(logging.WARNING)

    try:
        config = load_config()
        GatewayBot(config).run()
        return 0
    except ConfigError as exc:
        print(f"Gateway config error: {exc}")
        return 2
    except Exception as exc:
        print(f"Gateway stopped: {type(exc).__name__}: {worklog.redact(str(exc))}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
