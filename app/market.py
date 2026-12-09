
import time
import requests

from .config import settings


BASE = "https://public-api.birdeye.so"


def get_candles(symbol: str, mint: str):
    """
    Consulta candles de 15 minutos na Birdeye.
    Possui tratamento de HTTP 429 e erros de conexão.
    """

    if not settings.birdeye_api_key:
        raise RuntimeError(
            "BIRDEYE_API_KEY não configurada."
        )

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

            # Tratamento de limite de requisições.
            if response.status_code == 429:

                print(
                    f"BIRDEYE RATE LIMIT — {symbol}"
                )

                print(
                    "Resposta:",
                    response.text[:1000]
                )

                print(
                    "Retry-After:",
                    response.headers.get("Retry-After")
                )

                if attempt == 3:

                    raise RuntimeError(
                        "Birdeye 429 após 4 tentativas: "
                        + response.text[:500]
                    )

                retry_after = response.headers.get(
                    "Retry-After"
                )

                try:
                    wait = (
                        float(retry_after)
                        if retry_after
                        else 10 * (2 ** attempt)
                    )

                except ValueError:
                    wait = 10 * (2 ** attempt)

                wait = min(
                    max(wait, 5),
                    120
                )

                print(
                    f"{symbol}: nova tentativa em {wait}s"
                )

                time.sleep(wait)

                continue

            # Outros erros HTTP.
            if not response.ok:

                raise RuntimeError(
                    f"Birdeye HTTP {response.status_code}: "
                    f"{response.text[:500]}"
                )

            payload = response.json()

            items = (
                (payload.get("data") or {}).get("items")
                or []
            )

            candles = []

            for item in items:

                try:

                    candles.append({
                        "time": int(
                            item.get(
                                "unixTime",
                                item.get("unix_time")
                            )
                        ),

                        "open": float(item["o"]),
                        "high": float(item["h"]),
                        "low": float(item["l"]),
                        "close": float(item["c"]),

                        "volume": float(
                            item.get("v", 0) or 0
                        ),
                    })

                except (
                    TypeError,
                    ValueError,
                    KeyError
                ):

                    continue

            candles.sort(
                key=lambda x: x["time"]
            )

            if len(candles) < 35:

                raise RuntimeError(
                    f"{symbol}: histórico insuficiente "
                    f"({len(candles)} candles)."
                )

            return candles

        except requests.RequestException as exc:

            if attempt == 3:

                raise RuntimeError(
                    "Falha de conexão Birdeye: "
                    f"{type(exc).__name__}"
                ) from None

            wait = 3 * (attempt + 1)

            print(
                f"{symbol}: erro de conexão. "
                f"Nova tentativa em {wait}s."
            )

            time.sleep(wait)

    raise RuntimeError(
        f"{symbol}: não foi possível obter candles."
    )
