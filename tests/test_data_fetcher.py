import os
import unittest
from unittest.mock import MagicMock
from core.data_fetcher import DataFetcher


class TestDataFetcher(unittest.TestCase):
    def setUp(self):
        self.mock_kite = MagicMock()
        self.fetcher = DataFetcher(kite=self.mock_kite)
        self.fetcher.cache_dir = os.path.join(os.path.dirname(__file__), "test_data")
        os.makedirs(self.fetcher.cache_dir, exist_ok=True)

    def tearDown(self):
        # Cleanup test cache dir
        cache_file = self.fetcher._get_cache_filepath("NSE")
        if os.path.exists(cache_file):
            os.remove(cache_file)
        if os.path.exists(self.fetcher.cache_dir):
            try:
                os.rmdir(self.fetcher.cache_dir)
            except OSError:
                pass

    def test_get_instrument_token_resolves_and_caches(self):
        self.mock_kite.instruments.return_value = [
            {"tradingsymbol": "INFY", "instrument_token": 408065, "name": "INFOSYS"},
            {"tradingsymbol": "TCS", "instrument_token": 43789, "name": "TCS"},
            {"tradingsymbol": "RELIANCE", "instrument_token": 738561, "name": "RELIANCE"},
        ]

        token = self.fetcher.get_instrument_token("infy", exchange="NSE")
        self.assertEqual(token, 408065)

        # Second lookup should use cache without calling kite.instruments again
        token2 = self.fetcher.get_instrument_token("TCS", exchange="NSE")
        self.assertEqual(token2, 43789)
        self.mock_kite.instruments.assert_called_once()

    def test_fetch_historical_data_returns_dataframe(self):
        self.mock_kite.historical_data.return_value = [
            {
                "date": "2026-10-02 09:15:00",
                "open": 3800.0,
                "high": 3820.0,
                "low": 3795.0,
                "close": 3810.0,
                "volume": 25000,
            },
            {
                "date": "2026-10-02 09:20:00",
                "open": 3810.0,
                "high": 3830.0,
                "low": 3805.0,
                "close": 3825.0,
                "volume": 32000,
            },
        ]

        df = self.fetcher.fetch_historical_data(instrument_token=43789, interval="5minute")
        self.assertEqual(len(df), 2)
        self.assertIn("close", df.columns)
        self.assertEqual(float(df["close"].iloc[-1]), 3825.0)


if __name__ == "__main__":
    unittest.main()
