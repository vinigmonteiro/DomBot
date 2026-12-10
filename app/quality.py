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


def _relation_score(hctx: dict | None) -> float:
    """Componente relacional: só pontua com amostra confiável e beta positivo."""
    metrics = (hctx or {}).get("correlations") or {}
    m = metrics.get("15m") or {}
    corr, beta, samples = m.get("correlation"), m.get("beta"), m.get("samples", 0)
    if corr is None or beta is None or samples < 30:
        return 0.0
    if corr >= 0.50 and beta > 0:
        return 5.0
    if corr >= 0.25 and beta > 0:
        return 3.0
    return 0.0


def _hype_structure_score(hctx: dict | None, side: str) -> float:
    """Pontua estrutura de preço do HYPE Spot, limitada ao peso de 10 pontos."""
    hctx = hctx or {}
    if not hctx.get("available"):
        return 0.0
    if side == "BUY":
        if hctx.get("breakout_up") and hctx.get("volume_confirmed"):
            return 10.0
        if hctx.get("price_above_sma20"):
            return 7.0
        if hctx.get("pullback_reclaim"):
            return 5.0
    else:
        if hctx.get("breakdown_down") and hctx.get("volume_confirmed"):
            return 10.0
        if hctx.get("price_below_sma20"):
            return 7.0
        if hctx.get("pullback_rejection"):
            return 5.0
    return 0.0


def _momentum_points(rsi, side: str, maximum: float) -> float:
    if rsi is None:
        return 0.0
    if side == "BUY":
        if 52 <= rsi <= 68:
            return maximum
        if 48 <= rsi < 52 or 68 < rsi <= 72:
            return maximum * 0.6
        if 42 <= rsi < 48:
            return maximum * 0.3
    else:
        if 32 <= rsi <= 48:
            return maximum
        if 28 <= rsi < 32 or 48 < rsi <= 52:
            return maximum * 0.6
        if 22 <= rsi < 28:
            return maximum * 0.3
    return 0.0


def _volume_points(volume_ratio, maximum: float) -> float:
    if volume_ratio is None:
        return 0.0
    if volume_ratio >= 1.5:
        return maximum
    if volume_ratio >= 1.15:
        return maximum * 0.7
    if volume_ratio >= 1.0:
        return maximum * 0.3
    return 0.0


def _volatility_points(atr_pct) -> float:
    if atr_pct is None or not isfinite(float(atr_pct)) or atr_pct <= 0:
        return 0.0
    if atr_pct < settings.atr_reduce_threshold_pct:
        return 5.0
    if atr_pct < settings.atr_high_threshold_pct:
        return 3.5
    if atr_pct < settings.atr_block_threshold_pct:
        return 1.5
    return 0.0


def _weighted_confirmation_score(xdiag: dict, hctx: dict | None, signal: dict | None, side: str):
    """Distribuição aprovada: 60% HYPE Spot e 40% xHYPE (score 0-100)."""
    hctx = hctx or {}
    htrend = hctx.get("trend") if hctx.get("available") else None
    xtrend = hctx.get("xhype_trend") or xdiag.get("trend")

    if side == "BUY":
        hype_trend = (25.0 if htrend == "ALTA" else (0.0 if htrend == "BAIXA" else 12.5)) if hctx.get("available") else 0.0
        xhype_trend = 10.0 if xtrend == "ALTA" else (0.0 if xtrend == "BAIXA" else 5.0)
        x_trigger = 15.0 if signal else 0.0
    else:
        hype_trend = (25.0 if htrend == "BAIXA" else (0.0 if htrend == "ALTA" else 12.5)) if hctx.get("available") else 0.0
        xhype_trend = 10.0 if xtrend == "BAIXA" else (0.0 if xtrend == "ALTA" else 5.0)
        x_trigger = 15.0 if signal else 0.0

    h_momentum = _momentum_points(hctx.get("rsi"), side, 15.0)
    h_volume = _volume_points(hctx.get("volume_ratio"), 10.0)
    h_structure = _hype_structure_score(hctx, side)
    x_momentum = _momentum_points(xdiag.get("rsi"), side, 5.0)
    relation = _relation_score(hctx)
    volatility = _volatility_points(xdiag.get("atr_pct"))

    parts = {
        "HYPE Spot — tendência": hype_trend,
        "HYPE Spot — momentum/RSI": h_momentum,
        "HYPE Spot — volume": h_volume,
        "HYPE Spot — estrutura": h_structure,
        "xHYPE — tendência": xhype_trend,
        "xHYPE — gatilho técnico": x_trigger,
        "xHYPE — momentum/RSI": x_momentum,
        "Relação HYPE/xHYPE": relation,
        "Volatilidade xHYPE": volatility,
    }
    return round(sum(parts.values()), 1), parts


def confirmation_score(xdiag: dict, hctx: dict | None, signal: dict | None):
    """Score BUY 0-100: HYPE Spot pesa 60%; xHYPE e relação pesam 40%."""
    return _weighted_confirmation_score(xdiag, hctx, signal, "BUY")

def sell_confirmation_score(xdiag: dict, hctx: dict | None, signal: dict | None):
    """Score SELL 0-100 com a mesma distribuição 60% HYPE Spot / 40% xHYPE."""
    return _weighted_confirmation_score(xdiag, hctx, signal, "SELL")
