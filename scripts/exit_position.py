"""Helper script to instantly exit / sell an open position on Zerodha Kite with custom quantity support."""

import sys
import os
from typing import Optional

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core.client import KiteClient
from core.order_manager import OrderManager


def exit_stock(symbol: str, requested_qty: Optional[int] = None):
    symbol = symbol.upper().strip()
    print(f"🔄 Checking live position for {symbol} on Zerodha...")

    client = KiteClient()
    kite = client.get_kite()
    om = OrderManager(kite=kite, is_paper=False)

    positions = kite.positions().get("net", [])
    target = None
    for p in positions:
        if p.get("tradingsymbol") == symbol and p.get("quantity", 0) > 0:
            target = p
            break

    if not target:
        print(f"⚠️ No open LONG position found for {symbol} to sell.")
        return

    total_qty = target.get("quantity", 0)
    product = target.get("product", "MIS")
    avg_price = target.get("average_price", 0.0)

    print(f"\n📊 Found {total_qty} share(s) of {symbol} ({product}) bought @ ₹{avg_price:.2f}.")

    sell_qty = requested_qty
    if sell_qty is None:
        user_input = input(f"Enter quantity to sell [default: all {total_qty}]: ").strip()
        if user_input:
            try:
                sell_qty = int(user_input)
            except ValueError:
                print("❌ Error: Quantity must be a valid whole number.")
                return
        else:
            sell_qty = total_qty

    if sell_qty <= 0:
        print("❌ Error: Quantity to sell must be greater than 0.")
        return

    if sell_qty > total_qty:
        print(f"❌ Error: Cannot sell {sell_qty} shares. You only own {total_qty} shares of {symbol}.")
        return

    remaining = total_qty - sell_qty
    confirm = input(
        f"Are you sure you want to SELL {sell_qty} share(s) of {symbol} at Market price? "
        f"({remaining} will remain) [y/N]: "
    ).strip().lower()

    if confirm != "y":
        print("❌ Sale cancelled by user.")
        return

    print(f"\n🚀 Placing SELL MARKET order for {sell_qty} {symbol} ({product})...")
    try:
        res = om.place_order(
            symbol=symbol,
            exchange="NSE",
            transaction_type="SELL",
            quantity=sell_qty,
            product=product,
            order_type="MARKET",
            variety="regular",
        )
        order_id = res.get("order_id", "N/A")
        print(f"✅ Sell order executed successfully! Broker Order ID: {order_id}")
        if remaining > 0:
            print(f"📌 Remaining Position: {remaining} share(s) of {symbol}.")
        else:
            print(f"🏁 Position for {symbol} is now completely FLAT.")
    except Exception as e:
        print(f"❌ Failed to place sell order: {e}")


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("Usage: python3 scripts/exit_position.py <SYMBOL> [QUANTITY]")
        sym_input = input("Enter stock symbol to exit (e.g. NMDC, VMM): ").strip()
        if not sym_input:
            print("No symbol entered. Exiting.")
            sys.exit(0)
        sym = sym_input
    else:
        sym = sys.argv[1]

    qty_arg = None
    if len(sys.argv) > 2 and sys.argv[2].isdigit():
        qty_arg = int(sys.argv[2])

    exit_stock(sym, requested_qty=qty_arg)
