import time
import requests

from .config import settings

BIRDEYE_BASE = "https://public-api.birdeye.so"


def _birdeye_headers():
    if not settings.birdeye_api_key:
        raise RuntimeError("BIRDEYE_API_KEY não configurada.")
    return {
        "accept": "application/json",
        "x-chain": "solana",
        "X-API-KEY": settings.birdeye_api_key,
    }


def get_candles(symbol: str, mint: str):
    """Consulta candles de 15 minutos na Birdeye, com retry para HTTP 429."""
    now = int(time.time())
    params = {
        "address": mint,
        "type": "15m",
        "time_from": now - settings.candle_limit * 15 * 60,
        "time_to": now,
        "limit": min(settings.candle_limit, 1000),
        "currency": "usd",
    }

    for attempt in range(4):
        try:
            response = requests.get(
                f"{BIRDEYE_BASE}/defi/ohlcv",
                params=params,
                headers=_birdeye_headers(),
                timeout=25,
            )
            if response.status_code == 429:
                if attempt == 3:
                    raise RuntimeError(
                        "Birdeye 429 após 4 tentativas: " + response.text[:300]
                    )
                retry_after = response.headers.get("Retry-After")
                try:
                    wait = float(retry_after) if retry_after else 10 * (2 ** attempt)
                except ValueError:
                    wait = 10 * (2 ** attempt)
                time.sleep(min(max(wait, 5), 120))
                continue

            if not response.ok:
                raise RuntimeError(
                    f"Birdeye HTTP {response.status_code}: {response.text[:300]}"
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

            candles.sort(key=lambda candle: candle["time"])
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


def get_wallet_token_balance():
    """
    Lê exclusivamente o saldo do mint xHYPE na carteira pública.
    Não assina nem envia transações. Falha fechada: sem saldo confirmado,
    o agente não abre novas posições.
    """
    if not settings.wallet_address or not settings.xhype_mint:
        raise RuntimeError("WALLET_ADDRESS ou XHYPE_MINT não configurado.")

    payload = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "getTokenAccountsByOwner",
        "params": [
            settings.wallet_address,
            {"mint": settings.xhype_mint},
            {"encoding": "jsonParsed", "commitment": "confirmed"},
        ],
    }
    response = requests.post(
        settings.solana_rpc_url, json=payload, timeout=25
    )
    response.raise_for_status()
    result = response.json()
    if result.get("error"):
        raise RuntimeError(f"Erro RPC Solana: {result['error']}")

    accounts = (result.get("result") or {}).get("value") or []
    total = 0.0
    for account in accounts:
        info = (
            account.get("account", {})
            .get("data", {})
            .get("parsed", {})
            .get("info", {})
        )
        token_amount = info.get("tokenAmount", {})
        amount = token_amount.get("uiAmountString")
        if amount is None:
            amount = token_amount.get("uiAmount")
        if amount is not None:
            total += float(amount)
    return total


def _hyperliquid_post(payload, attempts=3):
    last_error = None
    for attempt in range(attempts):
        try:
            response = requests.post(
                settings.hyperliquid_info_url,
                json=payload,
                headers={"Content-Type": "application/json"},
                timeout=20,
            )
            if response.status_code == 429 or response.status_code >= 500:
                if attempt < attempts - 1:
                    time.sleep(2 * (attempt + 1))
                    continue
            response.raise_for_status()
            return response.json()
        except (requests.RequestException, ValueError) as exc:
            last_error = exc
            if attempt < attempts - 1:
                time.sleep(2 * (attempt + 1))
    raise RuntimeError(
        f"Falha na API Hyperliquid: {type(last_error).__name__ if last_error else 'resposta inválida'}"
    )


def resolve_hype_spot_coin():
    """Resolve HYPE/USDC pelo spotMeta; não presume que o índice do par seja fixo."""
    meta = _hyperliquid_post({"type": "spotMeta"})
    tokens = meta.get("tokens") or []
    universe = meta.get("universe") or []
    try:
        base_symbol, quote_symbol = settings.hype_spot_pair.split("/", 1)
    except ValueError:
        raise RuntimeError("HYPE_SPOT_PAIR inválido; use BASE/QUOTE, por exemplo HYPE/USDC.")
    token_names = {int(token["index"]): str(token["name"]).upper()
                   for token in tokens if "index" in token and "name" in token}
    candidates = []
    for pair in universe:
        pair_tokens = pair.get("tokens") or []
        if len(pair_tokens) != 2:
            continue
        try:
            base, quote = int(pair_tokens[0]), int(pair_tokens[1])
            pair_index = int(pair["index"])
        except (TypeError, ValueError, KeyError):
            continue
        if token_names.get(base) == base_symbol and token_names.get(quote) == quote_symbol:
            # HYPE/USDC costuma ser representado por @<índice do par>.
            api_coin = str(pair.get("name") or f"@{pair_index}")
            candidates.append((bool(pair.get("isCanonical")), pair_index, api_coin))
    if not candidates:
        raise RuntimeError(f"Par Spot {settings.hype_spot_pair} não encontrado no spotMeta da Hyperliquid.")
    candidates.sort(reverse=True)
    return candidates[0][2]


def get_hype_spot_candles():
    """Consulta candles de 15m do par HYPE/USDC Spot na Hyperliquid (somente leitura)."""
    coin = resolve_hype_spot_coin()
    now_ms = int(time.time() * 1000)
    payload = {
        "type": "candleSnapshot",
        "req": {
            "coin": coin,
            "interval": "15m",
            "startTime": now_ms - settings.candle_limit * 15 * 60 * 1000,
            "endTime": now_ms,
        },
    }
    raw = _hyperliquid_post(payload)
    if not isinstance(raw, list):
        raise RuntimeError("Resposta inesperada de candles HYPE Spot na Hyperliquid.")
    candles = []
    for item in raw:
        try:
            candles.append({
                "time": int(item["t"]) // 1000,
                "open": float(item["o"]),
                "high": float(item["h"]),
                "low": float(item["l"]),
                "close": float(item["c"]),
                "volume": float(item.get("v", 0) or 0),
            })
        except (KeyError, TypeError, ValueError):
            continue
    candles.sort(key=lambda candle: candle["time"])
    if len(candles) < 50:
        raise RuntimeError(
            f"Hyperliquid HYPE Spot: histórico insuficiente ({len(candles)} candles)."
        )
    return candles, coin
