"""Backtest offline da estratégia integrada HYPE Spot + xHYPE.

Uso: importar run_backtest(xhype_candles, hype_candles). Espera candles OHLCV
em ordem cronológica, timestamps Unix em segundos e dados históricos suficientes.
Não é chamado pelo loop ao vivo e não envia ordens.
"""
from statistics import mean
from .config import settings
from .strategy import evaluate, evaluate_sell
from .quality import adaptive_risk, confirmation_score


def _atr(candles, period=14):
    data = candles[:-1]
    trs = []
    for i in range(1, len(data)):
        cur, prev = data[i], data[i-1]
        trs.append(max(cur["high"]-cur["low"], abs(cur["high"]-prev["close"]), abs(cur["low"]-prev["close"])))
    return mean(trs[-period:]) if trs else 0.0


def _trend(candles):
    data = candles[:-1]
    if len(data) < 50:
        return "INSUFFICIENT"
    closes = [float(c["close"]) for c in data]
    sma20, sma50 = mean(closes[-20:]), mean(closes[-50:])
    if closes[-1] > sma20 > sma50:
        return "ALTA"
    if closes[-1] < sma20 < sma50:
        return "BAIXA"
    return "LATERAL / MISTA"


def run_backtest(xhype_candles, hype_candles, initial_xhype=0.0, initial_cash=1000.0,
                 fee_bps=None, slippage_bps=None, stop_atr_multiple=3.0, target_rr=3.0,
                 risk_pct_cap=None):
    """Backtest conservador candle-a-candle; stop tem prioridade se stop/alvo na mesma vela."""
    """
    stop_atr_multiple/target_rr definem o range experimental. risk_pct_cap=None
    remove o teto fixo de risco: o risco financeiro passa a ser consequência da
    distância do stop e da posição, limitada pelo notional de 20% e pelos saldos.
    Para reproduzir a configuração antiga, use stop_atr_multiple=2.0,
    target_rr=2.75 e risk_pct_cap=0.05.
    """
    if float(stop_atr_multiple) <= 0 or float(target_rr) <= 0:
        raise ValueError("stop_atr_multiple e target_rr devem ser positivos")
    if risk_pct_cap is not None and not 0 < float(risk_pct_cap) <= 1:
        raise ValueError("risk_pct_cap deve estar entre 0 e 1 ou ser None")
    fee = (settings.simulated_fee_bps if fee_bps is None else float(fee_bps)) / 10000
    slip = (settings.simulated_slippage_bps if slippage_bps is None else float(slippage_bps)) / 10000
    hmap = {int(c["time"]): c for c in hype_candles}
    cash, tokens = float(initial_cash), float(initial_xhype)
    trades, position, equity_curve = [], None, []
    start = max(52, 50)
    for i in range(start, min(len(xhype_candles), 100000)):
        xprefix = xhype_candles[:i+1]
        candle = xprefix[-2]
        hprefix = [c for c in hype_candles if int(c["time"]) <= int(candle["time"]) + 900]
        if len(hprefix) < 52:
            continue
        htrend = _trend(hprefix)
        price = float(candle["close"])
        if position:
            side = position["side"]
            exit_price = None
            reason = None
            if side == "BUY":
                if candle["low"] <= position["stop"]:
                    exit_price, reason = position["stop"], "STOP"
                elif candle["high"] >= position["target"]:
                    exit_price, reason = position["target"], "TARGET"
            else:
                if candle["high"] >= position["stop"]:
                    exit_price, reason = position["stop"], "STOP"
                elif candle["low"] <= position["target"]:
                    exit_price, reason = position["target"], "TARGET"
            if exit_price is not None:
                qty = position["quantity"]
                if side == "BUY":
                    executed = exit_price * (1-slip)
                    proceeds = qty * executed * (1-fee)
                    cash += proceeds
                    tokens -= qty
                    pnl = proceeds - position["cost"]
                else:
                    executed = exit_price * (1+slip)
                    cost = qty * executed * (1+fee)
                    quantity_rebought = min(qty, cash / (executed * (1+fee))) if executed > 0 else 0.0
                    actual_cost = quantity_rebought * executed * (1+fee)
                    quantity_not_rebought = max(0.0, qty - quantity_rebought)
                    cash = max(0.0, cash - actual_cost)
                    tokens += quantity_rebought
                    cost = actual_cost
                    pnl = position["proceeds"] - cost
                trades.append({"side": side, "entry": position["entry"], "exit": executed,
                               "quantity": qty, "quantity_rebought": quantity_rebought if side == "SELL" else qty,
                               "quantity_not_rebought": quantity_not_rebought if side == "SELL" else 0.0,
                               "pnl": pnl, "reason": reason,
                               "opened_at": position["time"], "closed_at": candle["time"]})
                position = None
            elif position:
                atr = _atr(xprefix)
                initial_risk = position.get("initial_risk", 0.0)
                if atr > 0 and initial_risk > 0:
                    if side == "BUY" and price - position["entry"] >= initial_risk:
                        position["stop"] = max(position["stop"], position["entry"], price-settings.trailing_stop_atr_multiple*atr)
                    elif side == "SELL" and position["entry"] - price >= initial_risk:
                        position["stop"] = min(position["stop"], position["entry"], price+settings.trailing_stop_atr_multiple*atr)
        if not position:
            equity = cash + tokens * price
            buy, diag = evaluate("xHYPE", xprefix, equity, cash,
                                 stop_atr_multiple=stop_atr_multiple, target_rr=target_rr)
            sell, sdiag = evaluate_sell(xprefix, stop_atr_multiple=stop_atr_multiple,
                                        target_rr=target_rr)
            # HYPE spot em baixa bloqueia compras; divergência/lateral exige filtro reforçado.
            xtrend = diag.get("trend")
            allowed = htrend == "ALTA" and xtrend == "ALTA"
            if htrend == "ALTA" and not allowed:
                allowed = diag.get("rsi", 0) > 50 and (diag.get("volume_ratio") or 0) >= 1.5
            if htrend == "LATERAL / MISTA":
                allowed = diag.get("rsi", 0) > 50 and (diag.get("volume_ratio") or 0) >= 1.5
            score, _ = confirmation_score(diag, {"trend": htrend, "xhype_trend": xtrend,
                "correlations": {"15m": {"correlation": None, "beta": None}}}, buy)
            risk_factor, _ = adaptive_risk(diag.get("atr_pct"))
            if buy and allowed and score >= settings.min_signal_score and cash > 0 and risk_factor > 0:
                allocation = equity * settings.max_allocation_pct
                dist = buy["entry"] - buy["stop"]
                risk_limited_qty = (equity * float(risk_pct_cap) * risk_factor / dist) if risk_pct_cap is not None and dist > 0 else float("inf")
                qty = min(risk_limited_qty, allocation/buy["entry"], cash/buy["entry"])
                if qty > 0:
                    entry = buy["entry"] * (1+slip)
                    cost = qty * entry * (1+fee)
                    if cost <= cash:
                        cash -= cost
                        tokens += qty
                        position = {"side": "BUY", "entry": entry, "stop": buy["stop"],
                                    "target": buy["target"], "quantity": qty, "cost": cost,
                                    "initial_risk": abs(buy["entry"]-buy["stop"]), "time": candle["time"]}
            elif sell and tokens > 0:
                dist = sell["stop"] - sell["entry"]
                risk_limited_qty = (equity * float(risk_pct_cap) * risk_factor / dist) if risk_pct_cap is not None and dist > 0 else float("inf")
                qty = min(risk_limited_qty,
                          equity*settings.max_allocation_pct/sell["entry"], tokens)
                if qty > 0:
                    entry = sell["entry"] * (1-slip)
                    proceeds = qty * entry * (1-fee)
                    tokens -= qty
                    cash += proceeds
                    position = {"side": "SELL", "entry": entry, "stop": sell["stop"],
                                "target": sell["target"], "quantity": qty,
                                "proceeds": proceeds, "initial_risk": abs(sell["stop"]-sell["entry"]),
                                "time": candle["time"]}
        equity_curve.append(cash + tokens * price)
    closed = len(trades)
    wins = sum(1 for t in trades if t["pnl"] > 0)
    losses = sum(1 for t in trades if t["pnl"] < 0)
    gross_profit = sum(t["pnl"] for t in trades if t["pnl"] > 0)
    gross_loss = -sum(t["pnl"] for t in trades if t["pnl"] < 0)
    peak, max_dd = 0.0, 0.0
    for value in equity_curve:
        peak = max(peak, value)
        if peak > 0:
            max_dd = max(max_dd, (peak-value)/peak*100)
    final_price = float(xhype_candles[-2]["close"]) if len(xhype_candles) > 1 else 0.0
    final_equity = cash + tokens * final_price
    return {"initial_equity": float(initial_cash + initial_xhype * float(xhype_candles[start]["close"])),
            "final_equity": final_equity, "net_pnl": final_equity - (initial_cash + initial_xhype * float(xhype_candles[start]["close"])),
            "trades": closed, "wins": wins, "losses": losses,
            "win_rate_pct": wins/closed*100 if closed else 0.0,
            "profit_factor": gross_profit/gross_loss if gross_loss else (float("inf") if gross_profit else 0.0),
            "max_drawdown_pct": max_dd, "open_position": position,
            "cash": cash, "xhype": tokens, "trade_log": trades,
            "assumptions": {"fee_bps": fee*10000, "slippage_bps": slip*10000,
                            "stop_atr_multiple": float(stop_atr_multiple), "target_rr": float(target_rr),
                            "risk_pct_cap": None if risk_pct_cap is None else float(risk_pct_cap),
                            "max_allocation_pct": settings.max_allocation_pct,
                            "note": "Backtest candle-a-candle; risco varia com distância do stop e quantidade; não representa execução real nem garante resultado futuro."}}

if __name__ == "__main__":
    import argparse
    import json
    from pathlib import Path
    parser = argparse.ArgumentParser(description="Backtest offline PAPER xHYPE + HYPE Spot")
    parser.add_argument("candles_json", help="JSON com arrays xhype_candles e hype_candles")
    parser.add_argument("--initial-xhype", type=float, default=0.0)
    parser.add_argument("--initial-cash", type=float, default=1000.0)
    parser.add_argument("--stop-atr", type=float, default=3.0)
    parser.add_argument("--target-rr", type=float, default=3.0)
    parser.add_argument("--risk-pct-cap", type=float, default=None, help="Teto legado de risco por trade; omitido = risco proporcional ao stop")
    args = parser.parse_args()
    payload = json.loads(Path(args.candles_json).read_text(encoding="utf-8"))
    result = run_backtest(payload["xhype_candles"], payload["hype_candles"],
                          initial_xhype=args.initial_xhype, initial_cash=args.initial_cash,
                          stop_atr_multiple=args.stop_atr, target_rr=args.target_rr,
                          risk_pct_cap=args.risk_pct_cap)
    result.pop("trade_log", None)
    result.pop("open_position", None)
    print(json.dumps(result, ensure_ascii=False, indent=2))
