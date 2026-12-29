"""Offline Strategy Tester & Demonstration Script.

Allows testing indicators and signal generation on simulated market data
without requiring live Zerodha credentials.
"""

import sys
import os
from datetime import datetime, timedelta
import numpy as np
import pandas as pd

# Add project root to sys.path
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

from strategies.custom_strategy import CustomStrategy
from core.order_manager import OrderManager


def generate_mock_candle_data(num_candles: int = 100, base_price: float = 3800.0) -> pd.DataFrame:
    """Generates synthetic 5-minute candle data for testing."""
    np.random.seed(42)
    now = datetime.now()
    dates = [now - timedelta(minutes=5 * (num_candles - i)) for i in range(num_candles)]

    # Generate random walk prices
    returns = np.random.normal(loc=0.0002, scale=0.002, size=num_candles)
    price_series = base_price * np.cumprod(1 + returns)

    records = []
    for i in range(num_candles):
        close_p = price_series[i]
        high_p = close_p * (1 + abs(np.random.normal(0, 0.0015)))
        low_p = close_p * (1 - abs(np.random.normal(0, 0.0015)))
        open_p = (high_p + low_p) / 2
        volume = int(np.random.uniform(5000, 25000))

        records.append({
            "date": dates[i],
            "open": round(open_p, 2),
            "high": round(high_p, 2),
            "low": round(low_p, 2),
            "close": round(close_p, 2),
            "volume": volume,
        })

    return pd.DataFrame(records)


def main():
    print("=" * 70)
    print("  🧪 Offline Strategy Simulation & Signal Test")
    print("=" * 70)

    # 1. Generate sample market data
    df = generate_mock_candle_data(num_candles=60, base_price=3850.0)
    print(f"Generated {len(df)} sample 5-minute candles (Simulating TCS/NSE).")

    # 2. Instantiate Strategy
    strategy = CustomStrategy(fast_span=9, slow_span=21)
    df_indicators = strategy.calculate_indicators(df)
    df_signals = strategy.generate_signals(df_indicators)

    # 3. Simulate Paper Trades on these signals
    order_manager = OrderManager(is_paper=True)

    print("\nSimulating trade triggers across candle series:")
    print("-" * 70)
    for idx, row in df_signals.iterrows():
        signal = row["signal"]
        close_p = row["close"]
        candle_date = row["date"].strftime("%Y-%m-%d %H:%M")

        if signal == 1 and order_manager.position <= 0:
            qty = 1 if order_manager.position == 0 else 2
            order_manager.place_order(
                symbol="TCS",
                exchange="NSE",
                transaction_type="BUY",
                quantity=qty,
                price=close_p,
            )
        elif signal == -1 and order_manager.position >= 0:
            qty = 1 if order_manager.position == 0 else 2
            order_manager.place_order(
                symbol="TCS",
                exchange="NSE",
                transaction_type="SELL",
                quantity=qty,
                price=close_p,
            )

    print("-" * 70)
    latest_signal, metrics = strategy.evaluate(df)
    print(f"\n✅ Strategy Latest Candle Evaluation:")
    print(f"   Date: {metrics['date']}")
    print(f"   Close: ₹{metrics['close']}")
    print(f"   Fast EMA (9): ₹{metrics.get('fast_ema', 0.0):.2f}")
    print(f"   Slow EMA (21): ₹{metrics.get('slow_ema', 0.0):.2f}")
    print(f"   Signal: {latest_signal} ({'BUY' if latest_signal == 1 else 'SELL' if latest_signal == -1 else 'HOLD'})")
    print(f"\n📊 Total Simulated Trades: {len(order_manager.trades_history)}")
    print(f"💰 Realized P&L: ₹{order_manager.realized_pnl:+.2f}")
    print("=" * 70)


if __name__ == "__main__":
    main()
