import time
import unittest
from datetime import datetime
import pytz

from utils.resilience import RateLimiter, retry_with_backoff, is_market_open

IST = pytz.timezone("Asia/Kolkata")


class TestResilience(unittest.TestCase):
    def test_rate_limiter_allows_calls_within_limit(self):
        limiter = RateLimiter(max_calls=5, period_seconds=0.5)
        start = time.time()
        for _ in range(5):
            limiter.wait()
        duration = time.time() - start
        self.assertLess(duration, 0.2)

    def test_rate_limiter_blocks_when_exceeded(self):
        limiter = RateLimiter(max_calls=2, period_seconds=0.2)
        start = time.time()
        limiter.wait()
        limiter.wait()
        limiter.wait()  # This 3rd call should trigger a sleep
        duration = time.time() - start
        self.assertGreaterEqual(duration, 0.15)

    def test_retry_with_backoff_eventual_success(self):
        attempts = 0

        @retry_with_backoff(retries=3, initial_delay=0.05, backoff_factor=1.5)
        def flaky_func():
            nonlocal attempts
            attempts += 1
            if attempts < 3:
                raise ConnectionError("Temporary connection glitch")
            return "SUCCESS"

        result = flaky_func()
        self.assertEqual(result, "SUCCESS")
        self.assertEqual(attempts, 3)

    def test_retry_with_backoff_max_retries_exceeded(self):
        @retry_with_backoff(retries=2, initial_delay=0.05, backoff_factor=1.5)
        def failing_func():
            raise TimeoutError("Timeout")

        with self.assertRaises(TimeoutError):
            failing_func()

    def test_is_market_open_weekend(self):
        # Saturday: 2026-10-03 11:00 AM IST
        saturday = datetime(2026, 10, 3, 11, 0, 0, tzinfo=IST)
        is_open, msg = is_market_open(saturday)
        self.assertFalse(is_open)
        self.assertIn("Weekend", msg)

    def test_is_market_open_pre_market(self):
        # Monday: 2026-10-05 08:30 AM IST
        mon_morning = datetime(2026, 10, 5, 8, 30, 0, tzinfo=IST)
        is_open, msg = is_market_open(mon_morning)
        self.assertFalse(is_open)
        self.assertIn("PRE-OPEN", msg)

    def test_is_market_open_during_trading_hours(self):
        # Monday: 2026-10-05 11:30 AM IST
        mon_noon = datetime(2026, 10, 5, 11, 30, 0, tzinfo=IST)
        is_open, msg = is_market_open(mon_noon)
        self.assertTrue(is_open)
        self.assertIn("OPEN", msg)

    def test_is_market_open_post_market(self):
        # Monday: 2026-10-05 16:30 PM IST
        mon_evening = datetime(2026, 10, 5, 16, 30, 0, tzinfo=IST)
        is_open, msg = is_market_open(mon_evening)
        self.assertFalse(is_open)
        self.assertIn("CLOSED", msg)


if __name__ == "__main__":
    unittest.main()
