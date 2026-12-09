
def cycle():
    logging.info("Iniciando ciclo em modo %s", settings.mode)

    # Inicializa os dados antes de consultar os ativos.
    market_data = {}

    # Consulta os ativos, um por vez.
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

        # Pausa entre consultas para respeitar a API.
        time.sleep(3)

    # Gerencia posições simuladas com os dados recebidos.
    manage_paper_positions(market_data)

    # Analisa oportunidades.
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
                f"Risco: ${signal['risk']:.2f} | "
                f"R:R {signal['rr']:.1f}:1\n"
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
