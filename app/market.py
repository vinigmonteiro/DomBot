import time
import requests
from .config import settings

BASE = "https://public-api.birdeye.so"

def get_candles(symbol: str, mint: str):
    if not settings.birdeye_api_key:
        raise RuntimeError("BIRDEYE_API_KEY não configurada.")
    now = int(time.time())
    params = {
        "address": mint,
        "type": "15m",
        "time_from": now - settings.candle_limit * 15 * 60,
        "time_to": now,
        "limit": min(settings.candle_limit, 1000),
        "currency": "usd",
    }
    headers = {
        "accept": "application/json",
        "x-chain": "solana",
        "X-API-KEY": settings.birdeye_api_key,
    }
    response = requests.get(f"{BASE}/defi/ohlcv", params=params, headers=headers, timeout=25)
    response.raise_for_status()
    payload = response.json()
    items = (payload.get("data") or {}).get("items") or []
    candles = []
    for item in items:
        try:
            candles.append({
                "time": int(item.get("unixTime", item.get("unix_time"))),
                "open": float(item["o"]),
                "high": float(item["h"]),
                "low": float(item["l"]),
                "close": float(item["c"]),
                "volume": float(item.get("v", 0) or 0),
            })
        except (TypeError, ValueError, KeyError):
            continue
    candles.sort(key=lambda x: x["time"])
    if len(candles) < 35:
        raise RuntimeError(f"{symbol}: histórico insuficiente ({len(candles)} candles).")
    return candles
