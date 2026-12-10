import sqlite3
from datetime import datetime, time, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo
from .config import settings

SAO_PAULO = ZoneInfo("America/Sao_Paulo")

def connect():
    Path(settings.db_path).parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(settings.db_path)
    db.row_factory = sqlite3.Row
    db.execute("""CREATE TABLE IF NOT EXISTS signals (
        id INTEGER PRIMARY KEY AUTOINCREMENT, symbol TEXT, kind TEXT,
        entry REAL, stop REAL, target REAL, quantity REAL, notional REAL,
        risk REAL, rr REAL, candle_time INTEGER,
        created_at TEXT DEFAULT CURRENT_TIMESTAMP, status TEXT DEFAULT 'OPEN',
        exit_price REAL, pnl REAL, closed_at TEXT)""")
    cols = {r['name'] for r in db.execute("PRAGMA table_info(signals)").fetchall()}
    if 'closed_at' not in cols:
        db.execute("ALTER TABLE signals ADD COLUMN closed_at TEXT")
    db.execute("CREATE TABLE IF NOT EXISTS daily_reports (report_date TEXT PRIMARY KEY, sent_at TEXT DEFAULT CURRENT_TIMESTAMP)")
    db.execute("CREATE TABLE IF NOT EXISTS hourly_reports (report_hour TEXT PRIMARY KEY, sent_at TEXT DEFAULT CURRENT_TIMESTAMP)")
    db.commit()
    return db

def has_signal(symbol, candle_time):
    with connect() as db:
        return db.execute("SELECT 1 FROM signals WHERE symbol=? AND candle_time=?", (symbol, candle_time)).fetchone() is not None

def open_positions():
    with connect() as db:
        return db.execute("SELECT * FROM signals WHERE status='OPEN' ORDER BY id").fetchall()

def add_signal(signal):
    with connect() as db:
        cur = db.execute("""INSERT INTO signals
            (symbol,kind,entry,stop,target,quantity,notional,risk,rr,candle_time)
            VALUES (?,?,?,?,?,?,?,?,?,?)""", tuple(signal[k] for k in
            ('symbol','kind','entry','stop','target','quantity','notional','risk','rr','candle_time')))
        db.commit()
        return cur.lastrowid

def close_position(row_id, price, pnl):
    with connect() as db:
        db.execute("UPDATE signals SET status='CLOSED', exit_price=?, pnl=?, closed_at=CURRENT_TIMESTAMP WHERE id=?", (price,pnl,row_id))
        db.commit()

def realized_loss_since(period):
    modifier = '-1 day' if period == 'day' else '-7 days'
    with connect() as db:
        row = db.execute("SELECT COALESCE(SUM(CASE WHEN pnl<0 THEN -pnl ELSE 0 END),0) AS loss FROM signals WHERE status='CLOSED' AND closed_at >= datetime('now',?)", (modifier,)).fetchone()
        return float(row['loss'] or 0)

def _utc_bounds(report_date):
    day = datetime.strptime(report_date, '%Y-%m-%d').date()
    start = datetime.combine(day, time.min, tzinfo=SAO_PAULO)
    end = start + timedelta(days=1)
    return start.astimezone(timezone.utc).strftime('%Y-%m-%d %H:%M:%S'), end.astimezone(timezone.utc).strftime('%Y-%m-%d %H:%M:%S')

def _week_bounds(now=None):
    now = now or datetime.now(SAO_PAULO)
    monday = now.date() - timedelta(days=now.weekday())
    start = datetime.combine(monday, time.min, tzinfo=SAO_PAULO)
    end = start + timedelta(days=7)
    return start.astimezone(timezone.utc).strftime('%Y-%m-%d %H:%M:%S'), end.astimezone(timezone.utc).strftime('%Y-%m-%d %H:%M:%S')

def get_trade_counts(now=None):
    now = now or datetime.now(SAO_PAULO)
    ds, de = _utc_bounds(now.date().isoformat())
    ws, we = _week_bounds(now)
    with connect() as db:
        day = db.execute("SELECT COUNT(*) n FROM signals WHERE symbol='xHYPE' AND created_at>=? AND created_at<?", (ds,de)).fetchone()['n']
        week = db.execute("SELECT COUNT(*) n FROM signals WHERE symbol='xHYPE' AND created_at>=? AND created_at<?", (ws,we)).fetchone()['n']
    return {'daily': int(day), 'weekly': int(week)}

def get_daily_report(report_date):
    start, end = _utc_bounds(report_date)
    with connect() as db:
        row = db.execute("""SELECT COUNT(*) total_closed,
            SUM(CASE WHEN pnl>0 THEN 1 ELSE 0 END) wins,
            SUM(CASE WHEN pnl<0 THEN 1 ELSE 0 END) losses,
            COALESCE(SUM(pnl),0) realized_pnl FROM signals
            WHERE status='CLOSED' AND closed_at>=? AND closed_at<?""", (start,end)).fetchone()
        opened = db.execute("SELECT COUNT(*) n FROM signals WHERE status='OPEN' AND symbol='xHYPE'").fetchone()['n']
    return {'total_closed':int(row['total_closed'] or 0),'wins':int(row['wins'] or 0),'losses':int(row['losses'] or 0),'realized_pnl':float(row['realized_pnl'] or 0),'open_positions':int(opened or 0)}

def daily_report_already_sent(report_date):
    with connect() as db:
        return db.execute("SELECT 1 FROM daily_reports WHERE report_date=?", (report_date,)).fetchone() is not None

def mark_daily_report_sent(report_date):
    with connect() as db:
        db.execute("INSERT OR IGNORE INTO daily_reports(report_date) VALUES(?)", (report_date,)); db.commit()

def hourly_report_already_sent(report_hour):
    with connect() as db:
        return db.execute("SELECT 1 FROM hourly_reports WHERE report_hour=?", (report_hour,)).fetchone() is not None

def mark_hourly_report_sent(report_hour):
    with connect() as db:
        db.execute("INSERT OR IGNORE INTO hourly_reports(report_hour) VALUES(?)", (report_hour,)); db.commit()
