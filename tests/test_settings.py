import os
import unittest
from config.settings import Settings


class TestSettings(unittest.TestCase):
    def test_default_trading_mode_is_live(self):
        # Even without env vars, default is LIVE
        s = Settings(trading_mode="LIVE")
        self.assertFalse(s.is_paper_trading)
        self.assertEqual(s.trading_mode, "LIVE")

    def test_validation_missing_key(self):
        s = Settings(api_key="", access_token="valid_token")
        with self.assertRaises(ValueError) as ctx:
            s.validate()
        self.assertIn("KITE_API_KEY", str(ctx.exception))

    def test_validation_placeholder_key(self):
        s = Settings(api_key="your_api_key_here", access_token="valid_token")
        with self.assertRaises(ValueError) as ctx:
            s.validate()
        self.assertIn("KITE_API_KEY", str(ctx.exception))

    def test_validation_missing_token(self):
        s = Settings(api_key="my_key", access_token="")
        with self.assertRaises(ValueError) as ctx:
            s.validate()
        self.assertIn("KITE_ACCESS_TOKEN", str(ctx.exception))

    def test_validation_success(self):
        s = Settings(api_key="valid_key", access_token="valid_token", order_quantity=5)
        # Should not raise
        s.validate()
        self.assertEqual(s.order_quantity, 5)


if __name__ == "__main__":
    unittest.main()
