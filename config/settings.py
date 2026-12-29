import os
from dataclasses import dataclass
from dotenv import load_dotenv

# Load .env file from project root
dot_env_file = os.path.join(os.path.dirname(os.path.dirname(__file__)), ".env")
env_file = os.path.join(os.path.dirname(os.path.dirname(__file__)), "env")
if os.path.exists(dot_env_file):
    load_dotenv(dot_env_file)
elif os.path.exists(env_file):
    load_dotenv(env_file)
else:
    load_dotenv()


@dataclass
class Settings:
    # Kite API Credentials
    api_key: str = os.getenv("KITE_API_KEY", "")
    api_secret: str = os.getenv("KITE_API_SECRET", "")
    access_token: str = os.getenv("KITE_ACCESS_TOKEN", "")

    # Trading Execution Mode: Default is LIVE as requested
    trading_mode: str = os.getenv("TRADING_MODE", "LIVE").upper()

    # Target Instrument
    exchange: str = os.getenv("DEFAULT_EXCHANGE", "NSE").upper()
    trading_symbol: str = os.getenv("DEFAULT_TRADING_SYMBOL", "TCS").upper()
    instrument_token_str: str = os.getenv("INSTRUMENT_TOKEN", "")

    # Timeframe & Historical Lookback
    candle_interval: str = os.getenv("CANDLE_INTERVAL", "5minute")
    lookback_days: int = int(os.getenv("LOOKBACK_DAYS", "5"))

    # Order Management
    order_quantity: int = int(os.getenv("ORDER_QUANTITY", "1"))
    order_product: str = os.getenv("ORDER_PRODUCT", "MIS").upper()
    order_variety: str = os.getenv("ORDER_VARIETY", "regular").lower()

    # Engine Loop
    poll_interval_seconds: int = int(os.getenv("POLL_INTERVAL_SECONDS", "30"))

    # Limit Drop Strategy Configuration
    # Drop Limit Type: 'PERCENT' (e.g., 1.5%), 'POINTS' (e.g., 20 pts), or 'PRICE' (e.g., 3800)
    drop_limit_type: str = os.getenv("DROP_LIMIT_TYPE", "PERCENT").upper()
    drop_limit_value: float = float(os.getenv("DROP_LIMIT_VALUE", "1.0"))
    trailing_stop: bool = os.getenv("TRAILING_STOP", "true").lower() in ("true", "1", "yes")
    auto_buy_on_start: bool = os.getenv("AUTO_BUY_ON_START", "true").lower() in ("true", "1", "yes")

    @property
    def instrument_token(self) -> int:
        try:
            return int(self.instrument_token_str)
        except (ValueError, TypeError):
            return 0

    @property
    def is_paper_trading(self) -> bool:
        return self.trading_mode == "PAPER"

    def validate(self) -> None:
        """Validates critical settings."""
        if not self.api_key or self.api_key == "your_api_key_here":
            raise ValueError(
                "KITE_API_KEY is not configured! Please update your .env file with a valid API Key."
            )
        if not self.access_token or self.access_token == "your_access_token_here":
            raise ValueError(
                "KITE_ACCESS_TOKEN is not configured! Please obtain an access token and update your .env file, "
                "or run `python scripts/generate_token.py`."
            )
        if self.order_quantity <= 0:
            raise ValueError("ORDER_QUANTITY must be greater than 0.")
        if self.drop_limit_value <= 0:
            raise ValueError("DROP_LIMIT_VALUE must be greater than 0.")


settings = Settings()
