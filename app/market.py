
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

    for attempt in range(4):
        try:
            response = requests.get(
                f"{BASE}/defi/ohlcv",
                params=params,
                headers=headers,
                timeout=25,
            )

            if response.status_code == 429:
    print("BIRDEYE RATE LIMIT")
    print("Resposta:", response.text[:1000])
    print("Headers:", {
        "Retry-After": response.headers.get("Retry-After"),
        "X-RateLimit-Limit": response.headers.get("X-RateLimit-Limit"),
        "X-RateLimit-Remaining": response.headers.get("X-RateLimit-Remaining"),
        "X-RateLimit-Reset": response.headers.get("X-RateLimit-Reset"),
    })

    if attempt == 3:
        raise RuntimeError(
            f"Birdeye 429 após 4 tentativas: {response.text[:500]}"
        )

    retry_after = response.headers.get("Retry-After")

    try:
        wait = float(retry_after) if retry_after else 10 * (2 ** attempt)
    except ValueError:
        wait = 10 * (2 ** attempt)

    wait = min(max(wait, 5), 120)
    print(f"{symbol}: nova tentativa em {wait}s")
    time.sleep(wait)
    continue
                if attempt == 3:
                    raise RuntimeError(
                        f"Birdeye 429 após 4 tentativas: {response.text[:500]}"
                    )

                retry_after = response.headers.get("Retry-After")
                try:
                    wait = float(retry_after) if retry_after else 5 * (2 ** attempt)
                except ValueError:
                    wait = 5 * (2 ** attempt)

                wait = min(max(wait, 2), 120)
                print(f"{symbol}: limite 429. Nova tentativa em {wait}s.")
                time.sleep(wait)
                continue

            if not response.ok:
                raise RuntimeError(
                    f"Birdeye HTTP {response.status_code}: {response.text[:500]}"
                )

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
                raise RuntimeError(
                    f"{symbol}: histórico insuficiente ({len(candles)} candles)."
                )

            return candles

        except requests.RequestException as exc:
            if attempt == 3:
                raise RuntimeError(
                    f"Falha de conexão Birdeye: {type(exc).__name__}"
                ) from None
            time.sleep(3 * (attempt + 1))

    raise RuntimeError(f"{symbol}: não foi possível obter candles.")
