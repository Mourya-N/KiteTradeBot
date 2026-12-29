import functools
import time
from datetime import datetime, time as dtime
from typing import Callable, Any, Optional
import pytz
from kiteconnect.exceptions import KiteException, NetworkException

from utils.logger import setup_logger

logger = setup_logger("resilience")

IST = pytz.timezone("Asia/Kolkata")


class RateLimiter:
    """Thread-safe rate limiter to respect Zerodha Kite Connect rate limits.

    (Default Zerodha limit is 3 requests per second for historical data).
    """

    def __init__(self, max_calls: int = 3, period_seconds: float = 1.0):
        self.max_calls = max_calls
        self.period_seconds = period_seconds
        self.calls: list = []

    def wait(self) -> None:
        """Blocks if rate limit threshold is reached until time window clears."""
        now = time.time()
        # Remove timestamps older than period_seconds
        self.calls = [t for t in self.calls if now - t < self.period_seconds]

        if len(self.calls) >= self.max_calls:
            sleep_time = self.period_seconds - (now - self.calls[0]) + 0.05
            if sleep_time > 0:
                logger.debug(f"Rate limit reached. Sleeping for {sleep_time:.2f}s")
                time.sleep(sleep_time)
                now = time.time()
                self.calls = [t for t in self.calls if now - t < self.period_seconds]

        self.calls.append(now)


# Global rate limiter for historical data API calls
historical_rate_limiter = RateLimiter(max_calls=3, period_seconds=1.0)


def retry_with_backoff(
    retries: int = 3,
    initial_delay: float = 1.0,
    backoff_factor: float = 2.0,
    retry_exceptions: tuple = (NetworkException, ConnectionError, TimeoutError),
) -> Callable:
    """Decorator to retry flaky network calls with exponential backoff."""

    def decorator(func: Callable) -> Callable:
        @functools.wraps(func)
        def wrapper(*args, **kwargs) -> Any:
            delay = initial_delay
            last_exception = None

            for attempt in range(1, retries + 1):
                try:
                    return func(*args, **kwargs)
                except retry_exceptions as e:
                    last_exception = e
                    if attempt == retries:
                        logger.error(
                            f"Call {func.__name__} failed permanently after {retries} attempts: {e}"
                        )
                        raise
                    logger.warning(
                        f"Attempt {attempt}/{retries} for {func.__name__} failed with {type(e).__name__}: {e}. "
                        f"Retrying in {delay:.1f}s..."
                    )
                    time.sleep(delay)
                    delay *= backoff_factor
                except KiteException as e:
                    # Specific Kite error (e.g. token error or bad input) - log and propagate without retrying endlessly
                    logger.error(f"Kite API error in {func.__name__}: {e}")
                    raise
                except Exception as e:
                    last_exception = e
                    if attempt == retries:
                        logger.error(f"Unexpected error in {func.__name__}: {e}")
                        raise
                    logger.warning(f"Unexpected error in {func.__name__}, retrying in {delay:.1f}s: {e}")
                    time.sleep(delay)
                    delay *= backoff_factor

            if last_exception:
                raise last_exception

        return wrapper

    return decorator


def is_market_open(now_dt: Optional[datetime] = None) -> tuple[bool, str]:
    """Checks whether the Indian Stock Market (NSE/BSE) is currently open.

    Trading hours: Monday - Friday, 09:15 AM to 03:30 PM IST.
    """
    if now_dt is None:
        now_dt = datetime.now(IST)
    elif now_dt.tzinfo is None:
        now_dt = IST.localize(now_dt)
    else:
        now_dt = now_dt.astimezone(IST)

    # Check weekday (0 = Monday, ..., 4 = Friday, 5 = Saturday, 6 = Sunday)
    if now_dt.weekday() >= 5:
        day_name = "Saturday" if now_dt.weekday() == 5 else "Sunday"
        return False, f"Market is CLOSED today ({day_name} - Weekend)."

    current_time = now_dt.time()
    market_open = dtime(9, 15)
    market_close = dtime(15, 30)

    if current_time < market_open:
        return False, f"Market is PRE-OPEN (Current time: {current_time.strftime('%H:%M:%S')} IST, opens at 09:15 IST)."
    elif current_time > market_close:
        return False, f"Market is CLOSED (Current time: {current_time.strftime('%H:%M:%S')} IST, closed at 15:30 IST)."

    return True, f"Market is OPEN (Current time: {current_time.strftime('%H:%M:%S')} IST)."
