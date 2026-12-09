
import logging
import time

from .config import settings
from .market import get_candles
from .strategy import analyze
from .storage import (
    has_signal,
    open_positions,
    add_signal,
    close_position,
    realized_loss_since,
)
from .telegram import send


logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
)


def manage_paper_positions(market_data):
    """
    Gerencia posições simuladas.
    Não envia ordens reais.
    """

    for pos in open_positions():
        candles = market_data.get(pos["symbol"])

        if not candles:
            continue

        last = candles[-1]
        exit_price = None

        # Se stop e alvo forem atingidos na mesma candle,
        # considera o stop primeiro, de forma conservadora.
        if last["low"] <= pos["stop"]:
            exit_price = pos["stop"]

        elif last["high"] >= pos["target"]:
            exit_price = pos["target"]

        if exit_price is not None:
            pnl = (exit_price - pos["entry"]) * pos["quantity"]

            close_position(
                pos["id"],
                exit_price,
                pnl
            )

            send(
                f"📕 PAPER TRADE ENCERRADO #{pos['id']} — {pos['symbol']}\n"
                f"Saída: ${exit_price:.6f}\n"
                f"Resultado simulado: ${pnl:.2f}"
            )


def cycle():
    """
    Executa um ciclo completo de monitoramento.
    """

    logging.info(
        "Iniciando ciclo em modo %s",
        settings.mode
    )

    # Inicializa o dicionário antes de qualquer consulta.
    market_data = {}

    # Consulta os ativos individualmente.
    for symbol, mint in settings.watchlist.items():

        try:
            candles = get_candles(symbol, mint)

            market_data[symbol] = candles

            logging.info(
                "%s: %s candles recebidos.",
                symbol,
                len(candles)
            )

        except Exception as exc:

            logging.exception(
                "Falha ao consultar %s: %s",
                symbol,
                exc
            )

            send(
                f"⚠️ Falha de dados para {symbol}: {exc}"
            )

        # Intervalo entre consultas à Birdeye.
        time.sleep(3)

    # Gerencia posições simuladas.
    manage_paper_positions(market_data)

    # Analisa oportunidades de entrada.
    for symbol, candles in market_data.items():

        try:
            signal = analyze(symbol, candles)

            if not signal:
                continue

            # Evita cadastrar duas vezes o mesmo sinal.
            if has_signal(
                symbol,
                signal["candle_time"]
            ):
                continue

            # Verifica limites de perdas.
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

            # Verifica quantidade de posições abertas.
            if len(open_positions()) >= settings.max_positions:

                send(
                    f"ℹ️ Sinal {symbol} ignorado: "
                    "limite de posições simultâneas atingido."
                )
                continue

            # Registra operação fictícia.
            row_id = add_signal(signal)

            # Envia alerta.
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

            logging.exception(
                "Erro analisando %s: %s",
                symbol,
                exc
            )

    logging.info("Ciclo concluído.")


def main():
    """
    Inicializa o monitoramento contínuo.
    """

    if settings.mode != "paper":
        raise SystemExit(
            "Este projeto é exclusivamente de simulação. "
            "MODE deve permanecer paper."
        )

    if not settings.birdeye_api_key:
        raise SystemExit(
            "Configure BIRDEYE_API_KEY antes de iniciar."
        )

    if not settings.xhype_mint:
        logging.warning(
            "XHYPE_MINT não configurado. "
            "Somente SOL será monitorado."
        )

    send(
        "🟢 Solana Trading Agent iniciado em MODO SIMULAÇÃO.\n"
        "Nenhuma transação real será enviada."
    )

    while True:

        start = time.time()

        try:
            cycle()

        except Exception:

            logging.exception(
                "Falha geral durante o ciclo."
            )

        elapsed = time.time() - start

        remaining = max(
            10,
            settings.poll_minutes * 60 - elapsed
        )

        logging.info(
            "Próximo ciclo em %.0f segundos.",
            remaining
        )

        time.sleep(remaining)


if __name__ == "__main__":
    main()
