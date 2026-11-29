"""Offline tests for the paper-only finance ledger. No network, Qt or broker."""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from core import finance, guardian  # noqa: E402
from plugins import finance as plugin  # noqa: E402


class FinanceTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        finance.set_root(Path(self.tmp.name))

    def tearDown(self):
        self.tmp.cleanup()

    def test_prices_are_only_stored_when_a_checked_number_is_returned(self):
        result = finance.update_prices(["btc"], fetcher=lambda coins, cur: {
            "bitcoin/usd": {"value": 67000.5, "source": "injected"}})
        self.assertTrue(result["ok"])
        self.assertEqual(finance.price("bitcoin/usd")["value"], 67000.5)
        with patch.object(finance, "default_fetcher", side_effect=RuntimeError("offline")):
            failed = finance.update_prices(["btc"], fetcher=None)
        self.assertFalse(failed["ok"])
        self.assertEqual(finance.price("bitcoin/usd")["value"], 67000.5)

    def test_every_order_is_paper_unexecuted_and_has_no_transport(self):
        row = finance.record_order("btc", "buy", 0.5, 60000)
        self.assertTrue(row["ok"])
        self.assertTrue(row["paper"])
        self.assertFalse(row["executed"])
        self.assertEqual(row["mode"], "paper")
        self.assertEqual(row["transport"], "not_implemented")
        self.assertEqual(row["value"], 30000.0)
        self.assertEqual(len(finance.orders()), 1)

    def test_order_refuses_invalid_input_and_unknown_price(self):
        self.assertFalse(finance.record_order("BTC", "hold", 1, 100)["ok"])
        self.assertFalse(finance.record_order("bad symbol", "buy", 1, 100)["ok"])
        self.assertFalse(finance.record_order("BTC", "buy", 0)["ok"])
        self.assertFalse(finance.record_order("ETH", "buy", 1)["ok"])

    def test_portfolio_never_values_an_unpriced_holding_at_zero(self):
        finance.update_prices(["BTC"], fetcher=lambda coins, cur: {
            "btc": {"value": 60000, "source": "checked"}})
        finance.record_order("btc", "buy", 1, 60000)
        finance.record_order("sol", "buy", 2, 150)
        data = finance.portfolio()
        priced = {row["symbol"]: row for row in data["positions"]}
        self.assertEqual(priced["BTC"]["value"], 60000.0)
        self.assertIsNone(priced["SOL"]["value"])
        self.assertIn("SOL", data["unpriced_symbols"])
        self.assertEqual(data["valued_total"], 60000.0)

    def test_status_declares_no_live_orders_in_any_configuration(self):
        data = finance.status()
        self.assertEqual(data["mode"], "paper")
        self.assertFalse(data["live_orders_supported"])
        self.assertIn("not_implemented", finance.status_line())

    def test_plugin_never_executes_an_order_inline(self):
        with patch.object(guardian, "decide", return_value=guardian.Verdict(
                "allow", "ok", "voice", "finance", "order")), \
                patch("core.confirm.request", side_effect=lambda **kw: "[CONFIRMATION_PENDING]") as ask:
            text = plugin.run({"action": "order", "symbol": "btc", "side": "buy",
                               "quantity": 1, "price": 60000})
        self.assertIn("CONFIRMATION_PENDING", text)
        self.assertIn("PAPER", ask.call_args.kwargs["title"])
        self.assertEqual(finance.orders(), [])

    def test_plugin_denied_order_does_not_reach_the_gate(self):
        with patch.object(guardian, "decide", return_value=guardian.Verdict(
                "deny", "blocked", "voice", "finance", "order")), \
                patch("core.confirm.request", side_effect=AssertionError("gate called")):
            text = plugin.run({"action": "order", "symbol": "btc", "side": "buy",
                               "quantity": 1, "price": 60000})
        self.assertIn("status=failed", text)


if __name__ == "__main__":
    unittest.main()
