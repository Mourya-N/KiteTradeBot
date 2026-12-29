"""Live Portfolio and Order Status Checker for Zerodha Kite."""

import sys
import os
from datetime import datetime

# Add root project path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core.client import KiteClient


def main():
    print("=" * 70)
    print("       📊 Zerodha Kite Live Account & Portfolio Status")
    print("=" * 70)

    try:
        client = KiteClient()
        kite = client.get_kite()
        profile = client.test_connection()
    except Exception as e:
        print(f"❌ Connection failed: {e}")
        return

    print(f"\n👤 Account: {profile.get('user_name')} ({profile.get('user_id')})")
    print(f"⏰ Current Time: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")

    # Margins
    try:
        margins = kite.margins().get("equity", {})
        avail = margins.get("available", {}).get("live_balance", 0.0)
        used = margins.get("utilised", {}).get("debits", 0.0)
        print(f"💰 Available Margin: ₹{avail:,.2f} | Used: ₹{used:,.2f}")
    except Exception as e:
        print(f"⚠️ Could not fetch margins: {e}")

    # Open Positions
    print("\n" + "-" * 70)
    print("📌 OPEN POSITIONS:")
    print("-" * 70)
    try:
        positions = kite.positions().get("net", [])
        active_positions = [p for p in positions if p.get("quantity", 0) != 0]

        if not active_positions:
            print("  No active open positions currently.")
        else:
            for p in active_positions:
                sym = p.get("tradingsymbol")
                qty = p.get("quantity")
                product = p.get("product")
                avg = p.get("average_price", 0.0)
                ltp = p.get("last_price", 0.0)
                pnl = p.get("pnl", 0.0)
                pnl_str = f"+₹{pnl:.2f}" if pnl >= 0 else f"-₹{abs(pnl):.2f}"
                color = "🟢" if pnl >= 0 else "🔴"

                print(
                    f"  {color} {sym:<12} | Qty: {qty:>3} ({product:<4}) | "
                    f"Buy: ₹{avg:>7.2f} | LTP: ₹{ltp:>7.2f} | P&L: {pnl_str}"
                )
    except Exception as e:
        print(f"⚠️ Error fetching positions: {e}")

    # Today's Orders
    print("\n" + "-" * 70)
    print("📋 TODAY'S ORDERS:")
    print("-" * 70)
    try:
        orders = kite.orders()
        if not orders:
            print("  No orders placed today.")
        else:
            for o in reversed(orders):
                oid = o.get("order_id")
                sym = o.get("tradingsymbol")
                tx = o.get("transaction_type")
                qty = o.get("quantity")
                product = o.get("product")
                status = o.get("status")
                avg = o.get("average_price", 0.0)
                otime = o.get("order_timestamp")
                time_str = otime.strftime("%H:%M:%S") if hasattr(otime, "strftime") else str(otime)

                status_icon = "✅" if status == "COMPLETE" else "❌" if status == "REJECTED" else "⏳"
                print(
                    f"  {status_icon} [{time_str}] {tx:<4} {qty:>2}x {sym:<12} ({product}) | "
                    f"Status: {status:<8} @ ₹{avg:.2f} | ID: {oid}"
                )
    except Exception as e:
        print(f"⚠️ Error fetching orders: {e}")

    print("=" * 70 + "\n")


if __name__ == "__main__":
    main()
