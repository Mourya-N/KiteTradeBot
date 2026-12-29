import unittest
from datetime import datetime, timedelta
import pandas as pd

from strategies.limit_drop_strategy import LimitDropStrategy


def make_candle_df(candles_data):
    """Helper to create candle DataFrame from list of (open, high, low, close) tuples."""
    base_time = datetime(2026, 10, 2, 9, 15)
    rows = []
    for i, (o, h, l, c) in enumerate(candles_data):
        rows.append({
            "date": base_time + timedelta(minutes=5 * i),
            "open": float(o),
            "high": float(h),
            "low": float(l),
            "close": float(c),
            "volume": 10000,
        })
    return pd.DataFrame(rows)


class TestLimitDropStrategy(unittest.TestCase):
    def test_auto_buy_on_first_candle(self):
        strat = LimitDropStrategy(drop_limit_type="PERCENT", drop_limit_value=1.0, auto_buy_on_start=True)
        df = make_candle_df([(100, 105, 99, 102)])
        signal, metrics = strat.evaluate(df)

        self.assertEqual(signal, 1, "Should emit BUY signal on first candle when not holding")
        self.assertTrue(strat.is_holding)
        self.assertEqual(strat.entry_price, 102.0)
        # 1% drop below 102 = 100.98
        self.assertAlmostEqual(strat.current_stop_limit, 100.98, places=2)

    def test_hold_when_price_above_limit(self):
        strat = LimitDropStrategy(drop_limit_type="PERCENT", drop_limit_value=1.0)
        # Simulate already entered at 100
        strat.sync_position_state(position=1, avg_entry_price=100.0)

        # Candle stays at 101 (above 99 stop limit)
        df = make_candle_df([(100, 102, 100, 101)])
        signal, metrics = strat.evaluate(df)

        self.assertEqual(signal, 0, "Should emit HOLD signal when price remains above stop limit")
        self.assertTrue(strat.is_holding)

    def test_sell_when_close_drops_below_limit(self):
        strat = LimitDropStrategy(drop_limit_type="PERCENT", drop_limit_value=2.0)
        strat.sync_position_state(position=1, avg_entry_price=100.0)
        # Stop limit = 100 * 0.98 = 98.0

        # Candle drops to 97.5 (below 98.0)
        df = make_candle_df([(99, 99, 97, 97.5)])
        signal, metrics = strat.evaluate(df)

        self.assertEqual(signal, -1, "Should emit SELL signal when close drops below stop limit")
        self.assertFalse(strat.is_holding)
        self.assertTrue(strat.trade_completed)

    def test_sell_when_candle_low_drops_below_limit(self):
        strat = LimitDropStrategy(drop_limit_type="POINTS", drop_limit_value=5.0, check_candle_low=True)
        strat.sync_position_state(position=1, avg_entry_price=500.0)
        # Stop limit = 500 - 5 = 495.0

        # Candle low breaches 495 (even if close rebounded to 496)
        df = make_candle_df([(498, 499, 493.5, 496.0)])
        signal, metrics = strat.evaluate(df)

        self.assertEqual(signal, -1, "Should emit SELL signal when candle low breaches stop limit")

    def test_trailing_stop_raises_limit_on_higher_high(self):
        strat = LimitDropStrategy(drop_limit_type="POINTS", drop_limit_value=10.0, trailing=True)
        strat.sync_position_state(position=1, avg_entry_price=1000.0)
        # Initial stop limit = 1000 - 10 = 990.0
        self.assertEqual(strat.current_stop_limit, 990.0)

        # Candle rallies to 1050
        df = make_candle_df([(1010, 1055, 1010, 1050)])
        signal, metrics = strat.evaluate(df)

        self.assertEqual(signal, 0)
        # New stop limit should trail to: 1050 - 10 = 1040.0
        self.assertGreaterEqual(strat.current_stop_limit, 1040.0)

        # Next candle drops to 1035 (which is below the trailed 1040 stop limit)
        df2 = make_candle_df([(1045, 1048, 1032, 1035)])
        signal2, metrics2 = strat.evaluate(df2)
        self.assertEqual(signal2, -1, "Should trigger SELL when price falls below trailed stop limit")

    def test_exact_price_limit_type(self):
        strat = LimitDropStrategy(drop_limit_type="PRICE", drop_limit_value=3500.0)
        strat.sync_position_state(position=1, avg_entry_price=3600.0)

        # Above 3500 -> HOLD
        df = make_candle_df([(3580, 3610, 3550, 3560)])
        signal, _ = strat.evaluate(df)
        self.assertEqual(signal, 0)

        # Below 3500 -> SELL
        df2 = make_candle_df([(3520, 3530, 3480, 3490)])
        signal2, _ = strat.evaluate(df2)
        self.assertEqual(signal2, -1)


if __name__ == "__main__":
    unittest.main()
