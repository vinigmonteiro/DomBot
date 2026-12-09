import logging
import time
from datetime import datetime
from zoneinfo import ZoneInfo

from .config import settings
from .market import get_candles, get_wallet_token_balance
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


def _xhype_positions():
    return [p for p in open_positions() if p.get("symbol") == "xHYPE"]


def manage_paper_positions(market_data):
    """Gerencia somente posições simuladas de xHYPE."""
    candles = market_data.get("xHYPE")
    if not candles or len(candles) < 2:
        return

    # Mesma regra da estratégia: candle concluída, não a candle em formação.
    last = candles[-2]
    for pos in _xhype_positions():
        exit_price = None
        # Premissa conservadora se stop e alvo ocorrerem na mesma candle.
        if last["low"] <= pos["stop"]:
            exit_price = pos["stop"]
        elif last["high"] >= pos["target"]:
            exit_price = pos["target"]

        if exit_price is not None:
            pnl = (exit_price - pos["entry"]) * pos["quantity"]
            close_position(pos["id"], exit_price, pnl)
            send(
                f"📕 PAPER TRADE ENCERRADO #{pos['id']} — xHYPE\n"
                f"Saída: ${exit_price:.8f}\n"
                f"Resultado simulado: ${pnl:.2f}"
            )


def send_daily_report_if_due():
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
    pnl_label = f"+US${pnl:.2f}" if pnl > 0 else (
        f"-US${abs(pnl):.2f}" if pnl < 0 else "US$0.00"
    )
    message = (
        f"📊 RELATÓRIO DIÁRIO — {now.strftime('%d/%m/%Y')}\n"
        "DomBot | xHYPE | Simulação\n\n"
        f"Operações encerradas: {total}\n"
        f"Operações positivas: {wins}\n"
        f"Operações negativas: {losses}\n"
        f"Taxa de acerto: {win_rate:.1f}%\n"
        f"Resultado realizado: {pnl_label}\n"
        f"Posições abertas: {stats['open_positions']}\n\n"
        "Resultado exclusivamente simulado. Nenhuma transação real foi enviada."
    )
    send(message)
    mark_daily_report_sent(report_date)
    logging.info("Relatório diário de %s enviado ao Telegram.", report_date)


def cycle():
    logging.info("Iniciando ciclo paper exclusivo de xHYPE.")
    market_data = {}
    for symbol, mint in settings.watchlist.items():
        candles = get_candles(symbol, mint)
        market_data[symbol] = candles
        logging.info("%s: %s candles recebidos.", symbol, len(candles))

    # Consulta de leitura à blockchain; não há assinatura nem envio de ordens.
    token_balance = get_wallet_token_balance()
    # Usa o fechamento da última candle completa para valorar o saldo xHYPE.
    completed_price = market_data["xHYPE"][-2]["close"]
    equity_usd = token_balance * completed_price
    logging.info(
        "Saldo xHYPE: %.8f | preço ref.: $%.8f | patrimônio-base: $%.2f",
        token_balance, completed_price, equity_usd,
    )

    manage_paper_positions(market_data)

    positions = _xhype_positions()
    committed_notional = sum(float(p["entry"]) * float(p["quantity"]) for p in positions)
    available_notional = max(0.0, equity_usd - committed_notional)

    signal = analyze("xHYPE", market_data["xHYPE"], equity_usd, available_notional)
    if signal and not has_signal("xHYPE", signal["candle_time"]):
        daily_limit = equity_usd * settings.daily_loss_pct
        weekly_limit = equity_usd * settings.weekly_loss_pct
        daily_loss = realized_loss_since("day")
        weekly_loss = realized_loss_since("week")

        if daily_loss >= daily_limit or weekly_loss >= weekly_limit:
            send(
                "⛔ Sinal xHYPE bloqueado: limite percentual de perda "
                f"atingido (dia ${daily_loss:.2f}/${daily_limit:.2f}; "
                f"semana ${weekly_loss:.2f}/${weekly_limit:.2f})."
            )
        elif len(positions) >= settings.max_positions:
            send("ℹ️ Sinal xHYPE ignorado: limite de posições simultâneas atingido.")
        elif available_notional <= 0:
            send("ℹ️ Sinal xHYPE ignorado: saldo-base já comprometido nas posições paper.")
        else:
            row_id = add_signal(signal)
            send(
                f"🧪 NOVO SINAL PAPER #{row_id} — xHYPE\n"
                f"Estratégia: {signal['kind']}\n"
                f"Saldo real xHYPE: {token_balance:.8f}\n"
                f"Patrimônio-base: ${equity_usd:.2f}\n"
                f"Entrada: ${signal['entry']:.8f}\n"
                f"Stop: ${signal['stop']:.8f}\n"
                f"Alvo: ${signal['target']:.8f}\n"
                f"Posição simulada: ${signal['notional']:.2f}\n"
                f"Risco estimado: ${signal['risk']:.2f} "
                f"({settings.risk_pct:.1%} máx. do patrimônio)\n"
                f"R:R: {signal['rr']:.2f}:1\n"
                f"Motivo: {signal['reason']}\n"
                "Carteira consultada somente para leitura. Nenhuma ordem real enviada."
            )

    send_daily_report_if_due()
    logging.info("Ciclo xHYPE concluído.")


def main():
    if settings.mode != "paper":
        raise SystemExit("Projeto exclusivamente paper: MODE deve permanecer paper.")
    if not settings.birdeye_api_key:
        raise SystemExit("Configure BIRDEYE_API_KEY antes de iniciar.")
    if not settings.xhype_mint or not settings.wallet_address:
        raise SystemExit("Configure XHYPE_MINT e WALLET_ADDRESS.")

    send(
        "🟢 DomBot iniciado em MODO PAPER — somente xHYPE.\n"
        "Saldo xHYPE da carteira consultado apenas para leitura.\n"
        "Nenhuma transação real será assinada ou enviada."
    )

    next_cycle_at = time.monotonic()
    while True:
        try:
            send_daily_report_if_due()
        except Exception:
            logging.exception("Falha ao verificar relatório diário.")

        now_mono = time.monotonic()
        if now_mono >= next_cycle_at:
            try:
                cycle()
            except Exception as exc:
                logging.exception("Falha no ciclo paper.")
                # Falha fechada: não abre posição se saldo/dados não forem lidos.
                try:
                    send(f"⚠️ Ciclo xHYPE interrompido; nenhuma nova posição aberta. Erro: {type(exc).__name__}")
                except Exception:
                    logging.exception("Falha ao notificar erro no Telegram.")
            next_cycle_at = time.monotonic() + settings.poll_minutes * 60
        time.sleep(30)


if __name__ == "__main__":
    main()
