import logging, time, requests
from datetime import datetime
from statistics import mean
from zoneinfo import ZoneInfo
from .config import settings
from .market import get_candles, get_wallet_token_balance, get_hype_candles
from .strategy import evaluate
from .storage import (has_signal, open_positions, add_signal, close_position,
    get_daily_report, daily_report_already_sent, mark_daily_report_sent,
    get_trade_counts, hourly_report_already_sent, mark_hourly_report_sent)
from .telegram import send
from .analytics_history import record_context, get_context_summary

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
SAO_PAULO = ZoneInfo("America/Sao_Paulo")
latest_snapshot = None

def _xhype_positions():
    return [p for p in open_positions() if p['symbol'] == 'xHYPE']

def _pnl_label(value):
    return f"+US${value:.2f}" if value > 0 else (f"-US${abs(value):.2f}" if value < 0 else "US$0.00")

def manage_paper_positions(market_data):
    candles = market_data.get('xHYPE')
    if not candles or len(candles) < 2: return
    last = candles[-2]
    for pos in _xhype_positions():
        exit_price = pos['stop'] if last['low'] <= pos['stop'] else (pos['target'] if last['high'] >= pos['target'] else None)
        if exit_price is not None:
            pnl = (exit_price - pos['entry']) * pos['quantity']
            close_position(pos['id'], exit_price, pnl)
            send(f"📕 PAPER TRADE ENCERRADO #{pos['id']} — xHYPE\nSaída: ${exit_price:.8f}\nResultado simulado: {_pnl_label(pnl)}")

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


def _hyperliquid_context(xhype_candles, hype_candles):
    """Analisa correlação, sensibilidade e defasagem em candles fechados."""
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
    closes = [c["close"] for c in hdata]
    if len(closes) < 50:
        return {"available": False, "reason": "Histórico HYPE insuficiente."}
    sma20, sma50 = mean(closes[-20:]), mean(closes[-50:])
    last = hdata[-1]
    if last["close"] > sma20 > sma50:
        bias = "ALTA"
    elif last["close"] < sma20 < sma50:
        bias = "BAIXA"
    else:
        bias = "LATERAL / MISTA"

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
        "available": True, "price": last["close"], "trend": bias,
        "sma20": sma20, "sma50": sma50, "change_1h_pct": change_1h,
        # Compatibilidade com campos do relatório anterior.
        "correlation": primary["correlation"],
        "correlation_samples": primary["samples"],
        "correlations": metrics, "lag": lag,
        "xhype_trend": xbias, "agreement": agreement,
    }


def send_hourly_report_if_due():
    global latest_snapshot
    now = datetime.now(SAO_PAULO)
    if now.minute < 0: return
    report_hour = now.strftime('%Y-%m-%d %H')
    if hourly_report_already_sent(report_hour) or not latest_snapshot: return
    snap = latest_snapshot
    positions = _xhype_positions()
    price = snap['price']
    floating = sum((price - float(p['entry'])) * float(p['quantity']) for p in positions)
    counts = get_trade_counts(now)
    today_closed = get_daily_report(now.date().isoformat())
    signal = snap['signal']
    diag = snap['diagnostics']
    signal_text = f"{signal['kind']} detectado; entrada teórica ${signal['entry']:.8f}, stop ${signal['stop']:.8f}, alvo ${signal['target']:.8f}." if signal else 'Nenhum novo sinal confirmado no último ciclo.'
    lines = [
        f"🕐 ACOMPANHAMENTO HORÁRIO — {now.strftime('%d/%m/%Y %H:%M')} (Brasília)",
        'DomBot | xHYPE | Modo paper', '',
        f"Preço de referência: ${price:.8f}",
        f"Patrimônio-base xHYPE: ${snap['equity']:.2f} ({snap['balance']:.8f} xHYPE)",
        f"Tendência técnica: {snap['trend']}",
        f"Estudo do sinal: {signal_text}",
        f"RSI(14): {diag.get('rsi'):.1f}" if diag.get('rsi') is not None else 'RSI(14): indisponível',
        f"ATR: ${diag.get('atr', 0):.8f} ({diag.get('atr_pct', 0):.2f}% do preço) | SMA20/SMA50: {diag.get('sma_gap_pct', 0):.3f}%",
        f"Volume atual/média: {diag.get('volume_ratio'):.2f}x" if diag.get('volume_ratio') is not None else 'Volume atual/média: indisponível',
        'Condições dos gatilhos:',
        *[f"• {'OK' if ok else 'PENDENTE'} — {name}" for name, ok in diag.get('checks', {}).items()],
        *([f"⚠️ {w}" for w in diag.get('warnings', [])]),
        *([f"Motivo sem entrada: {r}" for r in diag.get('reasons', [])[:3]] if not signal else []),
        '',
        f"Posições abertas xHYPE: {len(positions)}/{settings.max_positions}",
    ]
    hctx = snap.get('hyperliquid', {"available": False, "reason": "Sem dados HYPE."})
    if hctx.get("available"):
        corr_text = f"{hctx['correlation']:.3f}" if hctx.get("correlation") is not None else "indisponível"
        corr_metrics = hctx.get("correlations", {})
        def _metric_line(label):
            item = corr_metrics.get(label, {})
            corr_value = item.get("correlation")
            beta_value = item.get("beta")
            corr_label = f"{corr_value:+.3f}" if corr_value is not None else "n/d"
            beta_label = f"{beta_value:+.2f}x" if beta_value is not None else "n/d"
            return f"{label}: corr. {corr_label} | sensibilidade {beta_label} | {item.get('samples', 0)} pares"
        lag = hctx.get("lag", {})
        lag_value = lag.get("lag_candles")
        if lag_value is None:
            lag_text = "defasagem não estimada"
        elif lag_value > 0:
            lag_text = f"HYPE pode anteceder xHYPE em {lag_value * 15} min"
        elif lag_value < 0:
            lag_text = f"xHYPE pode anteceder HYPE em {abs(lag_value) * 15} min"
        else:
            lag_text = "sem defasagem (mesmo candle)"
        lag_corr = lag.get("correlation")
        lag_corr_text = f"{lag_corr:+.3f}" if lag_corr is not None else "n/d"
        lines[6:6] = [
            f"HYPE Hyperliquid: ${hctx['price']:.6f} | tendência {hctx['trend']}",
            f"Variação HYPE (1h): {hctx['change_1h_pct']:+.2f}%",
            _metric_line("15m"), _metric_line("1h"), _metric_line("4h"),
            f"Melhor defasagem observada: {lag_text} | corr. {lag_corr_text} ({lag.get('samples', 0)} pares)",
            f"Confirmação de tendência: {hctx['agreement']} (xHYPE: {hctx['xhype_trend']})",
        ]
    else:
        lines[6:6] = [f"HYPE Hyperliquid: indisponível — {hctx.get('reason', 'falha na consulta')}"]

    # Histórico persistente das métricas, sem interferir nos gatilhos da estratégia.
    history = get_context_summary(24)
    readings = int(history.get('readings') or 0)
    if readings:
        def _avg_label(key, suffix=''):
            value = history.get(key)
            return f"{value:+.3f}{suffix}" if value is not None else 'n/d'
        lines += [
            '', f"📚 Histórico HYPE/xHYPE (últimas 24h): {readings} leituras",
            f"Médias históricas — corr. 15m {_avg_label('avg_corr_15m')} | 1h {_avg_label('avg_corr_1h')} | 4h {_avg_label('avg_corr_4h')}",
            f"Beta médio — 1h {_avg_label('avg_beta_1h', 'x')} | 4h {_avg_label('avg_beta_4h', 'x')} (referência teórica: 3,00x)",
            f"Contexto nas leituras: {int(history.get('aligned') or 0)} alinhadas | {int(history.get('divergences') or 0)} divergências | {int(history.get('unconfirmed') or 0)} sem confirmação",
        ]
    else:
        lines += ['', '📚 Histórico HYPE/xHYPE: coletando leituras; resumo de 24h ainda indisponível.']

    if positions:
        for p in positions:
            upnl = (price - float(p['entry'])) * float(p['quantity'])
            lines.append(f"• #{p['id']} entrada ${p['entry']:.8f} | agora ${price:.8f} | stop ${p['stop']:.8f} | alvo ${p['target']:.8f} | P&L aberto {_pnl_label(upnl)}")
    else: lines.append('Nenhuma posição aberta no momento.')
    lines += ['', f"P&L não realizado total: {_pnl_label(floating)}",
        f"Operações iniciadas hoje: {counts['daily']}/{settings.daily_trade_limit}",
        f"Operações iniciadas nesta semana: {counts['weekly']}/{settings.weekly_trade_limit}",
        f"Operações encerradas hoje: {today_closed['total_closed']} | resultado realizado: {_pnl_label(today_closed['realized_pnl'])}",
        '', 'Análise informativa da simulação. Nenhuma transação real foi enviada.']
    send('\n'.join(lines))
    mark_hourly_report_sent(report_hour)
    logging.info('Relatório horário %s enviado ao Telegram.', report_hour)

def send_daily_report_if_due():
    now = datetime.now(SAO_PAULO)
    if now.hour < 21: return
    date = now.date().isoformat()
    if daily_report_already_sent(date): return
    stats = get_daily_report(date)
    total, wins, losses, pnl = stats['total_closed'], stats['wins'], stats['losses'], stats['realized_pnl']
    win_rate = wins / total * 100 if total else 0.0
    open_xhype = len(_xhype_positions())
    send(f"📊 RELATÓRIO DIÁRIO — {now.strftime('%d/%m/%Y')}\nDomBot | xHYPE | Simulação\n\nOperações encerradas: {total}\nPositivas: {wins} | Negativas: {losses}\nTaxa de acerto: {win_rate:.1f}%\nResultado realizado: {_pnl_label(pnl)}\nPosições abertas xHYPE: {open_xhype}/{settings.max_positions}\n\nLimite de entradas: {settings.daily_trade_limit}/dia e {settings.weekly_trade_limit}/semana.\nLimite de posições simultâneas: {settings.max_positions} xHYPE.\nSomente simulação; nenhuma transação real enviada.")
    mark_daily_report_sent(date)

def cycle():
    global latest_snapshot
    logging.info('Iniciando ciclo paper exclusivo de xHYPE.')
    candles = get_candles('xHYPE', settings.xhype_mint)
    logging.info('xHYPE: %s candles recebidos.', len(candles))
    balance = get_wallet_token_balance()
    price = candles[-2]['close']
    equity = balance * price
    logging.info('Saldo xHYPE: %.8f | preço ref.: $%.8f | patrimônio-base: $%.2f', balance, price, equity)
    market_data = {'xHYPE': candles}
    hype_context = {"available": False, "reason": "Consulta ainda não realizada."}
    try:
        hype_candles = get_hype_candles()
        logging.info("HYPE Hyperliquid: %s candles recebidos.", len(hype_candles))
        hype_context = _hyperliquid_context(candles, hype_candles)
    except Exception as exc:
        logging.warning("Não foi possível obter contexto HYPE: %s", type(exc).__name__)
        hype_context = {"available": False, "reason": f"consulta falhou ({type(exc).__name__})"}
    try:
        if record_context(hype_context, xhype_price=price):
            logging.info("Histórico HYPE/xHYPE atualizado no SQLite.")
    except Exception:
        # A gravação analítica nunca deve interromper o ciclo paper principal.
        logging.exception("Falha ao gravar histórico analítico HYPE/xHYPE.")
    manage_paper_positions(market_data)
    positions = _xhype_positions()
    committed = sum(float(p['entry']) * float(p['quantity']) for p in positions)
    available = max(0.0, equity - committed)
    signal, diagnostics = evaluate('xHYPE', candles, equity, available)
    counts = get_trade_counts()
    if signal and not has_signal('xHYPE', signal['candle_time']):
        if counts['daily'] >= settings.daily_trade_limit or counts['weekly'] >= settings.weekly_trade_limit:
            send(f"⛔ Nova entrada bloqueada pelo limite de operações: hoje {counts['daily']}/{settings.daily_trade_limit}; semana {counts['weekly']}/{settings.weekly_trade_limit}.")
        elif len(positions) >= settings.max_positions:
            send('ℹ️ Sinal ignorado: limite de posições simultâneas atingido.')
        elif available <= 0:
            send('ℹ️ Sinal ignorado: patrimônio xHYPE já comprometido nas posições paper.')
        else:
            row_id = add_signal(signal)
            send(f"🧪 NOVO SINAL PAPER #{row_id} — xHYPE\nEstratégia: {signal['kind']}\nPatrimônio-base: ${equity:.2f}\nEntrada: ${signal['entry']:.8f}\nStop: ${signal['stop']:.8f}\nAlvo: ${signal['target']:.8f}\nPosição: ${signal['notional']:.2f}\nRisco: ${signal['risk']:.2f} ({settings.risk_pct:.1%})\nR:R: {signal['rr']:.2f}:1\nNenhuma ordem real enviada.")
    latest_snapshot = {'price': price, 'balance': balance, 'equity': equity, 'trend': _trend(candles), 'signal': signal, 'diagnostics': diagnostics, 'hyperliquid': hype_context}
    send_hourly_report_if_due()
    send_daily_report_if_due()
    logging.info('Ciclo xHYPE concluído.')

# --- Atendimento informativo pelo Telegram (somente chat autorizado) ---
_telegram_update_offset = 0
_telegram_last_poll = 0.0


def _telegram_answer(text):
    """Responde perguntas informativas; nunca cria/fecha posições."""
    q = (text or '').strip().lower()
    snap = latest_snapshot or {}
    positions = _xhype_positions()

    if not q or q in ('/start', '/ajuda', '/help', 'ajuda', 'menu', '/menu') or 'o que voce pode' in q or 'o que você pode' in q:
        return (
            '🤖 *DomBot — consultas disponíveis*\n\n'
            'Você pode perguntar em linguagem natural ou usar:\n'
            '• /status — resumo do bot e mercado\n'
            '• /preco — preço e patrimônio xHYPE\n'
            '• /saldo — saldo xHYPE da carteira (somente leitura)\n'
            '• /posicoes — posições paper abertas\n'
            '• /analise — indicadores e condições dos gatilhos\n'
            '• /hype — contexto do HYPE na Hyperliquid\n'
            '• /correlacao — correlação e sensibilidade 15m/1h/4h\n'
            '• /historico — resumo das métricas nas últimas 24h\n'
            '• /ajuda — esta mensagem\n\n'
            'Exemplos: “qual o preço do xHYPE?”, “como está o RSI?”, “tem posição aberta?”\n'
            'Somente informações. O bot não executa ordens reais.'
        )

    wants_positions = any(k in q for k in ('/posicoes', '/posições', 'posicao', 'posição', 'posicoes', 'posições', 'ordens abertas'))
    wants_balance = any(k in q for k in ('/saldo', 'saldo', 'quantos xhype', 'quantidade de xhype'))
    wants_corr = any(k in q for k in ('/correlacao', '/correlação', 'correlacao', 'correlação', 'beta', 'sensibilidade', 'defasagem'))
    wants_history = any(k in q for k in ('/historico', '/histórico', 'historico', 'histórico', 'ultimas 24', 'últimas 24'))
    wants_hype = any(k in q for k in ('/hype', 'hyperliquid', 'preço do hype', 'preco do hype', 'hype agora'))
    wants_analysis = any(k in q for k in ('/analise', '/análise', 'analise', 'análise', 'rsi', 'atr', 'gatilho', 'gatilhos', 'tendencia', 'tendência', 'sinal'))
    wants_price = any(k in q for k in ('/preco', '/preço', 'preco', 'preço', 'cotacao', 'cotação', 'patrimonio', 'patrimônio', 'equity'))
    wants_status = any(k in q for k in ('/status', 'status', 'como está', 'como esta', 'resumo'))

    if not snap:
        return 'Ainda não tenho uma leitura de mercado nesta execução. Aguarde o próximo ciclo de 15 minutos e pergunte novamente. Use /ajuda para ver as consultas.'

    if wants_positions:
        if not positions:
            return f'📂 *Posições paper xHYPE*\nNenhuma posição aberta.\nLimite simultâneo: {settings.max_positions}.\nNenhuma ordem real foi enviada.'
        lines = [f'📂 *Posições paper xHYPE: {len(positions)}/{settings.max_positions}*']
        for p in positions:
            lines.append(f"#{p['id']} | {p['kind']} | entrada ${float(p['entry']):.8f} | stop ${float(p['stop']):.8f} | alvo ${float(p['target']):.8f} | quantidade {float(p['quantity']):.6f}")
        return '\n'.join(lines) + '\n\nSomente simulação.'

    if wants_history:
        h = get_context_summary(24)
        if not int(h.get('readings') or 0):
            return '📚 Ainda não há leituras suficientes no histórico das últimas 24h.'
        def fmt(k, suffix=''):
            v=h.get(k); return f'{v:+.3f}{suffix}' if v is not None else 'n/d'
        return (f"📚 *Histórico HYPE/xHYPE — 24h*\nLeituras: {h['readings']}\n"
                f"Correlação média: 15m {fmt('avg_corr_15m')} | 1h {fmt('avg_corr_1h')} | 4h {fmt('avg_corr_4h')}\n"
                f"Beta médio: 1h {fmt('avg_beta_1h','x')} | 4h {fmt('avg_beta_4h','x')}\n"
                f"Contexto: {int(h.get('aligned') or 0)} alinhadas | {int(h.get('divergences') or 0)} divergências | {int(h.get('unconfirmed') or 0)} sem confirmação.")

    if wants_corr:
        hctx=snap.get('hyperliquid') or {}
        if not hctx.get('available'):
            return 'Correlação indisponível no momento: ' + str(hctx.get('reason','sem dados HYPE'))
        ms=hctx.get('correlations') or {}
        out=['📈 *Correlação xHYPE × HYPE*']
        for label in ('15m','1h','4h'):
            m=ms.get(label) or {}
            c=m.get('correlation'); b=m.get('beta')
            out.append(f"{label}: corr. {c:+.3f}" if c is not None else f'{label}: corr. n/d')
            out[-1] += f" | beta {b:+.2f}x" if b is not None else ' | beta n/d'
            out[-1] += f" | {m.get('samples',0)} pares"
        lag=hctx.get('lag') or {}
        out.append(f"Defasagem: {lag.get('lag_candles')} candles | corr. {lag.get('correlation')}")
        out.append('Beta é sensibilidade histórica, não alavancagem fixa. Métrica apenas informativa.')
        return '\n'.join(out)

    if wants_hype:
        h=snap.get('hyperliquid') or {}
        if not h.get('available'): return 'HYPE/Hyperliquid indisponível: '+str(h.get('reason','sem dados'))
        return (f"🟣 *HYPE — Hyperliquid*\nPreço: ${h.get('price',0):.6f}\nTendência: {h.get('trend','n/d')}\n"
                f"Variação 1h: {h.get('change_1h_pct',0):+.2f}%\nContexto conjunto: {h.get('agreement','n/d')}.")

    if wants_analysis:
        d=snap.get('diagnostics') or {}
        lines=['🔎 *Análise técnica xHYPE*',f"Tendência: {snap.get('trend','n/d')}",
               f"RSI(14): {d.get('rsi'):.1f}" if d.get('rsi') is not None else 'RSI: n/d',
               f"ATR: ${d.get('atr',0):.8f} ({d.get('atr_pct',0):.2f}%)",
               f"Volume atual/média: {d.get('volume_ratio'):.2f}x" if d.get('volume_ratio') is not None else 'Volume: n/d']
        lines += [f"{'OK' if ok else 'PENDENTE'} — {name}" for name,ok in (d.get('checks') or {}).items()]
        lines += ['Motivos: '+r for r in (d.get('reasons') or [])]
        return '\n'.join(lines)

    if wants_balance or wants_price or wants_status:
        bal=float(snap.get('balance',0)); price=float(snap.get('price',0)); equity=float(snap.get('equity',bal*price))
        if wants_balance and not (wants_price or wants_status):
            return f'💰 *Saldo xHYPE (somente leitura)*\n{bal:.8f} xHYPE\nPreço de referência: ${price:.8f}\nPatrimônio-base: ${equity:.2f}'
        return (f"📊 *DomBot — status xHYPE*\nModo: PAPER\nPreço: ${price:.8f}\nSaldo: {bal:.8f} xHYPE\n"
                f"Patrimônio-base: ${equity:.2f}\nTendência: {snap.get('trend','n/d')}\n"
                f"Posições abertas: {len(positions)}/{settings.max_positions}\n"
                f"Sinal atual: {'sim' if snap.get('signal') else 'nenhum confirmado'}\nNenhuma transação real enviada.")

    return 'Não entendi exatamente o que você quer consultar. Tente /ajuda ou pergunte sobre preço, saldo, posições, análise, HYPE, correlação ou histórico.'


def poll_telegram_questions():
    """Consulta mensagens novas do chat autorizado, sem interferir no ciclo paper."""
    global _telegram_update_offset, _telegram_last_poll
    if not settings.telegram_bot_token or not settings.telegram_chat_id:
        return
    now=time.monotonic()
    if now-_telegram_last_poll < 4:
        return
    _telegram_last_poll=now
    url=f'https://api.telegram.org/bot{settings.telegram_bot_token}/getUpdates'
    try:
        response=requests.get(url, params={'offset':_telegram_update_offset,'timeout':0,'allowed_updates':'["message"]'}, timeout=8)
        response.raise_for_status()
        payload=response.json()
        if not payload.get('ok'):
            logging.warning('Telegram getUpdates retornou resposta não OK.')
            return
        for update in payload.get('result',[]):
            _telegram_update_offset=max(_telegram_update_offset,int(update.get('update_id',0))+1)
            msg=update.get('message') or {}
            chat=msg.get('chat') or {}
            text_in=msg.get('text') or ''
            # Restringe respostas ao chat_id configurado no Render.
            if str(chat.get('id','')) != str(settings.telegram_chat_id) or not text_in:
                continue
            try:
                send(_telegram_answer(text_in))
            except Exception:
                logging.exception('Falha ao responder pergunta no Telegram.')
    except Exception as exc:
        logging.warning('Consulta de mensagens Telegram falhou: %s', type(exc).__name__)


def main():
    if settings.mode != 'paper': raise SystemExit('Projeto exclusivamente paper: MODE deve permanecer paper.')
    if not settings.birdeye_api_key: raise SystemExit('Configure BIRDEYE_API_KEY antes de iniciar.')
    if not settings.xhype_mint or not settings.wallet_address: raise SystemExit('Configure XHYPE_MINT e WALLET_ADDRESS.')
    send('🟢 DomBot iniciado em MODO PAPER — somente xHYPE.\nSaldo xHYPE consultado apenas para leitura. Nenhuma transação real será enviada.')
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
            poll_telegram_questions()
            send_hourly_report_if_due()
            send_daily_report_if_due()
        except Exception: logging.exception('Falha ao enviar relatório periódico.')
        time.sleep(5)

if __name__ == '__main__': main()
