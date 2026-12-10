"""Carteira paper xHYPE spot: inventário + caixa USD, sem short e sem ordens reais.

Usa o mesmo SQLite configurado pelo DomBot e cria tabelas novas sem alterar
as tabelas antigas. A carteira é inicializada uma única vez com o saldo on-chain
lido em modo somente leitura; reinícios não redefinem o saldo simulado.
"""
import sqlite3
import json
import time
from datetime import datetime, time as datetime_time, timedelta
from zoneinfo import ZoneInfo
from pathlib import Path
from .config import settings


def _db():
    path = Path(settings.db_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(str(path), timeout=30)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA busy_timeout=30000")
    db.execute("""CREATE TABLE IF NOT EXISTS paper_portfolio (
        id INTEGER PRIMARY KEY CHECK(id=1),
        initial_xhype REAL NOT NULL,
        xhype_free REAL NOT NULL,
        cash_free REAL NOT NULL DEFAULT 0,
        initial_price REAL NOT NULL,
        initialized_at INTEGER NOT NULL,
        last_price REAL NOT NULL
    )""")
    db.execute("""CREATE TABLE IF NOT EXISTS paper_trades (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        side TEXT NOT NULL CHECK(side IN ('BUY','SELL')),
        strategy TEXT NOT NULL,
        entry REAL NOT NULL,
        stop REAL NOT NULL,
        target REAL NOT NULL,
        quantity REAL NOT NULL,
        notional REAL NOT NULL,
        risk_usd REAL NOT NULL,
        rr REAL NOT NULL,
        candle_time INTEGER NOT NULL,
        opened_at INTEGER NOT NULL,
        status TEXT NOT NULL DEFAULT 'OPEN',
        exit_price REAL,
        pnl REAL,
        closed_at INTEGER,
        close_reason TEXT,
        UNIQUE(side, candle_time)
    )""")
    # Migrações aditivas: preservam operações e saldos já existentes.
    trade_columns = {row["name"] for row in db.execute("PRAGMA table_info(paper_trades)").fetchall()}
    if "decision_context_json" not in trade_columns:
        db.execute("ALTER TABLE paper_trades ADD COLUMN decision_context_json TEXT")
    if "quantity_rebought" not in trade_columns:
        db.execute("ALTER TABLE paper_trades ADD COLUMN quantity_rebought REAL")
    if "quantity_not_rebought" not in trade_columns:
        db.execute("ALTER TABLE paper_trades ADD COLUMN quantity_not_rebought REAL")
    if "cash_used_to_close" not in trade_columns:
        db.execute("ALTER TABLE paper_trades ADD COLUMN cash_used_to_close REAL")
    db.execute("CREATE INDEX IF NOT EXISTS idx_paper_trades_status ON paper_trades(status)")
    # Histórico adicional de patrimônio; não altera nem remove tabelas antigas.
    db.execute("""CREATE TABLE IF NOT EXISTS paper_equity_history (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        observed_at INTEGER NOT NULL UNIQUE,
        equity REAL NOT NULL,
        peak_equity REAL NOT NULL,
        drawdown_pct REAL NOT NULL
    )""")
    db.commit()
    return db



def is_initialized():
    """Informa se o snapshot inicial já existe; não consulta a carteira on-chain."""
    with _db() as db:
        return db.execute("SELECT 1 FROM paper_portfolio WHERE id=1").fetchone() is not None


def initialize(wallet_xhype: float, price: float):
    if wallet_xhype < 0 or price <= 0:
        raise ValueError("Saldo inicial ou preço inválido para carteira paper.")
    with _db() as db:
        db.execute("""INSERT OR IGNORE INTO paper_portfolio
            (id, initial_xhype, xhype_free, cash_free, initial_price, initialized_at, last_price)
            VALUES (1, ?, ?, 0, ?, ?, ?)""", (wallet_xhype, wallet_xhype, price, int(time.time()), price))
        db.commit()
        return dict(db.execute("SELECT * FROM paper_portfolio WHERE id=1").fetchone())


def snapshot(price: float):
    with _db() as db:
        db.execute("UPDATE paper_portfolio SET last_price=? WHERE id=1", (price,))
        p = dict(db.execute("SELECT * FROM paper_portfolio WHERE id=1").fetchone())
        rows = [dict(r) for r in db.execute("SELECT * FROM paper_trades WHERE status='OPEN' ORDER BY id")]
        counts = db.execute("""SELECT COUNT(*) total,
            SUM(CASE WHEN status='CLOSED' THEN 1 ELSE 0 END) closed,
            COALESCE(SUM(CASE WHEN status='CLOSED' THEN pnl ELSE 0 END),0) pnl
            FROM paper_trades""").fetchone()
    equity = p['xhype_free'] * price + p['cash_free']
    unrealized = sum(((price - float(t['entry'])) if t['side'] == 'BUY' else (float(t['entry']) - price)) * float(t['quantity']) for t in rows)
    return {**p, 'price': price, 'equity': equity, 'open_trades': rows,
            'open_count': len(rows), 'trade_count': int(counts['total'] or 0),
            'closed_count': int(counts['closed'] or 0), 'realized_pnl': float(counts['pnl'] or 0),
            'unrealized_pnl': unrealized}


def open_trades():
    with _db() as db:
        return [dict(r) for r in db.execute("SELECT * FROM paper_trades WHERE status='OPEN' ORDER BY id")]


def counts_since(period):
    now = datetime.now(ZoneInfo("America/Sao_Paulo"))
    if period == "day":
        start = datetime.combine(now.date(), datetime_time.min, tzinfo=now.tzinfo)
    elif period == "week":
        monday = now.date() - timedelta(days=now.weekday())
        start = datetime.combine(monday, datetime_time.min, tzinfo=now.tzinfo)
    else:
        raise ValueError("Período deve ser 'day' ou 'week'.")
    cutoff = int(start.timestamp())
    with _db() as db:
        return int(db.execute("SELECT COUNT(*) FROM paper_trades WHERE opened_at>=?", (cutoff,)).fetchone()[0])


def has_trade(side, candle_time):
    with _db() as db:
        return db.execute("SELECT 1 FROM paper_trades WHERE side=? AND candle_time=?", (side, candle_time)).fetchone() is not None


def open_trade(signal):
    """Executa contabilmente uma compra/venda spot simulada, limitada aos saldos."""
    side = signal['side']
    with _db() as db:
        db.execute("BEGIN IMMEDIATE")
        p = db.execute("SELECT * FROM paper_portfolio WHERE id=1").fetchone()
        equity = float(p['xhype_free']) * signal['entry'] + float(p['cash_free'])
        cap = equity * settings.max_allocation_pct
        qty = min(float(signal['quantity']), cap / signal['entry'])
        notional = qty * signal['entry']
        if qty <= 0:
            db.rollback(); return None, "Tamanho calculado zero."
        if side == 'SELL':
            if qty > float(p['xhype_free']) + 1e-12:
                db.rollback(); return None, "Saldo xHYPE insuficiente para venda paper."
            db.execute("UPDATE paper_portfolio SET xhype_free=xhype_free-?, cash_free=cash_free+? WHERE id=1", (qty, notional))
        else:
            if notional > float(p['cash_free']) + 1e-8:
                db.rollback(); return None, "Caixa simulado insuficiente para recompra."
            db.execute("UPDATE paper_portfolio SET cash_free=cash_free-?, xhype_free=xhype_free+? WHERE id=1", (notional, qty))
        cur = db.execute("""INSERT INTO paper_trades
            (side,strategy,entry,stop,target,quantity,notional,risk_usd,rr,candle_time,opened_at,decision_context_json)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""", (side, signal['kind'], signal['entry'], signal['stop'],
            signal['target'], qty, notional, qty*abs(signal['entry']-signal['stop']), signal['rr'],
            signal['candle_time'], int(time.time()), json.dumps(signal.get('decision_context', {}), ensure_ascii=False, sort_keys=True)))
        db.commit()
        return cur.lastrowid, None


def save_decision_context(trade_id: int, context: dict):
    """Persiste os indicadores/racional da abertura para auditoria posterior."""
    payload = json.dumps(context, ensure_ascii=False, sort_keys=True, allow_nan=False)
    with _db() as db:
        db.execute("UPDATE paper_trades SET decision_context_json=? WHERE id=?", (payload, trade_id))
        db.commit()


def close_triggered(candle):
    """Encerra operações PAPER sem criar caixa ou inventário.

    Para SELL, recompra somente a quantidade que o caixa livre consegue pagar.
    Nunca vende xHYPE adicional para financiar a recompra. A diferença entre
    quantidade vendida e recomprada fica registrada como inventário liquidado.
    """
    closed = []
    with _db() as db:
        db.execute("BEGIN IMMEDIATE")
        rows = db.execute("SELECT * FROM paper_trades WHERE status='OPEN' ORDER BY id").fetchall()
        p = db.execute("SELECT * FROM paper_portfolio WHERE id=1").fetchone()
        xfree, cash = float(p['xhype_free']), float(p['cash_free'])
        for t in rows:
            side = t['side']; exit_price = None; reason = None
            # Se stop e alvo ocorrerem na mesma vela, aplica stop primeiro.
            if side == 'BUY':
                if candle['low'] <= t['stop']: exit_price, reason = float(t['stop']), 'STOP'
                elif candle['high'] >= t['target']: exit_price, reason = float(t['target']), 'ALVO'
            else:
                if candle['high'] >= t['stop']: exit_price, reason = float(t['stop']), 'STOP'
                elif candle['low'] <= t['target']: exit_price, reason = float(t['target']), 'ALVO'
            if exit_price is None:
                continue

            qty = float(t['quantity'])
            quantity_rebought = 0.0
            quantity_not_rebought = 0.0
            cash_used = 0.0
            if side == 'BUY':
                # BUY representa inventário adquirido; a saída vende o inventário
                # original e credita o caixa correspondente.
                if xfree + 1e-12 < qty:
                    # Falha fechada: não inventa inventário para encerrar.
                    continue
                xfree -= qty
                cash += qty * exit_price
                pnl = (exit_price - float(t['entry'])) * qty
            else:
                # Venda inicial já debitou o inventário e creditou o caixa.
                # Recompra limitada ao caixa total realmente disponível agora.
                affordable_qty = max(0.0, cash / exit_price) if exit_price > 0 else 0.0
                quantity_rebought = min(qty, affordable_qty)
                cash_used = quantity_rebought * exit_price
                quantity_not_rebought = max(0.0, qty - quantity_rebought)
                xfree += quantity_rebought
                cash = max(0.0, cash - cash_used)
                # P&L econômico versus manter o inventário: considera a quantidade
                # originalmente vendida, inclusive a parcela não recomprada.
                pnl = (float(t['entry']) - exit_price) * qty

            db.execute("""UPDATE paper_trades
                SET status='CLOSED', exit_price=?, pnl=?, closed_at=?, close_reason=?,
                    quantity_rebought=?, quantity_not_rebought=?, cash_used_to_close=?
                WHERE id=?""",
                (exit_price, pnl, int(time.time()), reason, quantity_rebought,
                 quantity_not_rebought, cash_used, t['id']))
            closed.append({'id': t['id'], 'side': side, 'exit': exit_price, 'pnl': pnl,
                           'reason': reason, 'quantity_sold': qty if side == 'SELL' else 0.0,
                           'quantity_rebought': quantity_rebought,
                           'quantity_not_rebought': quantity_not_rebought,
                           'cash_used_to_close': cash_used})
        # Saldos nunca podem ficar negativos; toda movimentação foi limitada acima.
        if xfree < -1e-9 or cash < -1e-8:
            db.rollback()
            raise RuntimeError("Invariante da carteira PAPER violada: saldo negativo.")
        db.execute("UPDATE paper_portfolio SET xhype_free=?, cash_free=? WHERE id=1",
                   (max(0.0, xfree), max(0.0, cash)))
        db.commit()
    return closed



def update_trailing_stops(candle, atr: float):
    """Ajusta stops somente após candle fechado; nunca afrouxa o stop existente."""
    if not settings.trailing_stop_enabled or atr <= 0:
        return []
    changed = []
    close = float(candle["close"])
    with _db() as db:
        db.execute("BEGIN IMMEDIATE")
        rows = db.execute("SELECT * FROM paper_trades WHERE status='OPEN'").fetchall()
        for t in rows:
            entry, old_stop = float(t["entry"]), float(t["stop"])
            initial_risk = abs(entry - old_stop)
            if initial_risk <= 0:
                continue
            if t["side"] == "BUY":
                favorable = close - entry
                if favorable < initial_risk:
                    continue
                candidate = max(entry, close - settings.trailing_stop_atr_multiple * atr)
                new_stop = max(old_stop, candidate)
            else:
                favorable = entry - close
                if favorable < initial_risk:
                    continue
                candidate = min(entry, close + settings.trailing_stop_atr_multiple * atr)
                new_stop = min(old_stop, candidate)
            if (t["side"] == "BUY" and new_stop > old_stop) or (t["side"] == "SELL" and new_stop < old_stop):
                db.execute("UPDATE paper_trades SET stop=? WHERE id=?", (new_stop, t["id"]))
                changed.append({"id": t["id"], "side": t["side"], "old_stop": old_stop, "new_stop": new_stop})
        db.commit()
    return changed


def record_equity_snapshot(price: float):
    """Persiste patrimônio e drawdown em tabela auxiliar, sem tocar no histórico legado."""
    snap = snapshot(price)
    now = int(time.time())
    with _db() as db:
        prior_peak = db.execute("SELECT MAX(peak_equity) FROM paper_equity_history").fetchone()[0]
        peak = max(float(prior_peak or 0), float(snap["equity"]))
        drawdown = ((peak - snap["equity"]) / peak * 100) if peak > 0 else 0.0
        db.execute("INSERT OR REPLACE INTO paper_equity_history (observed_at,equity,peak_equity,drawdown_pct) VALUES (?,?,?,?)",
                   (now, snap["equity"], peak, drawdown))
        max_dd = db.execute("SELECT COALESCE(MAX(drawdown_pct),0) FROM paper_equity_history").fetchone()[0]
        db.commit()
    snap["drawdown_pct"] = drawdown
    snap["max_drawdown_pct"] = float(max_dd or 0)
    return snap


def realized_losses_since(period):
    """Soma perdas realizadas no dia/semana corrente, no fuso de São Paulo."""
    now = datetime.now(ZoneInfo("America/Sao_Paulo"))
    if period == "day":
        start = datetime.combine(now.date(), datetime_time.min, tzinfo=now.tzinfo)
    elif period == "week":
        monday = now.date() - timedelta(days=now.weekday())
        start = datetime.combine(monday, datetime_time.min, tzinfo=now.tzinfo)
    else:
        raise ValueError("Período deve ser 'day' ou 'week'.")
    cutoff = int(start.timestamp())
    with _db() as db:
        row = db.execute(
            """SELECT COALESCE(SUM(CASE WHEN pnl < 0 THEN -pnl ELSE 0 END), 0)
               FROM paper_trades WHERE status='CLOSED' AND closed_at >= ?""",
            (cutoff,),
        ).fetchone()
    return float(row[0] or 0.0)


def performance(price):
    s = snapshot(price)
    with _db() as db:
        row = db.execute("""SELECT COUNT(*) total,
            SUM(CASE WHEN pnl>0 THEN 1 ELSE 0 END) wins,
            SUM(CASE WHEN pnl<0 THEN 1 ELSE 0 END) losses,
            COALESCE(SUM(pnl),0) pnl FROM paper_trades WHERE status='CLOSED'""").fetchone()
    wins, losses = int(row['wins'] or 0), int(row['losses'] or 0)
    gross_profit = 0.0
    gross_loss = 0.0
    with _db() as db:
        sums = db.execute("SELECT COALESCE(SUM(CASE WHEN pnl>0 THEN pnl ELSE 0 END),0), COALESCE(SUM(CASE WHEN pnl<0 THEN -pnl ELSE 0 END),0) FROM paper_trades WHERE status='CLOSED'").fetchone()
        max_dd = db.execute("SELECT COALESCE(MAX(drawdown_pct),0) FROM paper_equity_history").fetchone()[0]
    gross_profit, gross_loss = float(sums[0] or 0), float(sums[1] or 0)
    return {**s, 'closed': int(row['total'] or 0), 'wins': wins,
            'losses': losses, 'realized_pnl': float(row['pnl'] or 0),
            'win_rate_pct': (wins / int(row['total']) * 100) if int(row['total'] or 0) else 0.0,
            'profit_factor': (gross_profit / gross_loss) if gross_loss > 0 else (float('inf') if gross_profit > 0 else 0.0),
            'gross_profit': gross_profit, 'gross_loss': gross_loss,
            'max_drawdown_pct': float(max_dd or 0)}
