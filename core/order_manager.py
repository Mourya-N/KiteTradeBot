import json
import os
import time
import uuid
from datetime import datetime
from typing import Optional, Dict, Any, List
from kiteconnect import KiteConnect
from kiteconnect.exceptions import KiteException

from config.settings import settings
from utils.logger import setup_logger

logger = setup_logger("order_manager")


class OrderManager:
    """Production Order Manager handling Live Kite Connect orders & Paper Trading simulation."""

    def __init__(
        self,
        kite: Optional[KiteConnect] = None,
        is_paper: Optional[bool] = None,
        state_file: Optional[str] = None,
    ):
        self.kite = kite
        # Default to settings: LIVE is default unless explicitly paper
        self.is_paper = settings.is_paper_trading if is_paper is None else is_paper

        self.state_file = state_file or os.path.join(
            os.path.dirname(os.path.dirname(__file__)),
            "paper_trades.json" if self.is_paper else "live_state.json",
        )

        self.position: int = 0
        self.avg_entry_price: float = 0.0
        self.highest_price: float = 0.0
        self.stop_limit_price: float = 0.0
        self.realized_pnl: float = 0.0
        self.active_symbol: str = settings.trading_symbol
        self.trades_history: List[Dict[str, Any]] = []

        self.positions: Dict[str, int] = {}
        self.avg_entry_prices: Dict[str, float] = {}
        self.highest_prices: Dict[str, float] = {}
        self.stop_limit_prices: Dict[str, float] = {}

        self._load_state()

        self.positions[self.active_symbol] = self.position
        self.avg_entry_prices[self.active_symbol] = self.avg_entry_price
        self.highest_prices[self.active_symbol] = self.highest_price
        self.stop_limit_prices[self.active_symbol] = self.stop_limit_price

        # If live, optionally sync with Kite positions
        if not self.is_paper and self.kite:
            self.sync_live_positions(self.active_symbol)

    def get_position(self, symbol: str) -> int:
        sym = symbol.upper()
        if sym in self.positions:
            return self.positions[sym]
        return self.position if sym == self.active_symbol else 0

    def get_avg_price(self, symbol: str) -> float:
        sym = symbol.upper()
        if sym in self.avg_entry_prices:
            return self.avg_entry_prices[sym]
        return self.avg_entry_price if sym == self.active_symbol else 0.0

    def get_highest_price(self, symbol: str) -> float:
        sym = symbol.upper()
        if sym in self.highest_prices:
            return self.highest_prices[sym]
        return self.highest_price if sym == self.active_symbol else 0.0

    def get_stop_limit_price(self, symbol: str) -> float:
        sym = symbol.upper()
        if sym in self.stop_limit_prices:
            return self.stop_limit_prices[sym]
        return self.stop_limit_price if sym == self.active_symbol else 0.0

    def _load_state(self) -> None:
        """Loads persistent trading state from disk."""
        if os.path.exists(self.state_file):
            try:
                with open(self.state_file, "r", encoding="utf-8") as f:
                    data = json.load(f)
                    self.active_symbol = data.get("active_symbol", settings.trading_symbol)
                    self.position = data.get("current_position", 0)
                    self.avg_entry_price = data.get("avg_entry_price", 0.0)
                    self.highest_price = data.get("highest_price", 0.0)
                    self.stop_limit_price = data.get("stop_limit_price", 0.0)
                    self.realized_pnl = data.get("realized_pnl", 0.0)
                    self.trades_history = data.get("trades", [])
                logger.info(
                    f"Loaded existing state from {os.path.basename(self.state_file)}: "
                    f"Symbol={self.active_symbol} | Position={self.position} | AvgPrice=₹{self.avg_entry_price:.2f}"
                )
            except Exception as e:
                logger.warning(f"Could not load state file {self.state_file}: {e}")

    def _save_state(self) -> None:
        """Saves current trading state to disk."""
        payload = {
            "mode": "PAPER" if self.is_paper else "LIVE",
            "updated_at": datetime.now().isoformat(),
            "active_symbol": self.active_symbol,
            "current_position": self.position,
            "avg_entry_price": self.avg_entry_price,
            "highest_price": self.highest_price,
            "stop_limit_price": self.stop_limit_price,
            "realized_pnl": self.realized_pnl,
            "total_trades": len(self.trades_history),
            "trades": self.trades_history,
        }
        try:
            with open(self.state_file, "w", encoding="utf-8") as f:
                json.dump(payload, f, indent=2)
            # Also write isolated per-symbol state file
            sym_clean = self.active_symbol.upper()
            sym_file = os.path.join(
                os.path.dirname(self.state_file),
                f"paper_trades_{sym_clean}.json" if self.is_paper else f"live_state_{sym_clean}.json",
            )
            with open(sym_file, "w", encoding="utf-8") as sf:
                json.dump(payload, sf, indent=2)
        except Exception as e:
            logger.error(f"Failed to save state: {e}")

    def sync_live_positions(self, symbol: str) -> None:
        """Syncs position directly with Zerodha Kite Connect live account positions."""
        if not self.kite:
            return
        try:
            positions_data = self.kite.positions()
            net_positions = positions_data.get("net", [])
            for pos in net_positions:
                if pos.get("tradingsymbol") == symbol.upper():
                    net_qty = pos.get("quantity", 0)
                    buy_price = pos.get("average_price", 0.0)
                    pnl = pos.get("pnl", 0.0)
                    logger.info(
                        f"📊 Synced live broker position for {symbol}: Qty={net_qty} | AvgPrice=₹{buy_price:.2f} | Unrealized P&L=₹{pnl:+.2f}"
                    )
                    self.position = net_qty
                    sym_upper = symbol.upper()
                    self.positions[sym_upper] = net_qty
                    if net_qty != 0:
                        self.avg_entry_price = buy_price
                        self.avg_entry_prices[sym_upper] = buy_price
                        if self.highest_prices.get(sym_upper, 0.0) < buy_price:
                            self.highest_prices[sym_upper] = buy_price
                    self._save_state()
                    return

            logger.info(f"📊 No open broker position for {symbol}. Net position: 0 (FLAT).")
        except Exception as e:
            logger.warning(f"Could not sync live positions with Zerodha: {e}")

    def place_order(
        self,
        symbol: str,
        exchange: str,
        transaction_type: str,  # "BUY" or "SELL"
        quantity: int,
        price: Optional[float] = None,
        product: Optional[str] = None,
        order_type: str = "MARKET",
        variety: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Places an order in either LIVE or PAPER trading mode."""
        self.active_symbol = symbol.upper()
        transaction_type = transaction_type.upper()
        product = (product or settings.order_product).upper()
        variety = (variety or settings.order_variety).lower()

        if self.is_paper:
            return self._execute_paper_order(
                symbol=self.active_symbol,
                exchange=exchange.upper(),
                transaction_type=transaction_type,
                quantity=quantity,
                price=price or 0.0,
                product=product,
            )
        else:
            return self._execute_live_order(
                symbol=self.active_symbol,
                exchange=exchange.upper(),
                transaction_type=transaction_type,
                quantity=quantity,
                price=price,
                product=product,
                order_type=order_type,
                variety=variety,
            )

    def _execute_paper_order(
        self,
        symbol: str,
        exchange: str,
        transaction_type: str,
        quantity: int,
        price: float,
        product: str,
    ) -> Dict[str, Any]:
        """Simulates order filling and updates position / P&L tracking."""
        trade_id = f"SIM-{str(uuid.uuid4())[:8].upper()}"
        timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

        sym = symbol.upper()
        current_sym_pos = self.positions.get(sym, 0)
        current_sym_avg = self.avg_entry_prices.get(sym, 0.0)
        current_sym_high = self.highest_prices.get(sym, 0.0)

        pnl_delta = 0.0
        if transaction_type == "SELL" and current_sym_pos > 0:
            closed_qty = min(quantity, current_sym_pos)
            pnl_delta = (price - current_sym_avg) * closed_qty
            self.realized_pnl += pnl_delta
        elif transaction_type == "BUY" and current_sym_pos < 0:
            closed_qty = min(quantity, abs(current_sym_pos))
            pnl_delta = (current_sym_avg - price) * closed_qty
            self.realized_pnl += pnl_delta

        new_avg = current_sym_avg
        new_high = current_sym_high

        if transaction_type == "BUY":
            new_pos = current_sym_pos + quantity
            if new_pos > 0 and current_sym_pos >= 0:
                new_avg = (
                    (current_sym_pos * current_sym_avg) + (quantity * price)
                ) / new_pos
                new_high = max(current_sym_high, price)
            elif new_pos == 0:
                new_avg = 0.0
                new_high = 0.0
            else:
                new_avg = price
                new_high = price
        else:  # SELL
            new_pos = current_sym_pos - quantity
            if new_pos == 0:
                new_avg = 0.0
                new_high = 0.0

        self.positions[sym] = new_pos
        self.avg_entry_prices[sym] = new_avg
        self.highest_prices[sym] = new_high

        self.position = new_pos
        self.avg_entry_price = new_avg
        self.highest_price = new_high

        record = {
            "order_id": trade_id,
            "timestamp": timestamp,
            "mode": "PAPER",
            "symbol": symbol,
            "exchange": exchange,
            "action": transaction_type,
            "quantity": quantity,
            "fill_price": price,
            "product": product,
            "current_position": self.position,
            "trade_pnl": round(pnl_delta, 2),
            "total_realized_pnl": round(self.realized_pnl, 2),
        }
        self.trades_history.append(record)
        self._save_state()

        logger.info(
            f"📝 [PAPER TRADING] Executed {transaction_type} {quantity} {symbol} @ ₹{price:.2f} | "
            f"Net Pos: {self.position} | P&L: ₹{pnl_delta:+.2f} | Realized: ₹{self.realized_pnl:+.2f}"
        )
        return record

    def _execute_live_order(
        self,
        symbol: str,
        exchange: str,
        transaction_type: str,
        quantity: int,
        price: Optional[float],
        product: str,
        order_type: str,
        variety: str,
    ) -> Dict[str, Any]:
        """Places a real LIVE order via Zerodha KiteConnect with status verification."""
        if not self.kite:
            raise RuntimeError("Live Kite client instance is not provided to OrderManager.")

        k_transaction_type = (
            self.kite.TRANSACTION_TYPE_BUY
            if transaction_type == "BUY"
            else self.kite.TRANSACTION_TYPE_SELL
        )
        k_product = getattr(self.kite, f"PRODUCT_{product.upper()}", product)
        k_order_type = getattr(self.kite, f"ORDER_TYPE_{order_type.upper()}", order_type)
        k_variety = getattr(self.kite, f"VARIETY_{variety.upper()}", variety)

        logger.warning(
            f"🚀 [LIVE ORDER] Placing {transaction_type} {quantity} {symbol} "
            f"({product}, {order_type}, {variety}) on Zerodha Kite..."
        )

        try:
            order_id = self.kite.place_order(
                variety=k_variety,
                exchange=exchange.upper(),
                tradingsymbol=symbol.upper(),
                transaction_type=k_transaction_type,
                quantity=quantity,
                product=k_product,
                order_type=k_order_type,
                price=price if order_type.upper() == "LIMIT" else None,
                market_protection=5 if order_type.upper() == "MARKET" else None,
            )
            logger.info(f"✅ [LIVE ORDER PLACED] Order submitted! Broker Order ID: {order_id}")

            # Verify order status with broker
            order_status = "SUBMITTED"
            filled_price = price or 0.0
            rejection_reason = ""

            try:
                time.sleep(0.5)  # brief pause for exchange processing
                history = self.kite.order_history(order_id)
                if history:
                    latest_record = history[-1]
                    order_status = latest_record.get("status", "SUBMITTED")
                    avg_p = latest_record.get("average_price", 0.0)
                    if avg_p and avg_p > 0:
                        filled_price = avg_p
                    if order_status == "REJECTED":
                        rejection_reason = latest_record.get("status_message", "Unknown rejection reason")
                        logger.error(f"❌ [ORDER REJECTED BY BROKER] Reason: {rejection_reason}")
                    else:
                        logger.info(f"📋 Order Status: {order_status} @ Average Price: ₹{filled_price:.2f}")
            except Exception as e:
                logger.warning(f"Could not fetch order history: {e}")

            sym = symbol.upper()
            current_sym_pos = self.positions.get(sym, 0)
            current_sym_avg = self.avg_entry_prices.get(sym, 0.0)
            current_sym_high = self.highest_prices.get(sym, 0.0)

            # Update internal tracking if order was filled or accepted
            if order_status in ("COMPLETE", "SUBMITTED", "OPEN"):
                new_avg = current_sym_avg
                new_high = current_sym_high

                if transaction_type == "BUY":
                    new_pos = current_sym_pos + quantity
                    if new_pos > 0 and current_sym_pos >= 0:
                        new_avg = (
                            (current_sym_pos * current_sym_avg) + (quantity * filled_price)
                        ) / new_pos
                        new_high = max(current_sym_high, filled_price)
                    elif new_pos == 0:
                        new_avg = 0.0
                        new_high = 0.0
                    else:
                        new_avg = filled_price
                        new_high = filled_price
                elif transaction_type == "SELL":
                    new_pos = current_sym_pos - quantity
                    if new_pos == 0:
                        new_avg = 0.0
                        new_high = 0.0

                self.positions[sym] = new_pos
                self.avg_entry_prices[sym] = new_avg
                self.highest_prices[sym] = new_high

                self.position = new_pos
                self.avg_entry_price = new_avg
                self.highest_price = new_high

            record = {
                "order_id": order_id,
                "timestamp": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                "mode": "LIVE",
                "symbol": symbol,
                "exchange": exchange,
                "action": transaction_type,
                "quantity": quantity,
                "status": order_status,
                "fill_price": filled_price,
                "product": product,
                "rejection_reason": rejection_reason,
                "current_position": self.position,
            }
            self.trades_history.append(record)
            self._save_state()

            return record

        except KiteException as e:
            logger.error(f"❌ [LIVE ORDER REJECTED BY KITE API] {e}")
            raise
        except Exception as e:
            logger.error(f"❌ [LIVE ORDER UNEXPECTED ERROR] {e}")
            raise
