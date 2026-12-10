import os
from dataclasses import dataclass

def _float(name: str, default: float) -> float:
    try:
        return float(os.getenv(name, str(default)))
    except (TypeError, ValueError):
        return default

def _int(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, str(default)))
    except (TypeError, ValueError):
        return default

@dataclass(frozen=True)
class Settings:
    # Este agente é deliberadamente restrito à simulação.
    mode: str = os.getenv("MODE", "paper").lower()
    poll_minutes: int = _int("POLL_MINUTES", 15)
    birdeye_api_key: str = os.getenv("BIRDEYE_API_KEY", "")
    telegram_bot_token: str = os.getenv("TELEGRAM_BOT_TOKEN", "")
    telegram_chat_id: str = os.getenv("TELEGRAM_CHAT_ID", "")

    xhype_mint: str = os.getenv(
        "XHYPE_MINT", "7ga6rtE9qSb3wdEiDCpTu2kHqoGVfT52jD8ign1rYTvx"
    ).strip()
    wallet_address: str = os.getenv(
        "WALLET_ADDRESS", "CgLkDS6mMwJYYEdJsYuhp2vxiN5SxN6qAfmPXsxcP8JN"
    ).strip()
    solana_rpc_url: str = os.getenv(
        "SOLANA_RPC_URL", "https://api.mainnet-beta.solana.com"
    ).strip()

    # HYPE é apenas referência de mercado; nunca é negociado pelo bot.
    hyperliquid_info_url: str = os.getenv(
        "HYPERLIQUID_INFO_URL", "https://api.hyperliquid.xyz/info"
    ).strip()
    hype_spot_pair: str = os.getenv("HYPE_SPOT_PAIR", "HYPE/USDC").strip().upper()

    # Perfil paper agressivo: percentual do patrimônio em xHYPE.
    risk_pct: float = _float("RISK_PCT", 0.05)
    max_allocation_pct: float = min(0.20, max(0.01, _float("MAX_ALLOCATION_PCT", 0.20)))
    daily_trade_limit: int = _int("DAILY_TRADE_LIMIT", 5)
    # Limites de perda realizados, calculados sobre o patrimônio paper atual.
    daily_loss_limit_pct: float = min(1.0, max(0.0, _float("DAILY_LOSS_LIMIT_PCT", 0.05)))
    weekly_loss_limit_pct: float = min(1.0, max(0.0, _float("WEEKLY_LOSS_LIMIT_PCT", 0.10)))
    weekly_trade_limit: int = _int("WEEKLY_TRADE_LIMIT", 25)
    min_rr: float = _float("MIN_RR", 2.5)
    max_rr: float = _float("MAX_RR", 3.0)
    stop_atr_multiple: float = _float("STOP_ATR_MULTIPLE", 2.0)
    # Preferência operacional: no mínimo 5 posições simultâneas.
    # Evita que um MAX_POSITIONS antigo no Render (ex.: 2) reduza o limite.
    max_positions: int = max(5, _int("MAX_POSITIONS", 5))
    candle_limit: int = _int("CANDLE_LIMIT", 120)
    db_path: str = os.getenv("DB_PATH", "data/trading.db")

    @property
    def watchlist(self):
        # Não consulta nem negocia SOL ou outros tokens.
        return {"xHYPE": self.xhype_mint}

settings = Settings()
