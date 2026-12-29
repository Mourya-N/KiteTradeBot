import os
import unittest
from unittest.mock import MagicMock
from datetime import datetime, timedelta
import pandas as pd

from core.data_fetcher import DataFetcher
from core.order_manager import OrderManager
from strategies.limit_drop_strategy import LimitDropStrategy


class TestTradingIntegration(unittest.TestCase):
    def setUp(self):
        self.mock_kite = MagicMock()
        self.mock_kite.TRANSACTION_TYPE_BUY = "BUY"
        self.mock_kite.TRANSACTION_TYPE_SELL = "SELL"
        self.mock_kite.PRODUCT_MIS = "MIS"
        self.mock_kite.ORDER_TYPE_MARKET = "MARKET"
        self.mock_kite.VARIETY_REGULAR = "regular"

        # Mock instruments
        self.mock_kite.instruments.return_value = [
            {"tradingsymbol": "TATAMOTORS", "instrument_token": 884737, "name": "TATA MOTORS"},
            {"tradingsymbol": "INFY", "instrument_token": 408065, "name": "INFOSYS"},
        ]

        self.test_state_file = os.path.join(os.path.dirname(__file__), "test_integration_state.json")
        if os.path.exists(self.test_state_file):
            os.remove(self.test_state_file)

    def tearDown(self):
        if os.path.exists(self.test_state_file):
            os.remove(self.test_state_file)

    def test_full_trade_lifecycle_buy_trail_and_sell_on_drop(self):
        """Tests complete lifecycle: Token Lookup -> Auto BUY -> Price Rise & Trailing Stop -> Candle Drop -> Exit SELL."""
        # 1. Initialize components
        fetcher = DataFetcher(kite=self.mock_kite)
        order_manager = OrderManager(kite=self.mock_kite, is_paper=False)
        order_manager.state_file = self.test_state_file

        strategy = LimitDropStrategy(
            drop_limit_type="POINTS",
            drop_limit_value=10.0,  # Sell if drops 10 points below peak
            trailing=True,
            auto_buy_on_start=True,
        )

        # 2. Token lookup
        token = fetcher.get_instrument_token("TATAMOTORS", exchange="NSE")
        self.assertEqual(token, 884737)

        # 3. Candle 1 arrives @ 950.0 (Entry)
        self.mock_kite.place_order.return_value = "ORDER-BUY-001"
        self.mock_kite.order_history.return_value = [
            {"status": "COMPLETE", "average_price": 950.0}
        ]

        df_candle1 = pd.DataFrame([{
            "date": datetime(2026, 10, 2, 9, 15),
            "open": 948.0,
            "high": 952.0,
            "low": 947.0,
            "close": 950.0,
            "volume": 50000,
        }])

        signal1, _ = strategy.evaluate(df_candle1)
        self.assertEqual(signal1, 1, "Candle 1 must trigger BUY signal")

        # Execute BUY order
        buy_order = order_manager.place_order(
            symbol="TATAMOTORS",
            exchange="NSE",
            transaction_type="BUY",
            quantity=10,
            price=950.0,
        )
        self.assertEqual(buy_order["status"], "COMPLETE")
        self.assertEqual(order_manager.position, 10)
        self.assertEqual(order_manager.avg_entry_price, 950.0)

        # Update strategy with executed position
        strategy.sync_position_state(
            position=order_manager.position,
            avg_entry_price=order_manager.avg_entry_price,
        )
        # Initial stop limit: 950 - 10 = 940.0
        self.assertEqual(strategy.current_stop_limit, 940.0)

        # 4. Candle 2 arrives @ 980.0 (Rally / High)
        df_candle2 = pd.concat([
            df_candle1,
            pd.DataFrame([{
                "date": datetime(2026, 10, 2, 9, 20),
                "open": 951.0,
                "high": 985.0,
                "low": 950.0,
                "close": 980.0,
                "volume": 75000,
            }])
        ], ignore_index=True)

        signal2, metrics2 = strategy.evaluate(df_candle2)
        self.assertEqual(signal2, 0, "Candle 2 is rising, should HOLD")
        # Trailing stop should have moved up to: 980 - 10 = 970.0
        self.assertGreaterEqual(strategy.current_stop_limit, 970.0)

        # 5. Candle 3 arrives @ 965.0 (Dropped below trailed stop limit 970.0)
        self.mock_kite.place_order.return_value = "ORDER-SELL-002"
        self.mock_kite.order_history.return_value = [
            {"status": "COMPLETE", "average_price": 965.0}
        ]

        df_candle3 = pd.concat([
            df_candle2,
            pd.DataFrame([{
                "date": datetime(2026, 10, 2, 9, 25),
                "open": 978.0,
                "high": 979.0,
                "low": 962.0,
                "close": 965.0,
                "volume": 60000,
            }])
        ], ignore_index=True)

        signal3, metrics3 = strategy.evaluate(df_candle3)
        self.assertEqual(signal3, -1, "Candle 3 dropped below limit! Must trigger SELL signal")

        # Execute SELL order to exit
        sell_order = order_manager.place_order(
            symbol="TATAMOTORS",
            exchange="NSE",
            transaction_type="SELL",
            quantity=order_manager.position,
            price=965.0,
        )
        self.assertEqual(sell_order["status"], "COMPLETE")
        self.assertEqual(order_manager.position, 0, "Position should be 0 (FLAT) after exit")


if __name__ == "__main__":
    unittest.main()
