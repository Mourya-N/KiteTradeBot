import os
import unittest
from unittest.mock import MagicMock
from core.order_manager import OrderManager


class TestOrderManager(unittest.TestCase):
    def setUp(self):
        self.mock_kite = MagicMock()
        # Mock constants
        self.mock_kite.TRANSACTION_TYPE_BUY = "BUY"
        self.mock_kite.TRANSACTION_TYPE_SELL = "SELL"
        self.mock_kite.PRODUCT_MIS = "MIS"
        self.mock_kite.ORDER_TYPE_MARKET = "MARKET"
        self.mock_kite.VARIETY_REGULAR = "regular"

        # Temporary state file for test isolation
        self.test_state_file = os.path.join(os.path.dirname(__file__), "test_live_state.json")
        if os.path.exists(self.test_state_file):
            os.remove(self.test_state_file)

    def tearDown(self):
        if os.path.exists(self.test_state_file):
            os.remove(self.test_state_file)

    def test_live_buy_order_placement_success(self):
        self.mock_kite.place_order.return_value = "ORDER-12345"
        self.mock_kite.order_history.return_value = [
            {"status": "COMPLETE", "average_price": 3800.50}
        ]

        om = OrderManager(kite=self.mock_kite, is_paper=False)
        om.state_file = self.test_state_file

        res = om.place_order(
            symbol="INFY",
            exchange="NSE",
            transaction_type="BUY",
            quantity=10,
            price=3800.0,
            product="MIS",
        )

        self.mock_kite.place_order.assert_called_once()
        self.assertEqual(res["order_id"], "ORDER-12345")
        self.assertEqual(res["status"], "COMPLETE")
        self.assertEqual(om.position, 10)
        self.assertEqual(om.avg_entry_price, 3800.50)

    def test_live_order_rejection_handling(self):
        self.mock_kite.place_order.return_value = "ORDER-REJECTED-1"
        self.mock_kite.order_history.return_value = [
            {"status": "REJECTED", "status_message": "Insufficient funds in account"}
        ]

        om = OrderManager(kite=self.mock_kite, is_paper=False, state_file=self.test_state_file)

        res = om.place_order(
            symbol="TCS",
            exchange="NSE",
            transaction_type="BUY",
            quantity=100,
            price=3850.0,
        )

        self.assertEqual(res["status"], "REJECTED")
        self.assertIn("Insufficient funds", res["rejection_reason"])
        self.assertEqual(om.position, 0, "Position should not increase if order was rejected")

    def test_sync_broker_positions(self):
        self.mock_kite.positions.return_value = {
            "net": [
                {
                    "tradingsymbol": "TATAMOTORS",
                    "quantity": 25,
                    "average_price": 950.0,
                    "pnl": 125.0,
                }
            ]
        }

        om = OrderManager(kite=self.mock_kite, is_paper=False)
        om.state_file = self.test_state_file
        om.sync_live_positions("TATAMOTORS")

        self.assertEqual(om.position, 25)
        self.assertEqual(om.avg_entry_price, 950.0)

    def test_paper_trading_execution_and_pnl(self):
        om = OrderManager(is_paper=True, state_file=self.test_state_file)

        # Buy 5 @ 100
        om.place_order(symbol="TCS", exchange="NSE", transaction_type="BUY", quantity=5, price=100.0)
        self.assertEqual(om.position, 5)
        self.assertEqual(om.avg_entry_price, 100.0)

        # Sell 5 @ 110 (P&L = (110 - 100) * 5 = +50)
        om.place_order(symbol="TCS", exchange="NSE", transaction_type="SELL", quantity=5, price=110.0)
        self.assertEqual(om.position, 0)
        self.assertEqual(om.realized_pnl, 50.0)


if __name__ == "__main__":
    unittest.main()
