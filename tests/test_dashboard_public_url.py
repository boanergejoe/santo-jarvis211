"""The QR/manual address must use the configured HTTPS tunnel origin."""
import json
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from dashboard.server import DashboardServer, PORT
from memory import config_manager


def write_config(path, value):
    path.write_text(json.dumps({"dashboard_public_url": value}), encoding="utf-8")


def main():
    with tempfile.TemporaryDirectory() as tmp:
        cfg = Path(tmp) / "api_keys.json"
        with patch.object(config_manager, "CONFIG_FILE", cfg):
            write_config(cfg, "https://tunnel.example/santo?x=1")
            assert config_manager.get_dashboard_public_url() == "https://tunnel.example"

            srv = DashboardServer(persist_devices=False)
            srv._ip = "192.0.2.5"
            srv._ssl_enabled = lambda: False
            assert srv.get_url() == "https://tunnel.example"
            assert srv.get_manual_url() == "https://tunnel.example"
            print("PASS QR and manual URL use the configured HTTPS origin")

            write_config(cfg, "http://tunnel.example")
            assert config_manager.get_dashboard_public_url() == ""
            assert srv.get_url() == f"http://192.0.2.5:{PORT}"
            print("PASS plain HTTP is never advertised to the APK")

            write_config(cfg, "https://user:password@tunnel.example")
            assert config_manager.get_dashboard_public_url() == ""
            print("PASS credential-bearing URLs are ignored")

    print("ALL_OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
