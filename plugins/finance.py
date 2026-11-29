"""Finance: paper-only ledger. No broker, no order transport, no invented price."""
from __future__ import annotations

import threading
import time

from core import finance, guardian, outcome

PLUGIN = {
    "name": "finance",
    "description": (
        "Track a PAPER-ONLY portfolio, refresh checked crypto quotes and record simulated "
        "orders. Use for 'paper portfolio', 'record a paper buy of BTC', 'refresh prices' or "
        "'finance status'. Every order is a simulation; there is no broker and no live mode. "
        "An order always asks for a fresh on-screen yes/no."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {"type": "STRING",
                       "enum": ["status", "prices", "order", "portfolio", "orders"],
                       "description": "status (default), prices, order, portfolio, orders"},
            "coins": {"type": "STRING", "description": "Comma-separated coins for prices"},
            "currency": {"type": "STRING", "description": "Quote currency, default usd"},
            "symbol": {"type": "STRING", "description": "Symbol for a paper order"},
            "side": {"type": "STRING", "enum": ["buy", "sell"], "description": "Order side"},
            "quantity": {"type": "NUMBER", "description": "Simulated quantity"},
            "price": {"type": "NUMBER", "description": "Optional checked price to use"},
        },
        "required": [],
    },
}


def _show(player, title, text):
    if player:
        try:
            player.show_content(title, str(text)[:4000])
        except Exception:
            pass


def _render_portfolio(data: dict) -> str:
    lines = [f"mode: {data['mode']}  paper: true  live_orders: false"]
    for row in data["positions"]:
        value = row["value"] if row["priced"] else "unpriced"
        lines.append(f"  {row['symbol']}: {row['quantity']} @ {row['price']} = {value}")
    lines.append(f"valued total: {data['valued_total']}")
    if data["unpriced_symbols"]:
        lines.append("unpriced: " + ", ".join(data["unpriced_symbols"]))
    lines.append(data["note"])
    return "\n".join(lines)


def run(parameters: dict, player=None, session_memory=None) -> str:
    params = parameters or {}
    action = str(params.get("action") or "status").strip().lower()
    try:
        if action == "status":
            return finance.status_line()

        if action == "prices":
            coins = [c.strip() for c in str(params.get("coins") or "btc,eth").split(",") if c.strip()]
            currency = str(params.get("currency") or "usd")

            def work():
                result = finance.update_prices(coins, currency)
                if not result.get("ok"):
                    return outcome.unverified("finance_prices",
                                              result.get("reason", "no quotes returned"))
                rows = result["prices"][-8:]
                text = "\n".join(f"{r['key']}: {r['value']} ({r['source']})" for r in rows)
                _show(player, "Checked crypto quotes", text)
                return outcome.done("finance_prices", quotes=len(rows), source="checked")

            threading.Thread(target=work, name="santo-finance-prices", daemon=True).start()
            return outcome.started("finance_prices", source="CoinGecko simple/price")

        if action == "portfolio":
            data = finance.portfolio()
            _show(player, "Paper portfolio", _render_portfolio(data))
            return (f"action=finance_portfolio mode=paper positions={len(data['positions'])} "
                    f"valued={data['valued_total']} unpriced={len(data['unpriced_symbols'])}")

        if action == "orders":
            rows = finance.orders(12)
            text = "\n".join(f"{r['id']} {r['side']} {r['quantity']} {r['symbol']} "
                             f"@ {r['price']} executed={str(r['executed']).lower()}"
                             for r in rows) or "No simulated orders recorded."
            _show(player, "Paper orders", text)
            return f"action=finance_orders count={len(rows)} executed=0"

        if action == "order":
            symbol = str(params.get("symbol") or "").strip()
            side = str(params.get("side") or "").strip().lower()
            quantity = params.get("quantity")
            if not symbol or side not in ("buy", "sell") or quantity is None:
                return outcome.ask("finance_order",
                                   "Which symbol, buy or sell, and what quantity?")
            verdict = guardian.decide("voice", "finance", {"action": "order"})
            if verdict.decision == "deny":
                return outcome.failed("finance_order", "not allowed: " + verdict.reason)

            def work():
                row = finance.record_order(symbol, side, quantity, params.get("price"))
                if not row.get("ok"):
                    return outcome.failed("finance_order", row.get("reason", "failed"))
                _show(player, "Paper order recorded",
                      f"{row['id']}: {row['side']} {row['quantity']} {row['symbol']} "
                      f"@ {row['price']} = {row['value']}\n{row['disclaimer']}")
                return outcome.done("finance_order", id=row["id"], paper="true",
                                    executed="false", value=row["value"])

            from core import confirm
            return confirm.request(
                key=f"finance:paper:{symbol}:{side}:{time.time_ns()}",
                title=f"Record a PAPER {side} of {symbol}?",
                detail=(f"Quantity {quantity}. This records a simulation only. "
                        "No broker, account or real order is used.")[:400],
                run=work)

        return outcome.failed("finance", "unknown action", action=action)
    except Exception as e:
        return outcome.failed("finance", f"{type(e).__name__}: {e}")
