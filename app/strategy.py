from statistics import mean
from .config import settings


def _atr(candles, period=14):
    true_ranges = []
    for i in range(1, len(candles)):
        current, previous = candles[i], candles[i - 1]
        true_ranges.append(max(
            current["high"] - current["low"],
            abs(current["high"] - previous["close"]),
            abs(current["low"] - previous["close"]),
        ))
    return mean(true_ranges[-period:])


def analyze(symbol, candles, equity_usd, available_notional_usd):
    """
    Gera sinal long-only em papel. O orçamento de risco é uma porcentagem
    do valor do saldo xHYPE da carteira; notional é limitado ao capital
    ainda não comprometido em posições paper abertas.
    """
    if symbol != "xHYPE" or equity_usd <= 0 or available_notional_usd <= 0:
        return None

    # Ignora candle ainda em formação.
    data = candles[:-1]
    if len(data) < 35:
        return None

    last = data[-1]
    closes = [c["close"] for c in data]
    sma20 = mean(closes[-20:])
    sma50 = mean(closes[-min(50, len(closes)):])
    atr = _atr(data)
    if not atr or atr <= 0:
        return None

    recent_high = max(c["high"] for c in data[-21:-1])
    avg_vol = mean(c["volume"] for c in data[-21:-1]) or 0
    volume_ok = avg_vol == 0 or last["volume"] >= avg_vol * 1.15

    signal = None
    reason = ""
    if last["close"] > recent_high and last["close"] > sma20 > sma50 and volume_ok:
        signal = "BREAKOUT"
        reason = "Rompimento da máxima das 20 candles anteriores, tendência positiva e volume confirmado."
    elif (
        sma20 > sma50
        and last["low"] <= sma20
        and last["close"] > sma20
        and last["close"] > last["open"]
    ):
        signal = "PULLBACK"
        reason = "Reteste da média de 20 períodos com fechamento comprador em tendência positiva."

    if not signal:
        return None

    entry = last["close"]
    stop_distance = settings.stop_atr_multiple * atr
    if stop_distance <= 0 or stop_distance >= entry:
        return None

    stop = entry - stop_distance
    risk_budget = equity_usd * settings.risk_pct
    quantity_by_risk = risk_budget / stop_distance
    quantity_by_capital = available_notional_usd / entry
    quantity = min(quantity_by_risk, quantity_by_capital)
    notional = quantity * entry
    actual_risk = quantity * stop_distance

    rr = max(settings.min_rr, min(settings.max_rr, 2.75))
    target = entry + rr * stop_distance

    if quantity <= 0 or notional <= 0 or actual_risk > risk_budget + 0.01:
        return None

    return {
        "symbol": symbol,
        "kind": signal,
        "entry": entry,
        "stop": stop,
        "target": target,
        "quantity": quantity,
        "notional": notional,
        "risk": actual_risk,
        "rr": rr,
        "reason": reason,
        "candle_time": last["time"],
    }
