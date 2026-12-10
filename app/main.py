import logging, time
from datetime import datetime
from statistics import mean
from zoneinfo import ZoneInfo
from .config import settings
from .market import get_candles, get_wallet_token_balance, get_hype_spot_candles
from .quality import validate_candles, adaptive_risk, confirmation_score, sell_confirmation_score
from .strategy import evaluate, evaluate_sell
from .storage import (daily_report_already_sent, mark_daily_report_sent,
    hourly_report_already_sent, mark_hourly_report_sent)
from .paper_portfolio import (initialize as initialize_portfolio, snapshot as portfolio_snapshot,
    open_trades, counts_since, has_trade, open_trade, close_triggered, performance,
    realized_losses_since, update_trailing_stops, record_equity_snapshot, is_initialized)

from .telegram import send
from .analytics_history import record_context, get_context_summary

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
SAO_PAULO = ZoneInfo("America/Sao_Paulo")
latest_snapshot = None

def _pnl_label(value):
    return f"+US${value:.2f}" if value > 0 else (f"-US${abs(value):.2f}" if value < 0 else "US$0.00")

def _trend(candles):
    data = candles[:-1]
    if len(data) < 50: return 'Histórico insuficiente para classificar tendência'
    closes = [c['close'] for c in data]
    sma20, sma50 = mean(closes[-20:]), mean(closes[-50:])
    if closes[-1] > sma20 > sma50: label = 'ALTA'
    elif closes[-1] < sma20 < sma50: label = 'BAIXA'
    else: label = 'LATERAL / MISTA'
    return f"{label} | SMA20 ${sma20:.8f} | SMA50 ${sma50:.8f}"


def _pearson(xs, ys):
    if len(xs) != len(ys) or len(xs) < 10:
        return None
    mx, my = mean(xs), mean(ys)
    dx, dy = [v - mx for v in xs], [v - my for v in ys]
    denom = (sum(v * v for v in dx) * sum(v * v for v in dy)) ** 0.5
    return sum(a * b for a, b in zip(dx, dy)) / denom if denom else None



def _window_returns(xmap, hmap, interval_count):
    """Retornos xHYPE/HYPE para janelas alinhadas de N candles de 15m."""
    step = 15 * 60
    common = sorted(set(xmap) & set(hmap))
    rx, rh, end_times = [], [], []
    for current in common:
        previous = current - interval_count * step
        if previous not in xmap or previous not in hmap:
            continue
        # Exige todos os timestamps intermediários para evitar saltos/gaps.
        if any((current - k * step) not in xmap or
               (current - k * step) not in hmap
               for k in range(interval_count + 1)):
            continue
        xp, xc = xmap[previous]["close"], xmap[current]["close"]
        hp, hc = hmap[previous]["close"], hmap[current]["close"]
        if min(xp, xc, hp, hc) <= 0:
            continue
        rx.append(xc / xp - 1.0)
        rh.append(hc / hp - 1.0)
        end_times.append(current)
    return rx, rh, end_times


def _correlation_beta(rx, rh, minimum=10):
    if len(rx) != len(rh) or len(rx) < minimum:
        return None, None, len(rx)
    mx, mh = mean(rx), mean(rh)
    dx = [v - mx for v in rx]
    dh = [v - mh for v in rh]
    var_h = sum(v * v for v in dh)
    denom = (sum(v * v for v in dx) * var_h) ** 0.5
    corr = sum(a * b for a, b in zip(dx, dh)) / denom if denom else None
    beta = sum(a * b for a, b in zip(dx, dh)) / var_h if var_h else None
    return corr, beta, len(rx)


def _lag_analysis(xmap, hmap, max_lag=4):
    """Testa se HYPE antecede xHYPE (lag positivo) ou o inverso."""
    rx, rh, tx = _window_returns(xmap, hmap, 1)
    x_by_time = dict(zip(tx, rx))
    h_by_time = dict(zip(tx, rh))
    candidates = []
    step = 15 * 60
    for lag in range(-max_lag, max_lag + 1):
        xs, hs = [], []
        for t, hype_return in h_by_time.items():
            x_time = t + lag * step
            if x_time in x_by_time:
                xs.append(x_by_time[x_time])
                hs.append(hype_return)
        corr, _, n = _correlation_beta(xs, hs, minimum=20)
        if corr is not None:
            candidates.append((abs(corr), corr, lag, n))
    if not candidates:
        return {"correlation": None, "lag_candles": None, "samples": 0}
    _, corr, lag, n = max(candidates, key=lambda item: item[0])
    return {"correlation": corr, "lag_candles": lag, "samples": n}


def _market_indicators(candles):
    """Indicadores básicos calculados apenas com candles fechados."""
    data = candles[:-1]
    if len(data) < 50:
        return {"available": False}
    closes = [c["close"] for c in data]
    sma20, sma50 = mean(closes[-20:]), mean(closes[-50:])
    changes = [closes[i] - closes[i - 1] for i in range(1, len(closes))]
    gains = [max(v, 0.0) for v in changes[-14:]]
    losses = [max(-v, 0.0) for v in changes[-14:]]
    avg_gain, avg_loss = mean(gains), mean(losses)
    rsi = 100.0 if avg_loss == 0 and avg_gain > 0 else (50.0 if avg_loss == 0 else 100 - 100 / (1 + avg_gain / avg_loss))
    trs = []
    for i in range(1, len(data)):
        cur, prev = data[i], data[i - 1]
        trs.append(max(cur["high"] - cur["low"], abs(cur["high"] - prev["close"]), abs(cur["low"] - prev["close"])))
    atr = mean(trs[-14:]) if trs else 0.0
    avg_volume = mean(c["volume"] for c in data[-21:-1])
    volume_ratio = data[-1]["volume"] / avg_volume if avg_volume > 0 else None
    last = data[-1]
    previous_20 = data[-21:-1]
    recent_high = max(c["high"] for c in previous_20)
    recent_low = min(c["low"] for c in previous_20)
    price_above_sma20 = last["close"] > sma20
    price_below_sma20 = last["close"] < sma20
    breakout_up = last["close"] > recent_high
    breakdown_down = last["close"] < recent_low
    pullback_reclaim = last["low"] <= sma20 and last["close"] > sma20 and last["close"] > last["open"]
    pullback_rejection = last["high"] >= sma20 and last["close"] < sma20 and last["close"] < last["open"]
    volume_confirmed = volume_ratio is not None and volume_ratio >= 1.15
    if last["close"] > sma20 > sma50:
        trend = "ALTA"
    elif last["close"] < sma20 < sma50:
        trend = "BAIXA"
    else:
        trend = "LATERAL / MISTA"
    return {
        "available": True, "price": last["close"], "trend": trend,
        "sma20": sma20, "sma50": sma50, "rsi": rsi,
        "atr": atr, "atr_pct": atr / last["close"] * 100 if last["close"] else 0,
        "volume_ratio": volume_ratio,
        "price_above_sma20": price_above_sma20,
        "price_below_sma20": price_below_sma20,
        "breakout_up": breakout_up, "breakdown_down": breakdown_down,
        "pullback_reclaim": pullback_reclaim,
        "pullback_rejection": pullback_rejection,
        "volume_confirmed": volume_confirmed,
        "recent_high_20": recent_high, "recent_low_20": recent_low,
    }


def _hyperliquid_context(xhype_candles, hype_candles, spot_coin="HYPE/USDC"):
    """Analisa HYPE Spot, correlação e beta variável em candles fechados."""
    if not hype_candles or len(hype_candles) < 50:
        return {"available": False, "reason": "Histórico HYPE insuficiente."}

    # Exclui candle mais recente, que pode ainda estar em formação.
    xdata, hdata = xhype_candles[:-1], hype_candles[:-1]
    xmap = {c["time"]: c for c in xdata}
    hmap = {c["time"]: c for c in hdata}
    if len(xmap) < 50 or len(hmap) < 50:
        return {"available": False, "reason": "Histórico fechado insuficiente."}

    metrics = {}
    for label, intervals in (("15m", 1), ("1h", 4), ("4h", 16)):
        rx, rh, _ = _window_returns(xmap, hmap, intervals)
        corr, beta, samples = _correlation_beta(rx[-100:], rh[-100:])
        metrics[label] = {
            "correlation": corr, "beta": beta, "samples": min(samples, 100)
        }

    lag = _lag_analysis(xmap, hmap)
    hype_indicators = _market_indicators(hype_candles)
    if not hype_indicators.get("available"):
        return {"available": False, "reason": "Indicadores HYPE Spot indisponíveis."}
    bias = hype_indicators["trend"]
    sma20, sma50 = hype_indicators["sma20"], hype_indicators["sma50"]
    last = hdata[-1]

    xlast = xdata[-1]
    xcloses = [c["close"] for c in xdata]
    xsma20, xsma50 = mean(xcloses[-20:]), mean(xcloses[-50:])
    if xlast["close"] > xsma20 > xsma50:
        xbias = "ALTA"
    elif xlast["close"] < xsma20 < xsma50:
        xbias = "BAIXA"
    else:
        xbias = "LATERAL / MISTA"

    if xbias == bias and bias in ("ALTA", "BAIXA"):
        agreement = "ALINHADOS"
    elif xbias in ("ALTA", "BAIXA") and bias in ("ALTA", "BAIXA") and xbias != bias:
        agreement = "DIVERGÊNCIA"
    else:
        agreement = "SEM CONFIRMAÇÃO"

    change_1h = ((last["close"] / hdata[-5]["close"]) - 1) * 100
    primary = metrics["15m"]
    return {
        "available": True, "source": "Hyperliquid Spot", "spot_coin": spot_coin,
        "price": last["close"], "trend": bias,
        "sma20": sma20, "sma50": sma50, "rsi": hype_indicators["rsi"],
        "atr": hype_indicators["atr"], "atr_pct": hype_indicators["atr_pct"],
        "volume_ratio": hype_indicators["volume_ratio"], "change_1h_pct": change_1h,
        "price_above_sma20": hype_indicators["price_above_sma20"],
        "price_below_sma20": hype_indicators["price_below_sma20"],
        "breakout_up": hype_indicators["breakout_up"],
        "breakdown_down": hype_indicators["breakdown_down"],
        "pullback_reclaim": hype_indicators["pullback_reclaim"],
        "pullback_rejection": hype_indicators["pullback_rejection"],
        "volume_confirmed": hype_indicators["volume_confirmed"],
        "recent_high_20": hype_indicators["recent_high_20"],
        "recent_low_20": hype_indicators["recent_low_20"],
        # Compatibilidade com campos do relatório anterior.
        "correlation": primary["correlation"],
        "correlation_samples": primary["samples"],
        "correlations": metrics, "lag": lag,
        "xhype_trend": xbias, "agreement": agreement,
    }



def _operation_rationale(signal, xdiag, hctx, score, score_parts, risk_factor, risk_message, equity):
    """Monta e congela o racional a partir dos indicadores disponíveis na abertura."""
    side = signal.get("side", "BUY")
    checks = xdiag.get("checks", {}) or {}
    passed = [name for name, ok in checks.items() if ok]
    pending = [name for name, ok in checks.items() if not ok]
    xtrend = xdiag.get("trend", "indisponível")
    htrend = hctx.get("trend", "indisponível") if hctx.get("available") else "indisponível"
    hline = (f"HYPE Spot {htrend}; preço ${hctx.get('price', 0):.6f}; RSI {hctx.get('rsi', 0):.1f}; "
             f"ATR {hctx.get('atr_pct', 0):.2f}%; volume {hctx.get('volume_ratio'):.2f}x"
             if hctx.get("available") and hctx.get("volume_ratio") is not None else
             (f"HYPE Spot {htrend}; referência sem todos os indicadores." if hctx.get("available") else
              f"HYPE Spot indisponível ({hctx.get('reason', 'sem dados')}); não foi usado como confirmação."))
    corr = (hctx.get("correlations", {}).get("15m", {}).get("correlation") if hctx.get("available") else None)
    beta = (hctx.get("correlations", {}).get("15m", {}).get("beta") if hctx.get("available") else None)
    corr_line = f"Correlação 15m {corr:+.3f}; beta observado {beta:+.2f}x." if corr is not None and beta is not None else "Correlação/beta indisponíveis."
    if side == "SELL":
        rationale = signal.get("reason", "Gatilho vendedor confirmado pelos critérios técnicos do xHYPE.")
        directional = "HYPE Spot é contexto; a venda reduz inventário xHYPE e não abre short."
    else:
        rationale = signal.get("reason", "Gatilho comprador confirmado pelos critérios técnicos do xHYPE.")
        directional = f"Filtro HYPE: {hctx.get('buy_filter', 'sem informação adicional')}"
    stop_distance = abs(float(signal['entry']) - float(signal['stop']))
    risk_usd = float(signal.get("risk", 0))
    risk_pct = (risk_usd / equity * 100) if equity > 0 else 0.0
    exposure_pct = (float(signal.get("notional", 0)) / equity * 100) if equity > 0 else 0.0
    reason_lines = [
        f"🧠 RACIONAL — {'VENDA' if side == 'SELL' else 'COMPRA'} {signal.get('kind', 'SINAL')} xHYPE",
        f"• Gatilho: {rationale}",
        f"• xHYPE: tendência {xtrend}; preço ${xdiag.get('price', signal['entry']):.8f}; SMA20 ${xdiag.get('sma20', 0):.8f}; SMA50 ${xdiag.get('sma50', 0):.8f}.",
        f"• Momentum/volatilidade: RSI {xdiag.get('rsi'):.1f}; ATR {xdiag.get('atr_pct', 0):.2f}%; volume {xdiag.get('volume_ratio'):.2f}x a média." if xdiag.get('rsi') is not None and xdiag.get('volume_ratio') is not None else f"• Momentum/volatilidade: RSI {xdiag.get('rsi') if xdiag.get('rsi') is not None else 'n/d'}; ATR {xdiag.get('atr_pct', 0):.2f}%; volume {xdiag.get('volume_ratio') if xdiag.get('volume_ratio') is not None else 'n/d'}.",
        f"• Condições confirmadas: {', '.join(passed) if passed else 'gatilho retornado pela estratégia; ver observações abaixo'}.",
        f"• Condições não confirmadas: {', '.join(pending) if pending else 'nenhuma'}.",
        f"• {hline}", f"• {corr_line}", f"• Contexto direcional: {directional}",
        f"• Score informativo: {score:.1f}/100 (mínimo configurado {settings.min_signal_score:.0f}; score não substitui os gatilhos).",
        "• Componentes do score: " + ", ".join(f"{name} {value:.0f}" for name, value in score_parts.items()) + ".",
        f"• Risco efetivo: US${risk_usd:.2f} ({risk_pct:.2f}% do patrimônio); limite-base {settings.risk_pct:.1%} × fator adaptativo {risk_factor:.0%}.",
        f"• Exposição: US${signal.get('notional', 0):.2f} ({exposure_pct:.2f}% do patrimônio; teto {settings.max_allocation_pct:.0%}).",
        f"• Gestão: stop ${signal['stop']:.8f} (distância ${stop_distance:.8f}); alvo ${signal['target']:.8f}; R:R {signal['rr']:.2f}:1.",
        f"• Tese invalidada se o preço atingir o stop em ${signal['stop']:.8f}; o alvo está em ${signal['target']:.8f}.",
        f"• Ajuste de risco: {risk_message}",
    ]
    context = {
        "side": side, "kind": signal.get("kind"), "reason": rationale, "score": score,
        "score_parts": score_parts, "xdiag": xdiag, "hype_context": hctx,
        "risk_factor": risk_factor, "risk_message": risk_message,
        "equity_at_entry": equity, "risk_usd": risk_usd, "risk_pct_equity": risk_pct,
        "notional": signal.get("notional"), "exposure_pct_equity": exposure_pct,
        "entry": signal.get("entry"), "stop": signal.get("stop"), "target": signal.get("target"),
        "rr": signal.get("rr"), "candle_time": signal.get("candle_time"),
    }
    return "\n".join(reason_lines), context


def send_hourly_report_if_due():
    global latest_snapshot
    now = datetime.now(SAO_PAULO)
    report_hour = now.strftime('%Y-%m-%d %H')
    if hourly_report_already_sent(report_hour) or not latest_snapshot:
        return
    snap = latest_snapshot
    pf = snap['portfolio']
    open_items = pf['open_trades']
    action = snap.get('action_signal')
    action_text = (f"{action['side']} {action['kind']} | entrada ${action['entry']:.8f}, stop ${action['stop']:.8f}, alvo ${action['target']:.8f}"
                   if action else 'Nenhum gatilho confirmado neste candle.')
    lines = [
        f"🕐 DOMBOT — CARTEIRA PAPER xHYPE | {now.strftime('%d/%m/%Y %H:%M')} (Brasília)",
        f"Preço xHYPE: ${snap['price']:.8f}",
        f"Patrimônio simulado: US${pf['equity']:.2f}",
        f"Saldo xHYPE livre: {pf['xhype_free']:.8f}",
        f"Caixa simulado livre: US${pf['cash_free']:.2f}",
        f"Alocação máxima por operação: {settings.max_allocation_pct:.0%} do patrimônio",
        f"Análise: {action_text}",
        f"Tendência xHYPE: {snap['trend']}",
        f"RSI(14): {snap['diagnostics'].get('rsi'):.1f}" if snap['diagnostics'].get('rsi') is not None else 'RSI(14): indisponível',
        f"ATR: ${snap['diagnostics'].get('atr', 0):.8f} ({snap['diagnostics'].get('atr_pct', 0):.2f}%)",
        f"Volume: {snap['diagnostics'].get('volume_ratio'):.2f}x média" if snap['diagnostics'].get('volume_ratio') is not None else 'Volume: indisponível',
        f"Score de confirmação: {snap.get('buy_score', 0):.1f}/100 (mínimo {settings.min_signal_score:.0f})",
        f"Ajuste adaptativo de risco: {snap.get('risk_factor', 0):.0%} | {snap.get('risk_message', 'n/d')}",
        'Gatilhos:',
        *[f"• {'OK' if ok else 'PENDENTE'} — {name}" for name, ok in snap['diagnostics'].get('checks', {}).items()],
        *[f"⚠️ {w}" for w in snap['diagnostics'].get('warnings', [])],
        *[f"ℹ️ {r}" for r in snap['diagnostics'].get('reasons', [])[:3]],
        '', f"Operações abertas: {len(open_items)}/{settings.max_positions}",
    ]
    for t in open_items:
        lines.append(f"• #{t['id']} {t['side']} {t['quantity']:.6f} xHYPE | entrada ${t['entry']:.8f} | stop ${t['stop']:.8f} | alvo ${t['target']:.8f}")
    lines += [f"Operações iniciadas hoje: {counts_since('day')}/{settings.daily_trade_limit}",
              f"Operações iniciadas na semana: {counts_since('week')}/{settings.weekly_trade_limit}"]
    hctx = snap.get('hyperliquid', {'available': False})
    if hctx.get('available'):
        lines += ['', f"HYPE Spot/USDC — Hyperliquid ({hctx.get('spot_coin', '@spot')}): ${hctx['price']:.6f} | tendência {hctx['trend']} | variação 1h {hctx['change_1h_pct']:+.2f}%",
                  f"HYPE Spot: SMA20 ${hctx['sma20']:.6f} | SMA50 ${hctx['sma50']:.6f} | RSI {hctx['rsi']:.1f} | ATR {hctx['atr_pct']:.2f}% | volume {hctx['volume_ratio']:.2f}x" if hctx.get('volume_ratio') is not None else f"HYPE Spot: SMA20 ${hctx['sma20']:.6f} | SMA50 ${hctx['sma50']:.6f} | RSI {hctx['rsi']:.1f} | ATR {hctx['atr_pct']:.2f}% | volume n/d"]
        for label in ('15m', '1h', '4h'):
            m = hctx.get('correlations', {}).get(label, {})
            corr = m.get('correlation'); beta = m.get('beta')
            lines.append(f"{label}: corr. {corr:+.3f}" if corr is not None else f"{label}: corr. n/d")
            if beta is not None: lines[-1] += f" | beta {beta:+.2f}x | {m.get('samples', 0)} pares"
        lag = hctx.get('lag', {})
        lines.append(f"Defasagem: {lag.get('lag_candles')} candles | corr. {lag.get('correlation')}")
        lines.append(f"Alinhamento direcional: {hctx.get('agreement')} (xHYPE {hctx.get('xhype_trend')})")
        lines.append("Beta observado: sensibilidade móvel do xHYPE ao HYPE Spot; variável, não fixado em 3x.")
        lines.append(f"Filtro de compra HYPE: {snap.get('hype_buy_filter', 'indisponível')}")
    perf = performance(snap['price'])
    daily_loss = realized_losses_since('day')
    weekly_loss = realized_losses_since('week')
    daily_cap = pf['equity'] * settings.daily_loss_limit_pct
    weekly_cap = pf['equity'] * settings.weekly_loss_limit_pct
    lines += ['', 'GESTÃO DE RISCO E DESEMPENHO',
        f"Risco máximo/operação: {settings.risk_pct:.1%} | exposição máxima: {settings.max_allocation_pct:.0%}",
        f"Perda realizada hoje: US${daily_loss:.2f}/US${daily_cap:.2f}",
        f"Perda realizada semana: US${weekly_loss:.2f}/US${weekly_cap:.2f}",
        f"P&L realizado acumulado: {_pnl_label(perf['realized_pnl'])}",
        f"P&L potencial das operações abertas: {_pnl_label(perf.get('unrealized_pnl', 0))}",
        f"Taxa de acerto: {perf.get('win_rate_pct', 0):.1f}% | Profit factor: {perf.get('profit_factor', 0):.2f}",
        f"Drawdown atual/máximo observado: {pf.get('drawdown_pct', 0):.2f}% / {perf.get('max_drawdown_pct', 0):.2f}%"]
    lines += [f"Score de confirmação: {snap.get('buy_score', 0):.1f}/100 | componentes: " + ', '.join(f"{k} {v:.0f}" for k, v in snap.get('score_parts', {}).items())]
    for warning in snap.get('data_warnings', []):
        lines.append(f"⚠️ Qualidade dos dados: {warning}")
    hist = get_context_summary(24)
    if int(hist.get('readings') or 0):
        lines += ['', f"Histórico 24h HYPE/xHYPE: {int(hist.get('readings') or 0)} leituras | corr média 15m {hist.get('avg_corr_15m')} | 1h {hist.get('avg_corr_1h')} | 4h {hist.get('avg_corr_4h')}",
                  f"Beta médio 24h: 1h {hist.get('avg_beta_1h')} | 4h {hist.get('avg_beta_4h')} | alinhados {int(hist.get('aligned') or 0)} | divergências {int(hist.get('divergences') or 0)} | sem confirmação {int(hist.get('unconfirmed') or 0)}"]
    lines.append('Simulação PAPER: nenhuma ordem real enviada. A alavancagem do xHYPE é tratada como característica de mercado; o bot não toma empréstimo nem usa margem.')
    send('\n'.join(lines))
    mark_hourly_report_sent(report_hour)


def send_daily_report_if_due():
    now = datetime.now(SAO_PAULO)
    if not latest_snapshot or now.hour < 21:
        return
    date = now.date().isoformat()
    if daily_report_already_sent(date):
        return
    pf = performance(latest_snapshot['price'] if latest_snapshot else 0.0)
    total = pf['closed']; wins = pf['wins']; losses = pf['losses']
    win_rate = wins / total * 100 if total else 0.0
    pnl = pf['realized_pnl']
    send(f"📊 RELATÓRIO DIÁRIO — {now.strftime('%d/%m/%Y')}\nDomBot | xHYPE | PAPER spot\n\nOperações encerradas: {total}\nPositivas: {wins} | Negativas: {losses}\nTaxa de acerto: {win_rate:.1f}%\nResultado realizado acumulado: {_pnl_label(pnl)}\nPatrimônio simulado: US${pf['equity']:.2f}\nSaldo xHYPE: {pf['xhype_free']:.8f}\nCaixa simulado: US${pf['cash_free']:.2f}\nOperações abertas: {pf['open_count']}/{settings.max_positions}\nLimite por operação: {settings.max_allocation_pct:.0%} do patrimônio\nNenhuma transação real enviada.")
    mark_daily_report_sent(date)

def cycle():
    global latest_snapshot
    logging.info('Ciclo PAPER spot xHYPE iniciado.')
    candles = get_candles('xHYPE', settings.xhype_mint)
    x_quality = validate_candles(candles, 'xHYPE')
    if not x_quality['ok']:
        message = '⛔ Dados xHYPE inconsistentes; ciclo suspenso sem abrir/fechar operações: ' + ' | '.join(x_quality['errors'])
        logging.error(message)
        send(message)
        return
    price = candles[-2]['close']
    if not is_initialized():
        wallet_balance = get_wallet_token_balance()
        initialize_portfolio(wallet_balance, price)  # snapshot on-chain somente uma vez
    else:
        wallet_balance = None  # não consulta nem sincroniza carteira real após a inicialização
    closed = close_triggered(candles[-2])
    for item in closed:
        detail = ''
        if item['side'] == 'SELL':
            detail = (f"\nRecompra com caixa disponível: {item['quantity_rebought']:.8f} xHYPE"
                      f"\nRedução definitiva do inventário: {item['quantity_not_rebought']:.8f} xHYPE"
                      f"\nCaixa utilizado: US${item['cash_used_to_close']:.2f}")
        send(f"📕 PAPER {item['side']} ENCERRADO #{item['id']} — {item['reason']}\nSaída: ${item['exit']:.8f}\nResultado: {_pnl_label(item['pnl'])}{detail}")

    pf = portfolio_snapshot(price)
    equity = pf['equity']
    buy_signal, buy_diag = evaluate('xHYPE', candles, equity, max(equity, 0.0))
    sell_signal, sell_diag = evaluate_sell(candles)
    trailing_changes = update_trailing_stops(candles[-2], float(buy_diag.get('atr') or 0.0))
    for change in trailing_changes:
        send(f"🔒 PAPER trailing stop atualizado #{change['id']} {change['side']}: ${change['old_stop']:.8f} → ${change['new_stop']:.8f}")

    # HYPE Spot é consultado antes de qualquer nova entrada. Se a referência
    # estiver indisponível, compras ficam bloqueadas por segurança; saídas xHYPE
    # continuam possíveis para reduzir inventário/risco.
    try:
        hype_candles, hype_spot_coin = get_hype_spot_candles()
        h_quality = validate_candles(hype_candles, 'HYPE Spot')
        if not h_quality['ok']:
            raise RuntimeError('; '.join(h_quality['errors']))
        hype_context = _hyperliquid_context(candles, hype_candles, hype_spot_coin)
        hype_context['data_warnings'] = h_quality.get('warnings', [])
    except Exception as exc:
        logging.warning('HYPE Spot indisponível: %s', type(exc).__name__)
        hype_context = {'available': False, 'reason': type(exc).__name__}

    hype_buy_filter = 'BLOQUEADO — HYPE Spot indisponível; sem confirmação direcional.'
    buy_allowed = False
    if hype_context.get('available') and not x_quality.get('buy_blocked') and not any('volume do último candle fechado é zero' in w for w in (hype_context.get('data_warnings') or [])):
        hype_trend = hype_context.get('trend')
        if hype_trend == 'BAIXA':
            hype_buy_filter = 'BLOQUEADO — HYPE Spot em tendência de baixa.'
        elif hype_trend == 'ALTA':
            # Quando xHYPE não confirma tendência de alta, exige confirmação
            # reforçada: volume >=1.5x e RSI acima de 50 no próprio xHYPE.
            x_rsi = buy_diag.get('rsi')
            x_volume = buy_diag.get('volume_ratio')
            xhype_trend = hype_context.get('xhype_trend')
            if xhype_trend == 'ALTA':
                buy_allowed = True
                hype_buy_filter = 'LIBERADO — HYPE Spot em alta e xHYPE alinhado.'
            elif x_rsi is not None and x_rsi > 50 and x_volume is not None and x_volume >= 1.5:
                buy_allowed = True
                hype_buy_filter = 'LIBERADO COM CONFIRMAÇÃO REFORÇADA — HYPE Spot em alta; xHYPE divergente, RSI>50 e volume>=1.5x.'
            else:
                hype_buy_filter = 'AGUARDANDO — HYPE Spot em alta, mas xHYPE divergente; exige RSI>50 e volume>=1.5x.'
        else:
            x_rsi = buy_diag.get('rsi')
            x_volume = buy_diag.get('volume_ratio')
            if x_rsi is not None and x_rsi > 50 and x_volume is not None and x_volume >= 1.5:
                buy_allowed = True
                hype_buy_filter = 'LIBERADO COM CONFIRMAÇÃO REFORÇADA — HYPE Spot lateral; RSI>50 e volume>=1.5x no xHYPE.'
            else:
                hype_buy_filter = 'AGUARDANDO — HYPE Spot lateral/misto; exige RSI>50 e volume>=1.5x no xHYPE.'

    if x_quality.get('buy_blocked'):
        hype_buy_filter = 'BLOQUEADO — volume xHYPE inválido no último candle fechado.'
    elif hype_context.get('available') and any('volume do último candle fechado é zero' in w for w in (hype_context.get('data_warnings') or [])):
        hype_buy_filter = 'BLOQUEADO — volume HYPE Spot inválido no último candle fechado.'
    if hype_context.get('available'):
        hype_context['buy_filter'] = hype_buy_filter
    buy_score, buy_score_parts = confirmation_score(buy_diag, hype_context, buy_signal)
    sell_score, sell_score_parts = sell_confirmation_score(sell_diag, hype_context, sell_signal)
    risk_factor, risk_message = adaptive_risk((sell_diag if sell_signal else buy_diag).get('atr_pct'))
    # Venda simulada continua baseada nos gatilhos próprios do xHYPE; o HYPE
    # é filtro direcional de novas compras, não impede redução de inventário.
    score_allowed = buy_score >= settings.min_signal_score
    score_parts = buy_score_parts
    action_signal = (sell_signal if pf['xhype_free'] > 0 and risk_factor > 0 else None) or (buy_signal if pf['cash_free'] > 0 and buy_allowed and score_allowed and risk_factor > 0 else None)
    diagnostics = sell_diag if action_signal and action_signal.get('side') == 'SELL' else buy_diag
    counts_day, counts_week = counts_since('day'), counts_since('week')
    current_open = open_trades()
    open_count = len(current_open)
    if buy_signal and pf['cash_free'] > 0 and not buy_allowed:
        diagnostics.setdefault('warnings', []).append(hype_buy_filter)
    if buy_signal and buy_allowed and not score_allowed:
        diagnostics.setdefault('warnings', []).append(f"Score {buy_score:.1f}/100 abaixo do mínimo {settings.min_signal_score:.0f}; compra bloqueada.")
    if buy_signal and risk_factor <= 0:
        diagnostics.setdefault('warnings', []).append(risk_message)
    diagnostics.setdefault('warnings', []).extend(x_quality.get('warnings', []))
    diagnostics.setdefault('warnings', []).extend((hype_context.get('data_warnings') or []) if hype_context.get('available') else [])
    if action_signal and current_open and any(t['side'] != action_signal['side'] for t in current_open):
        send('ℹ️ Novo sinal aguardando: há operação aberta no sentido oposto; o DomBot evita misturar posições compradas e vendas em aberto.')
        action_signal = None
    if action_signal and not has_trade(action_signal['side'], action_signal['candle_time']):
        daily_loss = realized_losses_since('day')
        weekly_loss = realized_losses_since('week')
        daily_loss_cap = equity * settings.daily_loss_limit_pct
        weekly_loss_cap = equity * settings.weekly_loss_limit_pct
        if settings.daily_loss_limit_pct > 0 and daily_loss >= daily_loss_cap:
            send(f"⛔ Sinal {action_signal['side']} ignorado: limite de perda diária atingido (US${daily_loss:.2f}/US${daily_loss_cap:.2f}, {settings.daily_loss_limit_pct:.1%} do patrimônio).")
            action_signal = None
        elif settings.weekly_loss_limit_pct > 0 and weekly_loss >= weekly_loss_cap:
            send(f"⛔ Sinal {action_signal['side']} ignorado: limite de perda semanal atingido (US${weekly_loss:.2f}/US${weekly_loss_cap:.2f}, {settings.weekly_loss_limit_pct:.1%} do patrimônio).")
            action_signal = None
        elif counts_day >= settings.daily_trade_limit or counts_week >= settings.weekly_trade_limit:
            send(f"⛔ Sinal {action_signal['side']} ignorado: limite diário/semanal atingido ({counts_day}/{settings.daily_trade_limit}; {counts_week}/{settings.weekly_trade_limit}).")
            action_signal = None
        elif open_count >= settings.max_positions:
            send(f"ℹ️ Sinal {action_signal['side']} ignorado: limite de {settings.max_positions} operações abertas atingido.")
            action_signal = None
        else:
            stop_distance = abs(action_signal['entry'] - action_signal['stop'])
            risk_budget = equity * settings.risk_pct * risk_factor
            allocation_budget = equity * settings.max_allocation_pct
            risk_limited_qty = risk_budget / stop_distance if stop_distance > 0 else 0
            allocation_qty = allocation_budget / price if price > 0 else 0
            max_qty = pf['xhype_free'] if action_signal['side'] == 'SELL' else (pf['cash_free'] / price if price > 0 else 0)
            action_signal['quantity'] = min(risk_limited_qty, allocation_qty, max_qty)
            action_signal['notional'] = action_signal['quantity'] * price
            action_signal['risk'] = action_signal['quantity'] * stop_distance
            if action_signal['quantity'] <= 0:
                send(f"ℹ️ Sinal {action_signal['side']} confirmado, mas sem saldo livre adequado. xHYPE livre: {pf['xhype_free']:.8f}; caixa: US${pf['cash_free']:.2f}.")
            else:
                trade_id, error = open_trade(action_signal)
                if error:
                    send(f"⚠️ Sinal paper não executado: {error}")
                elif trade_id:
                    selected_score = sell_score if action_signal['side'] == 'SELL' else buy_score
                    selected_parts = sell_score_parts if action_signal['side'] == 'SELL' else buy_score_parts
                    rationale_text, decision_context = _operation_rationale(
                        action_signal, diagnostics, hype_context, selected_score, selected_parts,
                        risk_factor, risk_message, equity)
                    action_signal['decision_context'] = decision_context
                    # Atualiza o contexto persistido no registro recém-aberto; open_trade já recebeu o sinal,
                    # portanto a gravação detalhada ocorre por função dedicada no módulo da carteira.
                    from .paper_portfolio import save_decision_context
                    save_decision_context(trade_id, decision_context)
                    risk_pct_actual = (action_signal['risk'] / equity * 100) if equity > 0 else 0.0
                    exposure_pct_actual = (action_signal['notional'] / equity * 100) if equity > 0 else 0.0
                    send(f"🧪 NOVA OPERAÇÃO PAPER #{trade_id} — {action_signal['side']} xHYPE\nEstratégia: {action_signal['kind']}\nPreço: ${action_signal['entry']:.8f}\nQuantidade: {action_signal['quantity']:.8f} xHYPE\nValor: US${action_signal['notional']:.2f} ({exposure_pct_actual:.2f}% do patrimônio; teto {settings.max_allocation_pct:.0%})\nStop: ${action_signal['stop']:.8f}\nAlvo: ${action_signal['target']:.8f}\nRisco estimado: US${action_signal['risk']:.2f} ({risk_pct_actual:.2f}% do patrimônio; limite-base {settings.risk_pct:.1%})\nR:R: {action_signal['rr']:.2f}:1\n\n{rationale_text}\nSomente simulação; nenhuma ordem real enviada.")
    pf = record_equity_snapshot(price)
    try:
        record_context(hype_context, xhype_price=price)
    except Exception:
        logging.exception('Falha ao gravar histórico analítico HYPE Spot/xHYPE.')
    latest_snapshot = {'price': price, 'balance': wallet_balance, 'equity': pf['equity'],
                       'trend': _trend(candles), 'signal': action_signal,
                       'action_signal': action_signal, 'diagnostics': diagnostics,
                       'hyperliquid': hype_context, 'hype_buy_filter': hype_buy_filter,
                       'portfolio': pf, 'buy_score': buy_score, 'sell_score': sell_score, 'score_parts': score_parts,
                       'risk_factor': risk_factor, 'risk_message': risk_message,
                       'data_warnings': x_quality.get('warnings', []) + (hype_context.get('data_warnings') or [])}
    send_hourly_report_if_due()
    send_daily_report_if_due()
    logging.info('Ciclo paper spot concluído: patrimônio US$%.2f.', pf['equity'])

def main():
    if settings.mode != 'paper': raise SystemExit('Projeto exclusivamente paper: MODE deve permanecer paper.')
    if not settings.birdeye_api_key: raise SystemExit('Configure BIRDEYE_API_KEY antes de iniciar.')
    if not settings.xhype_mint or not settings.wallet_address: raise SystemExit('Configure XHYPE_MINT e WALLET_ADDRESS.')
    send('🟢 DomBot iniciado em MODO PAPER — operações simuladas exclusivamente em xHYPE. HYPE Spot/USDC é somente referência. Nenhuma transação real será enviada.')
    next_cycle = time.monotonic()
    while True:
        now = time.monotonic()
        if now >= next_cycle:
            try: cycle()
            except Exception as exc:
                logging.exception('Falha no ciclo paper.')
                try: send(f'⚠️ Ciclo interrompido; nenhuma nova posição aberta. Erro: {type(exc).__name__}')
                except Exception: logging.exception('Falha ao notificar erro.')
            next_cycle = time.monotonic() + settings.poll_minutes * 60
        try:
            send_hourly_report_if_due()
            send_daily_report_if_due()
        except Exception: logging.exception('Falha ao enviar relatório periódico.')
        time.sleep(30)

if __name__ == '__main__': main()
