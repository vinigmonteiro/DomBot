import logging, time
from datetime import datetime
from statistics import mean
from zoneinfo import ZoneInfo
from .config import settings
from .market import get_candles, get_wallet_token_balance
from .strategy import evaluate
from .storage import (has_signal, open_positions, add_signal, close_position,
    get_daily_report, daily_report_already_sent, mark_daily_report_sent,
    get_trade_counts, hourly_report_already_sent, mark_hourly_report_sent)
from .telegram import send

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
        f"Posições abertas: {len(positions)}/{settings.max_positions}",
    ]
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
    send(f"📊 RELATÓRIO DIÁRIO — {now.strftime('%d/%m/%Y')}\nDomBot | xHYPE | Simulação\n\nOperações encerradas: {total}\nPositivas: {wins} | Negativas: {losses}\nTaxa de acerto: {win_rate:.1f}%\nResultado realizado: {_pnl_label(pnl)}\nPosições abertas: {stats['open_positions']}\n\nLimite de entradas: 5/dia e 25/semana.\nSomente simulação; nenhuma transação real enviada.")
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
    latest_snapshot = {'price': price, 'balance': balance, 'equity': equity, 'trend': _trend(candles), 'signal': signal, 'diagnostics': diagnostics}
    send_hourly_report_if_due()
    send_daily_report_if_due()
    logging.info('Ciclo xHYPE concluído.')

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
            send_hourly_report_if_due()
            send_daily_report_if_due()
        except Exception: logging.exception('Falha ao enviar relatório periódico.')
        time.sleep(30)

if __name__ == '__main__': main()
