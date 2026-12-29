import json
import os
import tempfile
import unittest
from datetime import datetime, time as dtime
from unittest.mock import MagicMock, patch
import pandas as pd
import pytz
from kiteconnect.exceptions import PermissionException, TokenException, KiteException, NetworkException

from core.data_fetcher import DataFetcher
from core.order_manager import OrderManager
from strategies.limit_drop_strategy import LimitDropStrategy
from utils.resilience import RateLimiter, retry_with_backoff, is_market_open
from config.settings import Settings

IST = pytz.timezone("Asia/Kolkata")


class TestEdgeAndCornerCases(unittest.TestCase):
    """Exhaustive test suite covering corner cases, edge cases, and failure modes."""

    def setUp(self):
        self.mock_kite = MagicMock()
        self.mock_kite.TRANSACTION_TYPE_BUY = "BUY"
        self.mock_kite.TRANSACTION_TYPE_SELL = "SELL"
        self.mock_kite.PRODUCT_MIS = "MIS"
        self.mock_kite.ORDER_TYPE_MARKET = "MARKET"
        self.mock_kite.ORDER_TYPE_LIMIT = "LIMIT"
        self.mock_kite.VARIETY_REGULAR = "regular"

        self.temp_dir = tempfile.mkdtemp()
        self.temp_state_file = os.path.join(self.temp_dir, "edge_state.json")

    def tearDown(self):
        if os.path.exists(self.temp_state_file):
            os.remove(self.temp_state_file)
        if os.path.exists(self.temp_dir):
            try:
                os.rmdir(self.temp_dir)
            except OSError:
                pass

    # =========================================================================
    # 1. Edge Case: Free API Tier & Permission Exceptions
    # =========================================================================
    def test_free_api_permission_exception_in_historical_data(self):
        """When client uses Free API, kite.historical_data raises PermissionException.

        The system must catch KiteException without looping retries.
        """
        self.mock_kite.historical_data.side_effect = PermissionException(
            "Insufficient permission for that call"
        )
        fetcher = DataFetcher(kite=self.mock_kite)

        with self.assertRaises(KiteException):
            fetcher.fetch_historical_data(instrument_token=408065, interval="5minute")

        # Because it's a KiteException (not NetworkException), it should fail fast on attempt 1
        self.assertEqual(self.mock_kite.historical_data.call_count, 1)

    def test_empty_historical_data_records_returns_empty_dataframe(self):
        """Broker returns empty list (e.g. before trading starts or zero volume)."""
        self.mock_kite.historical_data.return_value = []
        fetcher = DataFetcher(kite=self.mock_kite)

        df = fetcher.fetch_historical_data(instrument_token=408065, interval="5minute")
        self.assertTrue(df.empty)
        self.assertIsInstance(df, pd.DataFrame)

    # =========================================================================
    # 2. Edge Case: Market Hours Precision (Exact Boundaries & 8:59 AM)
    # =========================================================================
    def test_market_time_at_8_59_am_is_pre_open(self):
        """At 8:59:00 AM IST, market is strictly PRE-OPEN and not open."""
        dt_859 = datetime(2026, 10, 5, 8, 59, 0, tzinfo=IST)
        is_open, msg = is_market_open(dt_859)
        self.assertFalse(is_open)
        self.assertIn("PRE-OPEN", msg)
        self.assertIn("08:59:00", msg)

    def test_market_time_at_exact_9_15_am_is_open(self):
        """At 09:15:00 AM IST on a weekday, market transitions to OPEN."""
        dt_915 = datetime(2026, 10, 5, 9, 15, 0, tzinfo=IST)
        is_open, msg = is_market_open(dt_915)
        self.assertTrue(is_open)
        self.assertIn("OPEN", msg)

    def test_market_time_at_exact_15_30_pm_is_open_boundary(self):
        """At 15:30:00 PM IST, market is still open at the boundary."""
        dt_1530 = datetime(2026, 10, 5, 15, 30, 0, tzinfo=IST)
        is_open, msg = is_market_open(dt_1530)
        self.assertTrue(is_open)

    def test_market_time_at_15_30_01_is_closed(self):
        """At 15:30:01 PM IST, market is strictly CLOSED."""
        dt_153001 = datetime(2026, 10, 5, 15, 30, 1, tzinfo=IST)
        is_open, msg = is_market_open(dt_153001)
        self.assertFalse(is_open)
        self.assertIn("CLOSED", msg)

    # =========================================================================
    # 3. Edge Case: Stock Lookup Case Sensitivity & Whitespace & Non-existent
    # =========================================================================
    def test_symbol_lookup_case_insensitivity_and_whitespace(self):
        """Symbols with lowercase, uppercase, and leading/trailing whitespace must resolve."""
        self.mock_kite.instruments.return_value = [
            {"tradingsymbol": "INFY", "instrument_token": 408065},
            {"tradingsymbol": "TCS", "instrument_token": 43789},
        ]
        fetcher = DataFetcher(kite=self.mock_kite)
        fetcher.cache_dir = self.temp_dir

        token1 = fetcher.get_instrument_token("  infy  ", exchange="nse")
        self.assertEqual(token1, 408065)

        token2 = fetcher.get_instrument_token("TCS\t", exchange="NSE ")
        self.assertEqual(token2, 43789)

    def test_symbol_lookup_nonexistent_returns_none(self):
        """A symbol that doesn't exist returns None cleanly without throwing unhandled exceptions."""
        self.mock_kite.instruments.return_value = [
            {"tradingsymbol": "INFY", "instrument_token": 408065},
        ]
        fetcher = DataFetcher(kite=self.mock_kite)
        fetcher.cache_dir = self.temp_dir

        token = fetcher.get_instrument_token("FAKE_SECURITY_XYZ", exchange="NSE")
        self.assertIsNone(token)

    # =========================================================================
    # 4. Edge Case: Corrupted State File Recovery
    # =========================================================================
    def test_order_manager_recovers_from_corrupted_json_state_file(self):
        """If live_state.json contains invalid/corrupt JSON, OrderManager must not crash."""
        with open(self.temp_state_file, "w") as f:
            f.write("{corrupted json content")

        om = OrderManager(kite=self.mock_kite, is_paper=True)
        om.state_file = self.temp_state_file
        om._load_state()

        self.assertEqual(om.position, 0)
        self.assertEqual(om.avg_entry_price, 0.0)

    def test_order_manager_recovers_from_empty_state_file(self):
        """If state file is 0 bytes, OrderManager handles cleanly."""
        with open(self.temp_state_file, "w") as f:
            f.write("")

        om = OrderManager(kite=self.mock_kite, is_paper=True)
        om.state_file = self.temp_state_file
        om._load_state()

        self.assertEqual(om.position, 0)

    # =========================================================================
    # 5. Edge Case: Broker Order Status - Partial Info, Empty History, Fallbacks
    # =========================================================================
    def test_live_order_empty_order_history_fallback(self):
        """If broker order_history returns empty list, order status falls back to SUBMITTED."""
        self.mock_kite.place_order.return_value = "ORDER-FALLBACK-1"
        self.mock_kite.order_history.return_value = []

        om = OrderManager(kite=self.mock_kite, is_paper=False)
        om.state_file = self.temp_state_file

        record = om.place_order(
            symbol="INFY",
            exchange="NSE",
            transaction_type="BUY",
            quantity=5,
            price=1500.0,
        )

        self.assertEqual(record["status"], "SUBMITTED")
        self.assertEqual(om.position, 5)
        self.assertEqual(om.avg_entry_price, 1500.0)

    def test_live_order_history_exception_handled_gracefully(self):
        """If order_history raises an API glitch, the placed order is not lost."""
        self.mock_kite.place_order.return_value = "ORDER-EXCEPTION-1"
        self.mock_kite.order_history.side_effect = KiteException("Temporary timeout fetching history")

        om = OrderManager(kite=self.mock_kite, is_paper=False)
        om.state_file = self.temp_state_file

        record = om.place_order(
            symbol="INFY",
            exchange="NSE",
            transaction_type="BUY",
            quantity=2,
            price=1400.0,
        )

        self.assertEqual(record["order_id"], "ORDER-EXCEPTION-1")
        self.assertEqual(om.position, 2)

    # =========================================================================
    # 6. Edge Case: Strategy Edge Cases (Empty DF, Zero Prices, No Re-entry)
    # =========================================================================
    def test_strategy_evaluate_empty_dataframe(self):
        """Passing empty DataFrame returns signal 0 and empty metrics."""
        strat = LimitDropStrategy()
        signal, metrics = strat.evaluate(pd.DataFrame())
        self.assertEqual(signal, 0)
        self.assertEqual(metrics, {})

    def test_strategy_does_not_rebuy_after_drop_exit(self):
        """After selling on candle drop limit breach, strategy must NOT immediately rebuy on next candle."""
        strat = LimitDropStrategy(drop_limit_type="PERCENT", drop_limit_value=1.0, auto_buy_on_start=True)

        # 1. First candle triggers BUY
        df1 = pd.DataFrame([{
            "date": datetime(2026, 10, 2, 9, 15),
            "open": 100.0,
            "high": 102.0,
            "low": 99.0,
            "close": 100.0,
        }])
        sig1, _ = strat.evaluate(df1)
        self.assertEqual(sig1, 1)
        self.assertTrue(strat.is_holding)

        # 2. Candle drops to 98.0 (breaching 1% stop limit of 99.0) -> SELL
        df2 = pd.DataFrame([{
            "date": datetime(2026, 10, 2, 9, 20),
            "open": 100.0,
            "high": 100.0,
            "low": 97.0,
            "close": 98.0,
        }])
        sig2, _ = strat.evaluate(df2)
        self.assertEqual(sig2, -1)
        self.assertFalse(strat.is_holding)
        self.assertTrue(strat.trade_completed)

        # 3. Third candle arrives -> MUST BE 0 (HOLD/FLAT), NOT REBUY!
        df3 = pd.DataFrame([{
            "date": datetime(2026, 10, 2, 9, 25),
            "open": 98.0,
            "high": 99.0,
            "low": 97.5,
            "close": 98.5,
        }])
        sig3, _ = strat.evaluate(df3)
        self.assertEqual(sig3, 0, "Strategy must NOT re-enter immediately after stop loss exit")

    def test_strategy_zero_price_candle_does_not_raise_zero_division(self):
        """Zero close price must not cause ZeroDivisionError in buffer percentage calculation."""
        strat = LimitDropStrategy()
        strat.sync_position_state(position=1, avg_entry_price=100.0, stop_limit_price=95.0)

        df_zero = pd.DataFrame([{
            "date": datetime(2026, 10, 2, 9, 15),
            "open": 0.0,
            "high": 0.0,
            "low": 0.0,
            "close": 0.0,
        }])
        # Close 0.0 is < 95.0, should trigger SELL without ZeroDivisionError
        signal, _ = strat.evaluate(df_zero)
        self.assertEqual(signal, -1)

    # =========================================================================
    # 7. Edge Case: RateLimiter & Backoff Resilience
    # =========================================================================
    def test_rate_limiter_strict_max_calls_enforced(self):
        """3 calls per second must throttle any 4th call."""
        limiter = RateLimiter(max_calls=3, period_seconds=0.3)
        for _ in range(3):
            limiter.wait()
        start = datetime.now()
        limiter.wait()  # 4th call throttles
        elapsed = (datetime.now() - start).total_seconds()
        self.assertGreaterEqual(elapsed, 0.1)

    def test_retry_network_exception_then_succeed(self):
        """Transient NetworkException is retried properly."""
        calls = 0

        @retry_with_backoff(retries=3, initial_delay=0.01, backoff_factor=1.2)
        def network_call():
            nonlocal calls
            calls += 1
            if calls < 2:
                raise NetworkException("DNS failure")
            return "OK"

        self.assertEqual(network_call(), "OK")
        self.assertEqual(calls, 2)


if __name__ == "__main__":
    unittest.main()
