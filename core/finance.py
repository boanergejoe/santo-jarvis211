"""core/finance.py — a paper-first ledger with no real orders and no invented prices.

WHY THIS IS PAPER ONLY
    The Guardian baseline already carries ``finance/order -> confirm``: an order
    needs a fresh yes/no even in paper trading. But a policy rule is not a broker.
    This module deliberately implements NO broker, exchange account, wallet or
    order transport. Every "order" it records is a simulation entry with
    ``paper=True`` and ``executed=False``. There is no live mode to switch to:
    the word ``paper`` is a constant, not a setting.

PRICES
    A price is only stored when a caller supplies a checked numeric quote. The
    default fetcher uses CoinGecko's public simple/price endpoint, the same
    source the existing ``crypto_quote`` plugin uses. Failure leaves the price
    unknown; no cached value is silently presented as current.

REUSE
    ``core.confirm`` / ``core.guardian`` for authorization, ``core.tasks.store``
    atomic JSON for persistence, ``core.outcome`` for speech. No Qt, no model
    call, no new dependency.
"""
from __future__ import annotations

import hashlib
import re
import threading
import time
from pathlib import Path

from core.tasks.store import read_json, write_json

BASE_DIR = Path(__file__).resolve().parents[1]
ROOT = BASE_DIR / "memory" / "finance"
ORDERS_PATH = ROOT / "orders.json"
PRICES_PATH = ROOT / "prices.json"
MODE = "paper"           # not a setting: there is no live mode in this module
LIVE_ORDERS_SUPPORTED = False
MAX_ORDERS = 500
_IDS = {"btc": "bitcoin", "eth": "ethereum", "sol": "solana", "doge": "dogecoin",
        "ada": "cardano", "xrp": "ripple", "dot": "polkadot", "matic": "matic-network"}
_SYMBOL = re.compile(r"^[A-Za-z0-9_./-]{1,24}$")
_LOCK = threading.RLock()


def set_root(root: Path | str) -> None:
    global ROOT, ORDERS_PATH, PRICES_PATH
    with _LOCK:
        ROOT = Path(root)
        ORDERS_PATH = ROOT / "orders.json"
        PRICES_PATH = ROOT / "prices.json"
        ROOT.mkdir(parents=True, exist_ok=True)


def _load(path: Path, fallback):
    data = read_json(path, None)
    return data if isinstance(data, type(fallback)) else fallback


def _clean(value, cap: int = 120) -> str:
    return " ".join(str(value or "").split())[:cap]


def _number(value) -> float | None:
    if isinstance(value, bool):
        return None
    try:
        number = float(value)
        return number if number >= 0 and number == number else None
    except (TypeError, ValueError):
        return None


def default_fetcher(coins, currency: str = "usd") -> dict:
    """Only returns what CoinGecko actually answered. No fabricated fallback."""
    import requests  # already a project dependency, used by crypto_quote
    ids = [_IDS.get(str(c).strip().lower(), str(c).strip().lower()) for c in coins]
    ids = [i for i in dict.fromkeys(ids) if i][:8]
    if not ids:
        return {}
    response = requests.get(
        "https://api.coingecko.com/api/v3/simple/price",
        params={"ids": ",".join(ids), "vs_currencies": _clean(currency, 10) or "usd"},
        timeout=12)
    response.raise_for_status()
    data = response.json()
    out = {}
    for coin_id, row in (data if isinstance(data, dict) else {}).items():
        if not isinstance(row, dict):
            continue
        for unit, value in row.items():
            number = _number(value)
            if number is not None:
                out[f"{coin_id}/{unit}"] = {"value": number, "source": "CoinGecko simple/price"}
    return out


def update_prices(coins, currency: str = "usd", fetcher=None) -> dict:
    """Store checked numeric quotes with provenance. Unknown on any failure."""
    getter = fetcher if callable(fetcher) else default_fetcher
    try:
        fresh = getter(coins, currency) or {}
    except Exception as e:
        return {"ok": False, "reason": f"{type(e).__name__}: {e}"[:200], "prices": []}
    with _LOCK:
        doc = _load(PRICES_PATH, {})
        now = time.time()
        for key, row in fresh.items():
            number = _number(row.get("value")) if isinstance(row, dict) else _number(row)
            if number is None:
                continue
            doc[_clean(key, 80)] = {"value": number, "source": _clean(
                (row.get("source") if isinstance(row, dict) else "injected"), 80),
                "at": now, "currency": _clean(currency, 10) or "usd"}
        write_json(PRICES_PATH, doc)
    return {"ok": bool(fresh), "prices": [{"key": k, **v} for k, v in doc.items()]}


def price(symbol: str) -> dict | None:
    with _LOCK:
        doc = _load(PRICES_PATH, {})
    key = _clean(symbol, 80).lower()
    row = doc.get(key)
    return dict(row) if isinstance(row, dict) else None


def record_order(symbol: str, side: str, quantity, price_value=None,
                 note: str = "", source: str = "voice") -> dict:
    """Record a SIMULATED order. Nothing is sent to any exchange."""
    symbol = _clean(symbol, 24).upper()
    if not _SYMBOL.match(symbol or ""):
        return {"ok": False, "reason": "invalid symbol"}
    side = _clean(side, 8).lower()
    if side not in ("buy", "sell"):
        return {"ok": False, "reason": "side must be buy or sell"}
    qty = _number(quantity)
    if qty is None or qty <= 0:
        return {"ok": False, "reason": "quantity must be a positive number"}
    px = _number(price_value)
    if px is None:
        known = price(symbol)
        px = known.get("value") if known else None
    if px is None:
        return {"ok": False, "reason": "no checked price: supply one or refresh quotes"}
    seed = f"{symbol}:{side}:{qty}:{px}:{time.time_ns()}".encode("utf-8")
    row = {
        "id": "paper" + hashlib.sha1(seed).hexdigest()[:10],
        "created": time.time(), "symbol": symbol, "side": side,
        "quantity": qty, "price": px, "value": round(qty * px, 6),
        "note": _clean(note, 240), "source": _clean(source, 24),
        "mode": MODE, "paper": True, "executed": False,
        "transport": "not_implemented",
        "disclaimer": "Simulation only. No broker, account or real order was used.",
    }
    with _LOCK:
        doc = _load(ORDERS_PATH, [])
        doc.append(row)
        write_json(ORDERS_PATH, doc[-MAX_ORDERS:])
    return {"ok": True, **row}


def orders(limit: int = 20) -> list[dict]:
    with _LOCK:
        rows = _load(ORDERS_PATH, [])
    return [dict(row) for row in rows[-max(1, min(int(limit), MAX_ORDERS)):][::-1]]


def portfolio() -> dict:
    """Mark simulated holdings against the LAST checked quote, never a guess."""
    holdings: dict[str, float] = {}
    for row in _load(ORDERS_PATH, []):
        if not isinstance(row, dict) or not row.get("paper"):
            continue
        symbol = str(row.get("symbol") or "").upper()
        signed = float(row.get("quantity") or 0) * (1 if row.get("side") == "buy" else -1)
        holdings[symbol] = holdings.get(symbol, 0.0) + signed
    positions = []
    for symbol, qty in sorted(holdings.items()):
        known = price(symbol)
        positions.append({"symbol": symbol, "quantity": round(qty, 6),
                          "price": known.get("value") if known else None,
                          "price_at": known.get("at") if known else None,
                          "value": round(qty * known["value"], 6) if known else None,
                          "priced": known is not None})
    priced = sum(p["value"] or 0.0 for p in positions if p["priced"])
    unknown = [p["symbol"] for p in positions if not p["priced"]]
    return {"mode": MODE, "paper": True, "positions": positions,
            "valued_total": round(priced, 6), "unpriced_symbols": unknown,
            "note": ("Only checked quotes are used. Unpriced holdings are not valued at zero."
                     if unknown else "Simulated holdings valued from last checked quotes.")}


def status() -> dict:
    with _LOCK:
        rows = _load(ORDERS_PATH, [])
        prices = _load(PRICES_PATH, {})
    return {"mode": MODE, "paper": True, "live_orders_supported": LIVE_ORDERS_SUPPORTED,
            "orders": len(rows), "checked_prices": len(prices),
            "transport": "not_implemented",
            "note": "Every recorded order is a simulation. No broker or exchange is connected."}


def status_line() -> str:
    data = status()
    return (f"action=finance mode={data['mode']} orders={data['orders']} "
            f"prices={data['checked_prices']} live_orders=false transport=not_implemented")
