import os
import unittest
from unittest.mock import MagicMock
from datetime import datetime
import pandas as pd

from core.data_fetcher import DataFetcher
from core.order_manager import OrderManager
from strategies.limit_drop_strategy import LimitDropStrategy
from main import add_target, manual_exit_target, run_cycle


class TestMultiStockEngine(unittest.TestCase):
    def setUp(self):
        self.mock_kite = MagicMock()
        self.mock_kite.TRANSACTION_TYPE_BUY = "BUY"
        self.mock_kite.TRANSACTION_TYPE_SELL = "SELL"
        self.mock_kite.PRODUCT_MIS = "MIS"
        self.mock_kite.ORDER_TYPE_MARKET = "MARKET"
        self.mock_kite.VARIETY_REGULAR = "regular"

        self.mock_kite.instruments.return_value = [
            {"tradingsymbol": "INFY", "instrument_token": 408065},
            {"tradingsymbol": "TCS", "instrument_token": 43789},
            {"tradingsymbol": "TATAMOTORS", "instrument_token": 884737},
        ]
        self.mock_kite.positions.return_value = {"net": []}

        self.test_state_file = os.path.join(os.path.dirname(__file__), "test_multi_stock_state.json")
        if os.path.exists(self.test_state_file):
            os.remove(self.test_state_file)

        self.fetcher = DataFetcher(kite=self.mock_kite)
        self.order_manager = OrderManager(kite=self.mock_kite, is_paper=True, state_file=self.test_state_file)
        self.active_targets = {}

    def tearDown(self):
        if os.path.exists(self.test_state_file):
            os.remove(self.test_state_file)

    def test_dynamic_add_target(self):
        """Tests dynamically adding stocks to active_targets on the fly."""
        ok = add_target(
            symbol="INFY",
            exchange="NSE",
            qty=10,
            drop_limit=1.5,
            drop_type="PERCENT",
            trailing=True,
            data_fetcher=self.fetcher,
            order_manager=self.order_manager,
            active_targets=self.active_targets,
        )
        self.assertTrue(ok)
        self.assertIn("INFY", self.active_targets)
        self.assertEqual(self.active_targets["INFY"]["token"], 408065)
        self.assertEqual(self.active_targets["INFY"]["qty"], 10)

        # Add second stock dynamically
        ok2 = add_target(
            symbol="TCS",
            exchange="NSE",
            qty=5,
            drop_limit=20.0,
            drop_type="POINTS",
            trailing=True,
            data_fetcher=self.fetcher,
            order_manager=self.order_manager,
            active_targets=self.active_targets,
        )
        self.assertTrue(ok2)
        self.assertIn("TCS", self.active_targets)
        self.assertEqual(len(self.active_targets), 2)

    def test_multi_stock_independent_cycles(self):
        """Tests that two parallel stocks evaluate and trade independently."""
        add_target("INFY", "NSE", 10, 1.0, "PERCENT", True, self.fetcher, self.order_manager, self.active_targets)
        add_target("TCS", "NSE", 5, 2.0, "PERCENT", True, self.fetcher, self.order_manager, self.active_targets)

        # INFY candle @ 1500
        self.mock_kite.historical_data.return_value = [{
            "date": datetime(2026, 10, 2, 9, 15),
            "open": 1490.0, "high": 1510.0, "low": 1485.0, "close": 1500.0, "volume": 10000,
        }]

        run_cycle(
            symbol="INFY",
            exchange="NSE",
            instrument_token=408065,
            data_fetcher=self.fetcher,
            order_manager=self.order_manager,
            strategy=self.active_targets["INFY"]["strategy"],
            quantity=10,
        )
        self.assertEqual(self.order_manager.get_position("INFY"), 10)
        self.assertEqual(self.order_manager.get_position("TCS"), 0)

        # TCS candle @ 3800
        self.mock_kite.historical_data.return_value = [{
            "date": datetime(2026, 10, 2, 9, 15),
            "open": 3790.0, "high": 3810.0, "low": 3780.0, "close": 3800.0, "volume": 15000,
        }]

        run_cycle(
            symbol="TCS",
            exchange="NSE",
            instrument_token=43789,
            data_fetcher=self.fetcher,
            order_manager=self.order_manager,
            strategy=self.active_targets["TCS"]["strategy"],
            quantity=5,
        )
        self.assertEqual(self.order_manager.get_position("TCS"), 5)
        # INFY should still be 10, unaffected by TCS
        self.assertEqual(self.order_manager.get_position("INFY"), 10)

    def test_manual_exit_flattens_position(self):
        """Tests manual exit command (exit SYMBOL) flattens that specific stock."""
        add_target("INFY", "NSE", 10, 1.0, "PERCENT", True, self.fetcher, self.order_manager, self.active_targets)
        self.order_manager.place_order("INFY", "NSE", "BUY", 10, 1500.0)
        self.assertEqual(self.order_manager.get_position("INFY"), 10)

        # Execute manual exit
        ok = manual_exit_target("INFY", self.order_manager, self.active_targets)
        self.assertTrue(ok)
        self.assertEqual(self.order_manager.get_position("INFY"), 0)


if __name__ == "__main__":
    unittest.main()
