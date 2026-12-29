import pandas as pd
from strategies.base_strategy import BaseStrategy
from utils.logger import setup_logger

logger = setup_logger("custom_strategy")


class CustomStrategy(BaseStrategy):
    """Client's Strategy implementation.

    This class is configured so the client can plug in their exact indicator
    formulas and signal conditions.
    """

    def __init__(
        self,
        name: str = "ClientCustomStrategy",
        fast_span: int = 9,
        slow_span: int = 21,
    ):
        super().__init__(name=name)
        self.fast_span = fast_span
        self.slow_span = slow_span

    def calculate_indicators(self, df: pd.DataFrame) -> pd.DataFrame:
        """Calculates indicators based on client specifications.

        Modify or add any indicators here (EMA, VWAP, RSI, custom columns).
        """
        # --- 1. Exponential Moving Averages (from sample snippet) ---
        df["fast_ema"] = df["close"].ewm(span=self.fast_span, adjust=False).mean()
        df["slow_ema"] = df["close"].ewm(span=self.slow_span, adjust=False).mean()

        # Alias matching client sample draft names if desired:
        df["trading_view7"] = df["fast_ema"]
        df["up_down"] = df["slow_ema"]

        # --- 2. Volume & Volatility Indicators ---
        df["volume_ma20"] = df["volume"].rolling(window=20).mean()

        # --- 3. Client Custom Indicator Placeholders ---
        # The client snippet referenced custom variables (e.g., 'Recall', 'upbuy', 'lowhold')
        # If the client provides specific math, drop it here:
        # Example:
        # df['recall'] = df['volume'].rolling(window=5).mean()
        # df['upbuy'] = df['close'] - df['fast_ema']
        # df['lowhold'] = df['close'] - df['slow_ema']

        return df

    def generate_signals(self, df: pd.DataFrame) -> pd.DataFrame:
        """Generates trading signals on the candle dataframe.

        1: BUY signal
        -1: SELL signal
        0: HOLD / NEUTRAL
        """
        df["signal"] = 0

        # =====================================================================
        # CLIENT SIGNAL LOGIC:
        # Drop the client's exact rules below.
        # By default, we provide a clean Crossover + Trend Confirmation logic:
        # =====================================================================

        # Bullish condition: Fast EMA crosses or is above Slow EMA and Close is above Fast EMA
        buy_condition = (
            (df["fast_ema"] > df["slow_ema"]) &
            (df["fast_ema"].shift(1) <= df["slow_ema"].shift(1))
        )

        # Bearish condition: Fast EMA crosses below Slow EMA
        sell_condition = (
            (df["fast_ema"] < df["slow_ema"]) &
            (df["fast_ema"].shift(1) >= df["slow_ema"].shift(1))
        )

        # Apply signals
        df.loc[buy_condition, "signal"] = 1
        df.loc[sell_condition, "signal"] = -1

        # ---------------------------------------------------------------------
        # NOTE FOR CLIENT:
        # To use your exact conditions from the sample draft, uncomment and adapt:
        #
        # df.loc[df['recall'] > df['volume'], 'signal'] = 1
        # df.loc[df['upbuy'] < df['lowhold'], 'signal'] = -1
        # ---------------------------------------------------------------------

        return df
