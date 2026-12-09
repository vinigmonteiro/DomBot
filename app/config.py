import os
from dataclasses import dataclass

def _float(name: str, default: float) -> float:
    try:
        return float(os.getenv(name, str(default)))
    except ValueError:
        return default

def _int(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, str(default)))
    except ValueError:
        return default

@dataclass(frozen=True)
class Settings:
    mode: str = os.getenv("MODE", "paper").lower()
    poll_minutes: int = _int("POLL_MINUTES", 15)
    birdeye_api_key: str = os.getenv("BIRDEYE_API_KEY", "")
    telegram_bot_token: str = os.getenv("TELEGRAM_BOT_TOKEN", "")
    telegram_chat_id: str = os.getenv("TELEGRAM_CHAT_ID", "")
    xhype_mint: str = os.getenv("XHYPE_MINT", "").strip()
    sol_mint: str = os.getenv("SOL_MINT", "So11111111111111111111111111111111111111112")
    risk_usd: float = _float("RISK_USD", 10)
    exceptional_risk_usd: float = _float("EXCEPTIONAL_RISK_USD", 100)
    max_order_usd: float = _float("MAX_ORDER_USD", 250)
    min_rr: float = _float("MIN_RR", 2)
    max_positions: int = _int("MAX_POSITIONS", 2)
    daily_loss_limit_usd: float = _float("DAILY_LOSS_LIMIT_USD", 15)
    weekly_loss_limit_usd: float = _float("WEEKLY_LOSS_LIMIT_USD", 30)
    candle_limit: int = _int("CANDLE_LIMIT", 120)
    db_path: str = os.getenv("DB_PATH", "data/trading.db")

    @property
    def watchlist(self):
        items = {"SOL": self.sol_mint}
        if self.xhype_mint:
            items["xHYPE"] = self.xhype_mint
        return items

settings = Settings()
