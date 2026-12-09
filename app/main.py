import logging
import time
from datetime import datetime, timezone
from .config import settings
from .market import get_candles
from .strategy import analyze
from .storage import (has_signal, open_positions, add_signal, close_position,
                      realized_loss_since)
from .telegram import send

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

def manage_paper_positions(market_data):
    for pos in open_positions():
        candles = market_data.get(pos["symbol"])
        if not candles:
            continue
        last = candles[-1]
        # Conservative assumption: if stop and target are both crossed in the same candle, count stop first.
        exit_price = None
        if last["low"] <= pos["stop"]:
            exit_price = pos["stop"]
        elif last["high"] >= pos["target"]:
            exit_price = pos["target"]
        if exit_price is not None:
            pnl = (exit_price - pos["entry"]) * pos["quantity"]
            close_position(pos["id"], exit_price, pnl)
            send(
                f"📕 PAPER TRADE ENCERRADO #{pos['id']} — {pos['symbol']}\\n"
                f"Saída: ${exit_price:.6f}\\nResultado simulado: ${pnl:.2f}"
            )

def cycle():
    logging.info("Iniciando ciclo em modo %s", settings.mode)
    market_data = {}
    for symbol, mint in settings.watchlist.items():
        try:
            market_data[symbol] = get_candles(symbol, mint)
        except Exception as exc:
            logging.exception("Falha ao consultar %s: %s", symbol, exc)
            send(f"⚠️ Solana Trading Agent: falha de dados para {symbol}: {exc}")
    manage_paper_positions(market_data)

    for symbol, candles in market_data.items():
        try:
            signal = analyze(symbol, candles)
            if not signal or has_signal(symbol, signal["candle_time"]):
                continue
            daily_loss = realized_loss_since("day")
            weekly_loss = realized_loss_since("week")
            if daily_loss >= settings.daily_loss_limit_usd or weekly_loss >= settings.weekly_loss_limit_usd:
                send(f"⛔ Sinal {symbol} bloqueado: limite de perda diária/semanal atingido.")
                continue
            if len(open_positions()) >= settings.max_positions:
                send(f"ℹ️ Sinal {symbol} ignorado: limite de posições simultâneas atingido.")
                continue
            row_id = add_signal(signal)
            send(
                f"🧪 NOVO SINAL SIMULADO #{row_id} — {symbol}\\n"
                f"Estratégia: {signal['kind']}\\n"
                f"Entrada de referência: ${signal['entry']:.6f}\\n"
                f"Stop: ${signal['stop']:.6f}\\nAlvo: ${signal['target']:.6f}\\n"
                f"Valor simulado: ${signal['notional']:.2f}\\n"
                f"Risco estimado: ${signal['risk']:.2f} | R:R {signal['rr']:.1f}:1\\n"
                f"Motivo: {signal['reason']}\\n"
                "Nenhuma ordem real foi enviada."
            )
        except Exception as exc:
            logging.exception("Erro analisando %s: %s", symbol, exc)
    logging.info("Ciclo concluído.")

def main():
    if settings.mode != "paper":
        raise SystemExit("Este pacote é somente simulação. MODE deve permanecer paper.")
    if not settings.birdeye_api_key:
        raise SystemExit("Configure BIRDEYE_API_KEY antes de iniciar.")
    if not settings.xhype_mint:
        logging.warning("XHYPE_MINT não configurado: somente SOL será monitorado.")
    send("🟢 Solana Trading Agent iniciado em MODO SIMULAÇÃO. Nenhuma transação real será enviada.")
    while True:
        start = time.time()
        try:
            cycle()
        except Exception:
            logging.exception("Falha geral no ciclo.")
        elapsed = time.time() - start
        time.sleep(max(10, settings.poll_minutes * 60 - elapsed))

if __name__ == "__main__":
    main()
