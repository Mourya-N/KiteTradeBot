from abc import ABC, abstractmethod
from typing import Dict, Any, Tuple
import pandas as pd


class BaseStrategy(ABC):
    """Abstract base class for all algorithmic trading strategies."""

    def __init__(self, name: str = "BaseStrategy"):
        self.name = name

    @abstractmethod
    def calculate_indicators(self, df: pd.DataFrame) -> pd.DataFrame:
        """Computes technical indicators and attaches them as columns to the DataFrame.

        Args:
            df: pd.DataFrame with OHLCV data ('open', 'high', 'low', 'close', 'volume').

        Returns:
            pd.DataFrame with added indicator columns.
        """
        pass

    @abstractmethod
    def generate_signals(self, df: pd.DataFrame) -> pd.DataFrame:
        """Generates trading signals: 1 for BUY, -1 for SELL, 0 for HOLD.

        Args:
            df: pd.DataFrame with indicators computed.

        Returns:
            pd.DataFrame with a 'signal' column.
        """
        pass

    def evaluate(self, df: pd.DataFrame) -> Tuple[int, Dict[str, Any]]:
        """Processes the candles, generates signals, and returns the latest signal and metrics.

        Returns:
            Tuple of:
                - latest_signal: int (1: BUY, -1: SELL, 0: HOLD)
                - latest_metrics: dict containing latest candle values and indicator readings
        """
        if df.empty or len(df) < 2:
            return 0, {}

        df_indicators = self.calculate_indicators(df.copy())
        df_signals = self.generate_signals(df_indicators)

        latest_row = df_signals.iloc[-1]
        signal = int(latest_row.get("signal", 0))

        # Convert latest row to a clean dict for logging/inspection
        metrics = latest_row.to_dict()
        return signal, metrics
