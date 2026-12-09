import sqlite3
from pathlib import Path
from .config import settings

def connect():
    Path(settings.db_path).parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(settings.db_path)
    db.row_factory = sqlite3.Row
    db.execute("""CREATE TABLE IF NOT EXISTS signals (
        id INTEGER PRIMARY KEY AUTOINCREMENT, symbol TEXT, kind TEXT, entry REAL,
        stop REAL, target REAL, quantity REAL, notional REAL, risk REAL, rr REAL,
        candle_time INTEGER, created_at TEXT DEFAULT CURRENT_TIMESTAMP,
        status TEXT DEFAULT 'OPEN', exit_price REAL, pnl REAL
    )""")
    db.commit()
    return db

def has_signal(symbol, candle_time):
    with connect() as db:
        return db.execute("SELECT 1 FROM signals WHERE symbol=? AND candle_time=?",
                          (symbol, candle_time)).fetchone() is not None

def open_positions():
    with connect() as db:
        return db.execute("SELECT * FROM signals WHERE status='OPEN'").fetchall()

def add_signal(s):
    with connect() as db:
        cur = db.execute("""INSERT INTO signals
            (symbol,kind,entry,stop,target,quantity,notional,risk,rr,candle_time)
            VALUES (?,?,?,?,?,?,?,?,?,?)""",
            (s["symbol"],s["kind"],s["entry"],s["stop"],s["target"],
             s["quantity"],s["notional"],s["risk"],s["rr"],s["candle_time"]))
        db.commit()
        return cur.lastrowid

def close_position(row_id, price, pnl):
    with connect() as db:
        db.execute("UPDATE signals SET status='CLOSED', exit_price=?, pnl=? WHERE id=?",
                   (price,pnl,row_id))
        db.commit()

def realized_loss_since(period):
    # period: 'day' or 'week'; SQLite uses UTC.
    modifier = "-1 day" if period == "day" else "-7 days"
    with connect() as db:
        row = db.execute("""SELECT COALESCE(SUM(CASE WHEN pnl < 0 THEN -pnl ELSE 0 END),0) AS loss
            FROM signals WHERE status='CLOSED' AND created_at >= datetime('now', ?)""",
            (modifier,)).fetchone()
        return float(row["loss"] or 0)
