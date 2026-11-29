"""Direct CoinGecko price quotes with source attribution.

The reference finance service used CoinGecko; S.A.N.T.O previously answered
price questions only through general web search. This plugin asks the same kind
of public endpoint directly and reports only fields the API returned.
"""
from __future__ import annotations

from plugins import _store

_NS = "crypto_quote"
_IDS = {
    "btc": "bitcoin", "bitcoin": "bitcoin", "eth": "ethereum", "ethereum": "ethereum",
    "sol": "solana", "solana": "solana", "doge": "dogecoin", "dogecoin": "dogecoin",
    "ada": "cardano", "cardano": "cardano", "xrp": "xrp", "dot": "polkadot",
    "polkadot": "polkadot", "matic": "polygon-ecosystem-token", "matic-network": "polygon-ecosystem-token",
}

PLUGIN = {
    "name": "crypto_quote",
    "description": (
        "Get a real current crypto price from CoinGecko. Use for 'what is bitcoin "
        "worth', 'price of eth in euros', 'quote SOL and DOGE'. Reports only values "
        "the API returned and names the source; it does not predict prices."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "coins": {"type": "STRING", "description": "Comma-separated names or symbols, e.g. 'bitcoin, eth'."},
            "currency": {"type": "STRING", "description": "Quote currency, default usd."},
        },
        "required": [],
    },
    "tier": "extra",
    "brief": "Live CoinGecko price quotes.",
}


def _ids(raw: str) -> list[str]:
    out = []
    for part in str(raw or "").split(","):
        key = part.strip().lower()
        if not key:
            continue
        coin = _IDS.get(key, key)
        if coin not in out:
            out.append(coin)
    return out[:8]


def run(parameters: dict, player=None, session_memory=None) -> str:
    try:
        p = dict(parameters or {})
        coins = _ids(p.get("coins") or p.get("coin") or "bitcoin")
        if not coins:
            return "Sir, name a coin to quote."
        currency = str(p.get("currency") or "usd").strip().lower()[:10] or "usd"
        import requests

        url = "https://api.coingecko.com/api/v3/simple/price"
        reply = requests.get(url, params={"ids": ",".join(coins),
                                          "vs_currencies": currency}, timeout=12)
        reply.raise_for_status()
        data = reply.json()
        if not isinstance(data, dict) or not data:
            return "Sir, CoinGecko returned no quote; I will not guess a price."
        lines = []
        for coin in coins:
            row = data.get(coin)
            price = row.get(currency) if isinstance(row, dict) else None
            if price is not None:
                lines.append(f"{coin}: {price} {currency.upper()}")
        if not lines:
            return "Sir, CoinGecko had no quote for those coins in that currency."
        text = "\n".join(lines) + "\nSource: CoinGecko simple/price (live lookup)."
        _store.show_content(player, "CRYPTO QUOTES", text)
        return "Sir, " + "; ".join(lines) + " — source CoinGecko."
    except Exception as exc:
        print(f"[crypto_quote] failed: {type(exc).__name__}: {exc}")
        return "Sir, the price lookup failed; no price was invented."
