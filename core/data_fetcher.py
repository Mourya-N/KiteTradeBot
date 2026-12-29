import os
import json
import time
import urllib.request
from datetime import datetime, timedelta
from typing import Optional, List, Dict, Any
import pandas as pd
from kiteconnect import KiteConnect
from kiteconnect.exceptions import KiteException, PermissionException

from utils.logger import setup_logger
from utils.resilience import historical_rate_limiter, retry_with_backoff

logger = setup_logger("data_fetcher")


class DataFetcher:
    """Production-grade data fetcher with instrument caching, rate limiting, and backoff retries."""

    def __init__(self, kite: KiteConnect):
        self.kite = kite
        self._memory_cache: Dict[str, List[Dict[str, Any]]] = {}
        self.cache_dir = os.path.join(os.path.dirname(os.path.dirname(__file__)), "data")
        os.makedirs(self.cache_dir, exist_ok=True)

    def _get_cache_filepath(self, exchange: str) -> str:
        return os.path.join(self.cache_dir, f"instruments_{exchange.upper()}.json")

    def _load_disk_cache(self, exchange: str) -> Optional[List[Dict[str, Any]]]:
        """Loads instruments from disk if cached within the last 12 hours."""
        filepath = self._get_cache_filepath(exchange)
        if not os.path.exists(filepath):
            return None

        try:
            mtime = os.path.getmtime(filepath)
            # If cache is older than 12 hours, treat as expired
            if time.time() - mtime > 12 * 3600:
                logger.info(f"Disk cache for {exchange} instruments is older than 12 hours. Refreshing...")
                return None

            with open(filepath, "r", encoding="utf-8") as f:
                data = json.load(f)
                logger.info(f"Loaded {len(data)} {exchange} instruments from local disk cache.")
                return data
        except Exception as e:
            logger.warning(f"Failed to read disk cache for {exchange}: {e}")
            return None

    def _save_disk_cache(self, exchange: str, data: List[Dict[str, Any]]) -> None:
        """Saves instruments to disk cache for fast future lookups."""
        filepath = self._get_cache_filepath(exchange)
        try:
            # Save relevant subset to keep file size lightweight
            lightweight = [
                {
                    "instrument_token": item.get("instrument_token"),
                    "tradingsymbol": item.get("tradingsymbol"),
                    "name": item.get("name"),
                    "segment": item.get("segment"),
                    "instrument_type": item.get("instrument_type"),
                }
                for item in data
            ]
            with open(filepath, "w", encoding="utf-8") as f:
                json.dump(lightweight, f)
            logger.debug(f"Saved {len(lightweight)} {exchange} instruments to local cache: {filepath}")
        except Exception as e:
            logger.warning(f"Failed to write disk cache for {exchange}: {e}")

    @retry_with_backoff(retries=3, initial_delay=1.5)
    def fetch_master_instruments(self, exchange: str = "NSE") -> List[Dict[str, Any]]:
        """Downloads full instruments master list from Zerodha."""
        logger.info(f"Fetching master instruments for exchange: {exchange} from Zerodha API...")
        data = self.kite.instruments(exchange.upper())
        self._save_disk_cache(exchange, data)
        return data

    def get_instrument_token(self, trading_symbol: str, exchange: str = "NSE") -> Optional[int]:
        """Resolves instrument token for any stock symbol (e.g. INFY, TCS, RELIANCE, TATAMOTORS)."""
        exchange_key = exchange.strip().upper()
        symbol_key = trading_symbol.strip().upper()

        if exchange_key not in self._memory_cache:
            # 1. Try disk cache
            cached_data = self._load_disk_cache(exchange_key)
            if cached_data is not None:
                self._memory_cache[exchange_key] = cached_data
            else:
                # 2. Fetch from Kite
                try:
                    self._memory_cache[exchange_key] = self.fetch_master_instruments(exchange_key)
                except Exception as e:
                    logger.error(f"Could not load instruments for {exchange_key}: {e}")
                    return None

        # Search in instruments
        for inst in self._memory_cache[exchange_key]:
            if inst.get("tradingsymbol") == symbol_key:
                token = inst.get("instrument_token")
                logger.info(f"✅ Resolved {exchange_key}:{symbol_key} -> Instrument Token: {token}")
                return token

        # If not found in cache, force refresh once in case it's newly listed
        logger.warning(f"Symbol '{symbol_key}' not found in cached {exchange_key} instruments. Refreshing master list...")
        try:
            refreshed = self.fetch_master_instruments(exchange_key)
            self._memory_cache[exchange_key] = refreshed
            for inst in refreshed:
                if inst.get("tradingsymbol") == symbol_key:
                    token = inst.get("instrument_token")
                    logger.info(f"✅ Resolved {exchange_key}:{symbol_key} -> Instrument Token: {token}")
                    return token
        except Exception as e:
            logger.error(f"Error during instruments refresh: {e}")

        logger.error(f"❌ Stock symbol '{symbol_key}' does not exist on {exchange_key}.")
        return None

    @retry_with_backoff(retries=3, initial_delay=1.0)
    def fetch_historical_data(
        self,
        instrument_token: int,
        interval: str = "5minute",
        lookback_days: int = 5,
        from_date: Optional[datetime] = None,
        to_date: Optional[datetime] = None,
        symbol: Optional[str] = None,
        exchange: str = "NSE",
    ) -> pd.DataFrame:
        """Fetches historical OHLCV candle data with rate limiting and exponential backoff.

        Zerodha rate limit: max 3 requests per second for historical candles.
        """
        # Apply rate limiting
        historical_rate_limiter.wait()

        now = datetime.now()
        end_time = to_date or now
        start_time = from_date or (end_time - timedelta(days=lookback_days))

        from_str = start_time.strftime("%Y-%m-%d %H:%M:%S")
        to_str = end_time.strftime("%Y-%m-%d %H:%M:%S")

        logger.debug(f"Fetching historical candles for token {instrument_token} ({from_str} to {to_str}, {interval})")

        try:
            records = self.kite.historical_data(
                instrument_token=instrument_token,
                from_date=from_str,
                to_date=to_str,
                interval=interval,
            )

            if not records:
                logger.warning(f"No candle data returned for token {instrument_token} in range {from_str} - {to_str}")
                return pd.DataFrame()

            df = pd.DataFrame(records)
            df["date"] = pd.to_datetime(df["date"])
            df.sort_values(by="date", inplace=True)
            df.reset_index(drop=True, inplace=True)

            logger.info(
                f"Retrieved {len(df)} candles for token {instrument_token} "
                f"| Latest: {df['date'].iloc[-1]} Close: ₹{df['close'].iloc[-1]:.2f}"
            )
            return df

        except PermissionException as e:
            if symbol:
                logger.warning(
                    f"ℹ️ Zerodha Historical API returned PermissionException for token {instrument_token}. "
                    f"Falling back to live market candle data for {symbol}..."
                )
                fallback_df = self._fetch_fallback_candles(symbol=symbol, exchange=exchange, interval=interval, lookback_days=lookback_days)
                if not fallback_df.empty:
                    return fallback_df
            logger.critical(
                f"❌ [PERMISSION DENIED] Zerodha rejected historical candle data request for token {instrument_token}: {e}\n"
                "👉 REASON: You are on the Zerodha Kite Connect tier without Historical Data API add-on."
            )
            raise
        except KiteException as e:
            logger.error(f"Kite API error fetching historical data for token {instrument_token}: {e}")
            raise
        except Exception as e:
            logger.error(f"Unexpected error fetching historical data: {e}")
            raise

    def _fetch_fallback_candles(
        self,
        symbol: str,
        exchange: str = "NSE",
        interval: str = "5minute",
        lookback_days: int = 5,
    ) -> pd.DataFrame:
        """Fetches candles from secondary market data feed when Kite historical permission is missing."""
        try:
            ticker_suffix = ".NS" if exchange.upper() == "NSE" else ".BO"
            clean_sym = symbol.upper().replace("-EQ", "").replace("-BE", "").strip()
            ticker = f"{clean_sym}{ticker_suffix}"

            # Map interval
            yf_interval = "5m"
            if "minute" in interval:
                num = interval.replace("minute", "")
                yf_interval = f"{num}m" if num else "5m"
            elif "hour" in interval:
                yf_interval = "60m"
            elif "day" in interval:
                yf_interval = "1d"

            days = min(max(1, lookback_days), 5)
            url = f"https://query1.finance.yahoo.com/v8/finance/chart/{ticker}?interval={yf_interval}&range={days}d"
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"})

            with urllib.request.urlopen(req, timeout=10) as resp:
                data = json.loads(resp.read().decode())
                results = data.get("chart", {}).get("result")
                if not results:
                    return pd.DataFrame()

                res = results[0]
                timestamps = res.get("timestamp", [])
                indicators = res.get("indicators", {}).get("quote", [{}])[0]
                opens = indicators.get("open", [])
                highs = indicators.get("high", [])
                lows = indicators.get("low", [])
                closes = indicators.get("close", [])
                volumes = indicators.get("volume", [])

                records = []
                for i in range(len(timestamps)):
                    if closes[i] is not None:
                        records.append({
                            "date": datetime.fromtimestamp(timestamps[i]),
                            "open": float(opens[i] if opens[i] is not None else closes[i]),
                            "high": float(highs[i] if highs[i] is not None else closes[i]),
                            "low": float(lows[i] if lows[i] is not None else closes[i]),
                            "close": float(closes[i]),
                            "volume": int(volumes[i] or 0),
                        })

                if not records:
                    return pd.DataFrame()

                df = pd.DataFrame(records)
                df["date"] = pd.to_datetime(df["date"])
                df.sort_values(by="date", inplace=True)
                df.reset_index(drop=True, inplace=True)

                logger.info(
                    f"✅ Retrieved {len(df)} live candles for {symbol} via market feed | "
                    f"Latest Close: ₹{df['close'].iloc[-1]:.2f}"
                )
                return df
        except Exception as err:
            logger.warning(f"Fallback candle feed error for {symbol}: {err}")
            return pd.DataFrame()

