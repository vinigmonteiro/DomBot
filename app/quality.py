"""Qualidade dos dados, score de confirmação e ajuste de risco adaptativo."""
from __future__ import annotations
from datetime import datetime, timezone
from math import isfinite
from statistics import mean
from .config import settings


def validate_candles(candles, symbol: str):
    warnings = []
    errors = []
    if not isinstance(candles, list) or len(candles) < 52:
        return {"ok": False, "errors": [f"{symbol}: histórico insuficiente."], "warnings": []}
    times = [int(c.get("time", 0)) for c in candles]
    if times != sorted(times) or len(times) != len(set(times)):
        errors.append(f"{symbol}: timestamps duplicados ou fora de ordem.")
    step = 900
    gaps = [b-a for a, b in zip(times, times[1:]) if b-a != step]
    if gaps:
        warnings.append(f"{symbol}: {len(gaps)} intervalo(s) de candles diferente(s) de 15 minutos.")
        if any(g > 1800 for g in gaps):
            errors.append(f"{symbol}: lacuna superior a 30 minutos no histórico.")
    now = int(datetime.now(timezone.utc).timestamp())
    closed_time = times[-2] if len(times) >= 2 else 0
    age = (now - closed_time) / 60 if closed_time else float("inf")
    if age > settings.max_candle_age_minutes:
        errors.append(f"{symbol}: último candle fechado está desatualizado ({age:.0f} min).")
    for i, c in enumerate(candles):
        try:
            o, h, low, close, vol = (float(c[k]) for k in ("open", "high", "low", "close", "volume"))
            if not all(isfinite(v) for v in (o, h, low, close, vol)) or min(o, h, low, close) <= 0 or vol < 0:
                errors.append(f"{symbol}: OHLCV inválido no candle {i}.")
                break
            if h < max(o, close, low) or low > min(o, close, h):
                errors.append(f"{symbol}: relação OHLC inconsistente no candle {i}.")
                break
        except (KeyError, TypeError, ValueError):
            errors.append(f"{symbol}: candle incompleto no índice {i}.")
            break
    # Última vela fechada: detectar saltos anormais sem bloquear por oscilação normal.
    if len(candles) >= 3:
        prev, last = float(candles[-3]["close"]), float(candles[-2]["close"])
        jump = abs(last / prev - 1) * 100 if prev > 0 else 0
        threshold = settings.max_xhype_jump_pct if symbol == "xHYPE" else settings.max_hype_jump_pct
        if jump > threshold:
            errors.append(f"{symbol}: variação anormal de {jump:.2f}% entre candles fechados.")
    buy_blocked = False
    if candles[-2].get("volume", 0) <= 0:
        warnings.append(f"{symbol}: volume do último candle fechado é zero; novas compras bloqueadas por segurança.")
        buy_blocked = True
    return {"ok": not errors, "errors": errors, "warnings": warnings,
            "buy_blocked": buy_blocked, "age_minutes": age}


def adaptive_risk(atr_pct: float):
    """Multiplicador do orçamento de risco: reduz risco com ATR alto; bloqueia extremo."""
    if atr_pct is None or not isfinite(float(atr_pct)) or atr_pct <= 0:
        return 0.0, "ATR indisponível: novas entradas bloqueadas."
    if atr_pct >= settings.atr_block_threshold_pct:
        return 0.0, f"Volatilidade extrema ({atr_pct:.2f}% ATR): novas entradas bloqueadas."
    if atr_pct >= settings.atr_high_threshold_pct:
        return 0.40, f"Risco reduzido a 40% do orçamento (ATR {atr_pct:.2f}%)."
    if atr_pct >= settings.atr_reduce_threshold_pct:
        return 0.70, f"Risco reduzido a 70% do orçamento (ATR {atr_pct:.2f}%)."
    return 1.0, f"Risco normal (ATR {atr_pct:.2f}%)."


def confirmation_score(xdiag: dict, hctx: dict | None, signal: dict | None):
    """Score explicável de 0-100; nunca substitui os gatilhos técnicos obrigatórios."""
    score = 0.0
    parts = {}
    htrend = (hctx or {}).get("trend")
    xtrend = (hctx or {}).get("xhype_trend") or xdiag.get("trend")
    parts["Tendência HYPE"] = 20 if htrend == "ALTA" else (0 if htrend == "BAIXA" else 8)
    parts["Tendência xHYPE"] = 20 if xtrend == "ALTA" else (0 if xtrend == "BAIXA" else 8)
    rsi = xdiag.get("rsi")
    parts["Momentum RSI"] = 15 if rsi is not None and 50 <= rsi <= 68 else (8 if rsi is not None and 45 <= rsi < 50 else (4 if rsi is not None and 30 <= rsi < 45 else 0))
    vol = xdiag.get("volume_ratio")
    parts["Volume"] = 15 if vol is not None and vol >= 1.5 else (10 if vol is not None and vol >= 1.15 else 0)
    parts["Gatilho técnico"] = 15 if signal else 0
    corr = ((hctx or {}).get("correlations") or {}).get("15m", {}).get("correlation")
    beta = ((hctx or {}).get("correlations") or {}).get("15m", {}).get("beta")
    parts["Relação HYPE/xHYPE"] = 10 if corr is not None and corr >= 0.4 and beta is not None and beta > 0 else (5 if corr is not None and corr > 0 else 0)
    atr_pct = xdiag.get("atr_pct")
    parts["Volatilidade"] = 5 if atr_pct is not None and 0 < atr_pct < settings.atr_high_threshold_pct else (2 if atr_pct is not None and atr_pct < settings.atr_block_threshold_pct else 0)
    score = sum(parts.values())
    return round(score, 1), parts


def sell_confirmation_score(xdiag: dict, hctx: dict | None, signal: dict | None):
    """Score descritivo SELL 0-100; informativo, não substitui gatilhos nem bloqueia redução de inventário."""
    parts = {}
    htrend = (hctx or {}).get("trend")
    xtrend = (hctx or {}).get("xhype_trend") or xdiag.get("trend")
    parts["Tendência HYPE"] = 20 if htrend == "BAIXA" else (8 if htrend == "LATERAL / MISTA" else 0)
    parts["Tendência xHYPE"] = 20 if xtrend == "BAIXA" else (8 if xtrend == "LATERAL/MISTA" else 0)
    rsi = xdiag.get("rsi")
    parts["Momentum vendedor"] = 15 if rsi is not None and rsi < 40 else (8 if rsi is not None and rsi < 50 else 0)
    vol = xdiag.get("volume_ratio")
    parts["Volume"] = 15 if vol is not None and vol >= 1.5 else (10 if vol is not None and vol >= 1.15 else 0)
    parts["Gatilho vendedor"] = 15 if signal else 0
    corr = ((hctx or {}).get("correlations") or {}).get("15m", {}).get("correlation")
    beta = ((hctx or {}).get("correlations") or {}).get("15m", {}).get("beta")
    parts["Relação HYPE/xHYPE"] = 10 if corr is not None and corr >= 0.4 and beta is not None and beta > 0 else (5 if corr is not None and corr > 0 else 0)
    atr_pct = xdiag.get("atr_pct")
    parts["Volatilidade"] = 5 if atr_pct is not None and 0 < atr_pct < settings.atr_high_threshold_pct else (2 if atr_pct is not None and atr_pct < settings.atr_block_threshold_pct else 0)
    return round(sum(parts.values()), 1), parts
