from statistics import mean
from .config import settings

def _atr(candles, period=14):
    trs = []
    for i in range(1, len(candles)):
        c, prev = candles[i], candles[i-1]
        trs.append(max(c["high"]-c["low"], abs(c["high"]-prev["close"]), abs(c["low"]-prev["close"])))
    return mean(trs[-period:])

def analyze(symbol, candles):
    # Uses completed 15m candles only; ignores the newest candle in case it is still forming.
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
    recent_low = min(c["low"] for c in data[-21:-1])
    avg_vol = mean(c["volume"] for c in data[-21:-1]) or 0
    vol_ok = avg_vol == 0 or last["volume"] >= avg_vol * 1.15

    signal = None
    reason = ""
    # Long-only paper signals. Breakout or pullback in an established short-term uptrend.
    if last["close"] > recent_high and last["close"] > sma20 > sma50 and vol_ok:
        signal, reason = "BREAKOUT", "Fechamento acima da máxima das 20 candles anteriores, tendência positiva e volume confirmado."
    elif (sma20 > sma50 and last["low"] <= sma20 and last["close"] > sma20
          and last["close"] > last["open"]):
        signal, reason = "PULLBACK", "Reteste da média de 20 períodos com fechamento comprador em tendência positiva."

    if not signal:
        return None

    entry = last["close"]
    stop = entry - 1.5 * atr
    risk_per_unit = entry - stop
    target = entry + max(settings.min_rr, 2.0) * risk_per_unit
    risk_budget = settings.risk_usd
    quantity = min(risk_budget / risk_per_unit, settings.max_order_usd / entry)
    notional = quantity * entry
    actual_risk = quantity * risk_per_unit
    rr = (target - entry) / risk_per_unit
    if notional <= 0 or actual_risk > settings.risk_usd + 0.01 or rr < settings.min_rr:
        return None
    return {
        "symbol": symbol, "kind": signal, "entry": entry, "stop": stop,
        "target": target, "quantity": quantity, "notional": notional,
        "risk": actual_risk, "rr": rr, "reason": reason,
        "candle_time": last["time"],
    }
