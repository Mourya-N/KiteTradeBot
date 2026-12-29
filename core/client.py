from typing import Optional, Dict, Any
from kiteconnect import KiteConnect
from kiteconnect.exceptions import TokenException, KiteException

from config.settings import settings
from utils.logger import setup_logger

logger = setup_logger("kite_client")


class KiteClient:
    """Wrapper around Zerodha KiteConnect client."""

    def __init__(self, api_key: Optional[str] = None, access_token: Optional[str] = None):
        self.api_key = api_key or settings.api_key
        self.access_token = access_token or settings.access_token
        self.kite: Optional[KiteConnect] = None

    def connect(self) -> KiteConnect:
        """Initializes KiteConnect and sets access token."""
        if not self.api_key:
            raise ValueError("Kite API key is missing. Set KITE_API_KEY in .env.")
        if not self.access_token:
            raise ValueError("Kite Access Token is missing. Set KITE_ACCESS_TOKEN in .env.")

        self.kite = KiteConnect(api_key=self.api_key, timeout=15)
        self.kite.set_access_token(self.access_token)
        return self.kite

    def test_connection(self) -> Dict[str, Any]:
        """Tests the session by fetching the user profile."""
        if not self.kite:
            self.connect()

        try:
            profile = self.kite.profile()
            user_name = profile.get("user_name", "N/A")
            user_id = profile.get("user_id", "N/A")
            logger.info(f"Connected to Zerodha Kite successfully. User: {user_name} ({user_id})")
            return profile
        except TokenException:
            logger.error("Kite Access Token has expired or is invalid. Please generate a new access token.")
            raise
        except KiteException as e:
            logger.error(f"Zerodha Kite API error during profile fetch: {e}")
            raise
        except Exception as e:
            logger.error(f"Unexpected error testing Kite connection: {e}")
            raise

    def get_kite(self) -> KiteConnect:
        """Returns the authenticated KiteConnect instance."""
        if not self.kite:
            self.connect()
        return self.kite
