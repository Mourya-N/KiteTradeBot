from typing import Dict, Any, Tuple, Optional
import pandas as pd
from strategies.base_strategy import BaseStrategy
from utils.logger import setup_logger

logger = setup_logger("limit_drop_strategy")


class LimitDropStrategy(BaseStrategy):
    """Strategy that buys a given stock and sells when the candle drops below a specified limit.

    Supports:
      - PERCENT drop: e.g. 1.0% drop below entry or peak price
      - POINTS drop: e.g. ₹25.0 drop below entry or peak price
      - PRICE floor: e.g. exact price limit like ₹3800.00
      - Trailing Stop: raises the stop limit as candle price reaches higher highs
    """

    def __init__(
        self,
        name: str = "LimitDropStrategy",
        drop_limit_type: str = "PERCENT",
        drop_limit_value: float = 1.0,
        trailing: bool = True,
        auto_buy_on_start: bool = True,
        check_candle_low: bool = False,
    ):
        super().__init__(name=name)
        self.drop_limit_type = drop_limit_type.upper()
        self.drop_limit_value = float(drop_limit_value)
        self.trailing = trailing
        self.auto_buy_on_start = auto_buy_on_start
        self.check_candle_low = check_candle_low

        # State tracking
        self.is_holding: bool = False
        self.entry_price: float = 0.0
        self.highest_price: float = 0.0
        self.current_stop_limit: float = 0.0
        self.trade_completed: bool = False

    def sync_position_state(
        self,
        position: int,
        avg_entry_price: float,
        highest_price: float = 0.0,
        stop_limit_price: float = 0.0,
    ) -> None:
        """Syncs strategy state with active portfolio position."""
        self.is_holding = position > 0
        self.entry_price = avg_entry_price
        self.highest_price = max(highest_price, avg_entry_price)
        if stop_limit_price > 0:
            self.current_stop_limit = stop_limit_price
        elif self.is_holding and self.entry_price > 0:
            self._update_stop_limit(self.entry_price)

    def _calculate_stop_limit(self, reference_price: float) -> float:
        """Computes the stop limit price based on reference price and drop limit configuration."""
        if self.drop_limit_type == "PERCENT":
            return reference_price * (1.0 - (self.drop_limit_value / 100.0))
        elif self.drop_limit_type == "POINTS":
            return reference_price - self.drop_limit_value
        elif self.drop_limit_type == "PRICE":
            return self.drop_limit_value
        else:
            # Fallback to 1% drop
            return reference_price * 0.99

    def _update_stop_limit(self, current_price: float) -> None:
        """Updates highest price and recalculates stop limit."""
        if current_price > self.highest_price or self.highest_price == 0:
            self.highest_price = current_price

        ref_price = self.highest_price if self.trailing else self.entry_price
        new_limit = self._calculate_stop_limit(ref_price)

        if self.trailing:
            self.current_stop_limit = max(self.current_stop_limit, new_limit)
        else:
            self.current_stop_limit = new_limit

    def calculate_indicators(self, df: pd.DataFrame) -> pd.DataFrame:
        """Calculates indicators on candle data (moving averages, rolling high/low)."""
        df["fast_ema"] = df["close"].ewm(span=9, adjust=False).mean()
        df["slow_ema"] = df["close"].ewm(span=21, adjust=False).mean()
        df["rolling_high"] = df["high"].rolling(window=10, min_periods=1).max()
        df["rolling_low"] = df["low"].rolling(window=10, min_periods=1).min()
        return df

    def generate_signals(self, df: pd.DataFrame) -> pd.DataFrame:
        """Generates trading signals: 1 for BUY, -1 for SELL, 0 for HOLD."""
        df["signal"] = 0
        if df.empty:
            return df

        latest = df.iloc[-1]
        latest_close = float(latest["close"])
        latest_low = float(latest.get("low", latest_close))

        # Case 1: Not holding anything -> Trigger Initial BUY if auto_buy_on_start is enabled
        if not self.is_holding:
            if self.auto_buy_on_start and not self.trade_completed:
                logger.info(
                    f"🟢 [ENTRY SIGNAL] No active position. Initiating BUY order at ₹{latest_close:.2f}."
                )
                df.iloc[-1, df.columns.get_loc("signal")] = 1
                self.is_holding = True
                self.entry_price = latest_close
                self.highest_price = latest_close
                self._update_stop_limit(latest_close)
            return df

        # Case 2: Currently holding position -> Monitor candle price vs stop limit
        active_stop_limit = self.current_stop_limit

        # Check if candle dropped below active stop limit
        breached = (latest_close < active_stop_limit) or (self.check_candle_low and latest_low < active_stop_limit)

        if breached:
            logger.warning(
                f"🚨 [LIMIT DROP TRIGGERED] Candle dropped below limit! "
                f"Close: ₹{latest_close:.2f} (Low: ₹{latest_low:.2f}) < Stop Limit: ₹{active_stop_limit:.2f}. "
                f"Triggering SELL order!"
            )
            df.iloc[-1, df.columns.get_loc("signal")] = -1
            self.is_holding = False
            self.trade_completed = True
        else:
            # Price held above limit; now update trailing stop limit if price reached a higher level
            self._update_stop_limit(latest_close)
            buffer_amt = latest_close - self.current_stop_limit
            buffer_pct = (buffer_amt / latest_close) * 100.0 if latest_close > 0 else 0.0
            logger.info(
                f"🛡️ [HOLDING] Close: ₹{latest_close:.2f} | Peak: ₹{self.highest_price:.2f} | "
                f"Stop Limit: ₹{self.current_stop_limit:.2f} (Safety Buffer: ₹{buffer_amt:+.2f} / {buffer_pct:+.2f}%)"
            )

        return df

    def evaluate(self, df: pd.DataFrame) -> Tuple[int, Dict[str, Any]]:
        """Processes the candles and returns signal and detailed metrics."""
        if df.empty or len(df) < 1:
            return 0, {}

        df_indicators = self.calculate_indicators(df.copy())
        df_signals = self.generate_signals(df_indicators)

        latest_row = df_signals.iloc[-1]
        signal = int(latest_row.get("signal", 0))

        metrics = latest_row.to_dict()
        metrics["entry_price"] = self.entry_price
        metrics["highest_price"] = self.highest_price
        metrics["stop_limit_price"] = self.current_stop_limit
        metrics["is_holding"] = self.is_holding
        metrics["drop_limit_type"] = self.drop_limit_type
        metrics["drop_limit_value"] = self.drop_limit_value
        metrics["trailing"] = self.trailing

        return signal, metrics
