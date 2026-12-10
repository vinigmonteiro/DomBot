"""Histórico persistente das métricas HYPE/xHYPE no SQLite existente.

Cria somente uma tabela auxiliar com CREATE TABLE IF NOT EXISTS; não altera
nem recria as tabelas de posições/sinais do DomBot.
"""
import sqlite3
import time
from pathlib import Path

from .config import settings


def _connect():
    db_path = Path(settings.db_path)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(str(db_path), timeout=20)
    db.row_factory = sqlite3.Row
    db.execute("""
        CREATE TABLE IF NOT EXISTS market_context_history (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            observed_at INTEGER NOT NULL UNIQUE,
            xhype_price REAL,
            hype_price REAL,
            corr_15m REAL,
            beta_15m REAL,
            samples_15m INTEGER,
            corr_1h REAL,
            beta_1h REAL,
            samples_1h INTEGER,
            corr_4h REAL,
            beta_4h REAL,
            samples_4h INTEGER,
            lag_candles INTEGER,
            lag_corr REAL,
            lag_samples INTEGER,
            xhype_trend TEXT,
            hype_trend TEXT,
            agreement TEXT
        )
    """)
    db.execute("CREATE INDEX IF NOT EXISTS idx_market_context_observed_at ON market_context_history(observed_at)")
    db.commit()
    return db


def record_context(context, xhype_price=None):
    """Grava uma leitura por ciclo. Falhas de consulta não geram linhas falsas."""
    if not context or not context.get("available"):
        return False
    metrics = context.get("correlations") or {}
    m15, m1h, m4h = (metrics.get(k) or {} for k in ("15m", "1h", "4h"))
    lag = context.get("lag") or {}
    now = int(time.time())
    with _connect() as db:
        db.execute("""
            INSERT OR IGNORE INTO market_context_history (
                observed_at, xhype_price, hype_price,
                corr_15m, beta_15m, samples_15m,
                corr_1h, beta_1h, samples_1h,
                corr_4h, beta_4h, samples_4h,
                lag_candles, lag_corr, lag_samples,
                xhype_trend, hype_trend, agreement
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            now, xhype_price, context.get("price"),
            m15.get("correlation"), m15.get("beta"), int(m15.get("samples", 0)),
            m1h.get("correlation"), m1h.get("beta"), int(m1h.get("samples", 0)),
            m4h.get("correlation"), m4h.get("beta"), int(m4h.get("samples", 0)),
            lag.get("lag_candles"), lag.get("correlation"), int(lag.get("samples", 0)),
            context.get("xhype_trend"), context.get("trend"), context.get("agreement"),
        ))
        db.commit()
    return True


def get_context_summary(hours=24):
    """Resumo descritivo das leituras armazenadas na janela solicitada."""
    cutoff = int(time.time()) - int(hours * 3600)
    with _connect() as db:
        row = db.execute("""
            SELECT COUNT(*) AS readings,
                   AVG(corr_15m) AS avg_corr_15m,
                   AVG(corr_1h) AS avg_corr_1h,
                   AVG(corr_4h) AS avg_corr_4h,
                   AVG(beta_1h) AS avg_beta_1h,
                   AVG(beta_4h) AS avg_beta_4h,
                   SUM(CASE WHEN agreement='DIVERGÊNCIA' THEN 1 ELSE 0 END) AS divergences,
                   SUM(CASE WHEN agreement='ALINHADOS' THEN 1 ELSE 0 END) AS aligned,
                   SUM(CASE WHEN agreement='SEM CONFIRMAÇÃO' THEN 1 ELSE 0 END) AS unconfirmed
            FROM market_context_history
            WHERE observed_at >= ?
        """, (cutoff,)).fetchone()
    return dict(row) if row else {"readings": 0}
