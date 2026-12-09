import logging
import time
from datetime import datetime
from zoneinfo import ZoneInfo

from .config import settings
from .market import get_candles
from .strategy import analyze
from .storage import (
    has_signal,
    open_positions,
    add_signal,
    close_position,
    realized_loss_since,
    get_daily_report,
    daily_report_already_sent,
    mark_daily_report_sent,
)
from .telegram import send


logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
)

SAO_PAULO = ZoneInfo("America/Sao_Paulo")


def manage_paper_positions(market_data):
    """Gerencia posições simuladas; nenhuma ordem real é enviada."""
    for pos in open_positions():
        candles = market_data.get(pos["symbol"])
        if not candles:
            continue

        # Usa a última candle disponível. Se stop e alvo forem tocados
        # na mesma candle, considera o stop primeiro (premissa conservadora).
        last = candles[-1]
        exit_price = None

        if last["low"] <= pos["stop"]:
            exit_price = pos["stop"]
        elif last["high"] >= pos["target"]:
            exit_price = pos["target"]

        if exit_price is not None:
            pnl = (exit_price - pos["entry"]) * pos["quantity"]
            close_position(pos["id"], exit_price, pnl)

            send(
                f"📕 PAPER TRADE ENCERRADO #{pos['id']} — {pos['symbol']}\n"
                f"Saída: ${exit_price:.6f}\n"
                f"Resultado simulado: ${pnl:.2f}"
            )


def send_daily_report_if_due():
    """
    Envia um resumo do dia às 21h de Brasília.
    Como o ciclo de mercado ocorre a cada 15 minutos, a entrega pode
    acontecer alguns minutos depois das 21h.
    """
    now = datetime.now(SAO_PAULO)

    if now.hour < 21:
        return

    report_date = now.date().isoformat()

    if daily_report_already_sent(report_date):
        return

    stats = get_daily_report(report_date)

    total = stats["total_closed"]
    wins = stats["wins"]
    losses = stats["losses"]
    win_rate = (wins / total * 100) if total else 0.0
    pnl = stats["realized_pnl"]

    if pnl > 0:
        pnl_label = f"+US${pnl:.2f}"
    else:
        pnl_label = f"-US${abs(pnl):.2f}" if pnl < 0 else "US$0.00"

    message = (
        f"📊 RELATÓRIO DIÁRIO — {now.strftime('%d/%m/%Y')}\n"
        f"Solana Trading Agent | Simulação\n\n"
        f"Operações encerradas: {total}\n"
        f"Operações positivas: {wins}\n"
        f"Operações negativas: {losses}\n"
        f"Taxa de acerto: {win_rate:.1f}%\n"
        f"Resultado realizado: {pnl_label}\n"
        f"Posições ainda abertas: {stats['open_positions']}\n\n"
        "Resultado exclusivamente simulado. "
        "Não foram enviadas transações reais."
    )

    # Só marca como enviado depois de o Telegram confirmar o envio.
    send(message)
    mark_daily_report_sent(report_date)
    logging.info("Relatório diário de %s enviado ao Telegram.", report_date)


def cycle():
    """Executa um ciclo completo de monitoramento."""
    logging.info("Iniciando ciclo em modo %s", settings.mode)

    market_data = {}

    for symbol, mint in settings.watchlist.items():
        try:
            candles = get_candles(symbol, mint)
            market_data[symbol] = candles
            logging.info("%s: %s candles recebidos.", symbol, len(candles))

        except Exception as exc:
            logging.exception("Falha ao consultar %s: %s", symbol, exc)
            send(f"⚠️ Falha de dados para {symbol}: {exc}")

        # Intervalo entre consultas à Birdeye.
        time.sleep(3)

    manage_paper_positions(market_data)

    for symbol, candles in market_data.items():
        try:
            signal = analyze(symbol, candles)

            if not signal:
                continue

            if has_signal(symbol, signal["candle_time"]):
                continue

            daily_loss = realized_loss_since("day")
            weekly_loss = realized_loss_since("week")

            if (
                daily_loss >= settings.daily_loss_limit_usd
                or weekly_loss >= settings.weekly_loss_limit_usd
            ):
                send(
                    f"⛔ Sinal {symbol} bloqueado: "
                    "limite de perda diária/semanal atingido."
                )
                continue

            if len(open_positions()) >= settings.max_positions:
                send(
                    f"ℹ️ Sinal {symbol} ignorado: "
                    "limite de posições simultâneas atingido."
                )
                continue

            row_id = add_signal(signal)

            send(
                f"🧪 NOVO SINAL SIMULADO #{row_id} — {symbol}\n"
                f"Estratégia: {signal['kind']}\n"
                f"Entrada: ${signal['entry']:.6f}\n"
                f"Stop: ${signal['stop']:.6f}\n"
                f"Alvo: ${signal['target']:.6f}\n"
                f"Valor simulado: ${signal['notional']:.2f}\n"
                f"Risco estimado: ${signal['risk']:.2f}\n"
                f"R:R: {signal['rr']:.1f}:1\n"
                f"Motivo: {signal['reason']}\n"
                "Nenhuma ordem real foi enviada."
            )

        except Exception as exc:
            logging.exception("Erro analisando %s: %s", symbol, exc)

    # Também verifica o relatório no fim do ciclo.
    send_daily_report_if_due()
    logging.info("Ciclo concluído.")


def main():
    """Inicializa o monitoramento contínuo."""
    if settings.mode != "paper":
        raise SystemExit(
            "Este projeto é exclusivamente de simulação. "
            "MODE deve permanecer paper."
        )

    if not settings.birdeye_api_key:
        raise SystemExit("Configure BIRDEYE_API_KEY antes de iniciar.")

    if not settings.xhype_mint:
        logging.warning(
            "XHYPE_MINT não configurado. Somente SOL será monitorado."
        )

    send(
        "🟢 Solana Trading Agent iniciado em MODO SIMULAÇÃO.\n"
        "Nenhuma transação real será enviada."
    )

    # Verifica o horário do relatório periodicamente, sem aumentar
    # a frequência das consultas à Birdeye.
    next_cycle_at = time.monotonic()

    while True:
        try:
            send_daily_report_if_due()
        except Exception:
            logging.exception("Falha ao enviar/verificar relatório diário.")

        now_mono = time.monotonic()

        if now_mono >= next_cycle_at:
            try:
                cycle()
            except Exception:
                logging.exception("Falha geral durante o ciclo.")

            next_cycle_at = time.monotonic() + settings.poll_minutes * 60

        time.sleep(30)


if __name__ == "__main__":
    main()
