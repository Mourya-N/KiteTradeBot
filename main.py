import argparse
import sys
import threading
import time
from datetime import datetime, time as dtime
from typing import Optional, Dict, Any, List

from config.settings import settings
from core.client import KiteClient
from core.data_fetcher import DataFetcher
from core.order_manager import OrderManager
from strategies.limit_drop_strategy import LimitDropStrategy
from utils.logger import setup_logger
from utils.resilience import is_market_open

logger = setup_logger("main")


def parse_time_input(time_str: Optional[str]) -> Optional[dtime]:
    """Parses various time input strings (e.g. '09:30', '9:30', '15:15:00', '3:15 PM') into a dtime object."""
    if not time_str or not str(time_str).strip():
        return None
    val = str(time_str).strip().upper()
    formats = ["%H:%M", "%H:%M:%S", "%I:%M %p", "%I:%M%p", "%I:%M:%S %p", "%I:%M:%S%p"]
    for fmt in formats:
        try:
            return datetime.strptime(val, fmt).time()
        except ValueError:
            continue
    logger.warning(f"Could not parse time string '{time_str}'. Expected format: HH:MM (e.g. 09:30 or 15:15).")
    return None


def print_banner(
    targets: Dict[str, Dict[str, Any]],
    is_paper: bool,
):
    mode_str = "🟢 [PAPER TRADING - SIMULATION]" if is_paper else "🔴 [LIVE TRADING - REAL BROKER ORDERS]"
    symbols_str = ", ".join(targets.keys()) if targets else "None (Waiting for 'buy' command)"

    banner = f"""
========================================================================
   🚀 Zerodha Kite Connect Production Multi-Stock Trading Engine
========================================================================
 Mode:             {mode_str}
 Active Stocks:    {symbols_str}
 Poll Frequency:   Every {settings.poll_interval_seconds}s
 Interactive:      Type 'help' for live commands, 'buy <sym>' to add stock
========================================================================
"""
    print(banner)


def print_status_dashboard(targets: Dict[str, Dict[str, Any]], order_manager: OrderManager) -> None:
    """Prints a real-time aligned table of all tracked securities with scheduled buy/sell times."""
    print("\n" + "=" * 105)
    print("   📊 LIVE MULTI-STOCK TRADING PORTFOLIO DASHBOARD")
    print("=" * 105)
    header = f"{'Symbol':<12} {'Qty':<5} {'Buy Time':<11} {'Sell Time':<12} {'Entry Price':<13} {'Peak Price':<13} {'Stop Limit':<13} {'Status':<12}"
    print(header)
    print("-" * 105)

    if not targets:
        print("  No active stocks being monitored. Type: 'buy <symbol> <qty> <drop>' to start.")
    else:
        for sym, item in targets.items():
            strat: LimitDropStrategy = item["strategy"]
            qty = order_manager.get_position(sym)
            entry_p = strat.entry_price or order_manager.get_avg_price(sym)
            peak_p = strat.highest_price or entry_p
            stop_limit = strat.current_stop_limit

            b_time = item.get("buy_time")
            s_time = item.get("sell_time")
            b_str = b_time.strftime("%H:%M") if b_time else "Immediate"
            s_str = s_time.strftime("%H:%M") if s_time else f"Drop ({item.get('drop_limit')}%)"

            if strat.is_holding and qty > 0:
                status_str = "HOLDING"
            elif item.get("completed") or strat.trade_completed:
                status_str = "COMPLETED"
            elif b_time and datetime.now().time() < b_time:
                status_str = "WAIT_BUY"
            else:
                status_str = "PENDING"

            row = (
                f"{sym:<12} "
                f"{qty:<5} "
                f"{b_str:<11} "
                f"{s_str:<12} "
                f"₹{entry_p:<12.2f} "
                f"₹{peak_p:<12.2f} "
                f"₹{stop_limit:<12.2f} "
                f"{status_str:<12}"
            )
            print(row)

    print("=" * 105 + "\n")


def run_cycle(
    symbol: str,
    exchange: str,
    instrument_token: int,
    data_fetcher: DataFetcher,
    order_manager: OrderManager,
    strategy: LimitDropStrategy,
    quantity: Optional[int] = None,
    target_info: Optional[Dict[str, Any]] = None,
) -> None:
    """Executes a single market scan, scheduled time check, strategy evaluation, and order check."""
    logger.info(f"--- Scanning Market for {exchange}:{symbol} ({datetime.now().strftime('%H:%M:%S')}) ---")
    trade_qty = quantity if (quantity and quantity > 0) else settings.order_quantity
    now_time = datetime.now().time()

    buy_time: Optional[dtime] = target_info.get("buy_time") if target_info else None
    sell_time: Optional[dtime] = target_info.get("sell_time") if target_info else None

    # Sync strategy with current order manager state for this symbol
    current_pos = order_manager.get_position(symbol)
    avg_price = order_manager.get_avg_price(symbol)
    highest_p = order_manager.get_highest_price(symbol)
    stop_p = order_manager.get_stop_limit_price(symbol)

    # --------------------------------------------------------------------------
    # 1. FETCH RECENT CANDLES (With automatic fallback if permissions missing)
    # --------------------------------------------------------------------------
    df = data_fetcher.fetch_historical_data(
        instrument_token=instrument_token,
        interval=settings.candle_interval,
        lookback_days=settings.lookback_days,
        symbol=symbol,
        exchange=exchange,
    )

    if df.empty or len(df) < 1:
        logger.warning(f"No candle data available for token {instrument_token} ({symbol}). Skipping cycle.")
        return

    latest_candle = df.iloc[-1]
    latest_close = float(latest_candle["close"])
    candle_time = latest_candle["date"]

    # --------------------------------------------------------------------------
    # 2. SCHEDULED SELL TIME CHECK (If holding stock)
    # --------------------------------------------------------------------------
    if current_pos > 0 and sell_time is not None:
        if now_time >= sell_time:
            logger.warning(
                f"⏰ [SCHEDULED SELL TIME REACHED: {symbol}] Current time ({now_time.strftime('%H:%M:%S')}) "
                f"reached or passed scheduled sell time ({sell_time.strftime('%H:%M:%S')}). "
                f"Selling entire position of {current_pos} {symbol} shares at ~₹{latest_close:.2f}..."
            )
            order_manager.place_order(
                symbol=symbol,
                exchange=exchange,
                transaction_type="SELL",
                quantity=current_pos,
                price=latest_close,
                product=settings.order_product,
            )
            if target_info:
                target_info["completed"] = True
            strategy.sync_position_state(
                position=0,
                avg_entry_price=0.0,
            )
            logger.info(f"✅ [SCHEDULED SELL COMPLETE: {symbol}] Position closed at {now_time.strftime('%H:%M:%S')}.")
            return

    # --------------------------------------------------------------------------
    # 3. SCHEDULED BUY TIME CHECK (If flat)
    # --------------------------------------------------------------------------
    if current_pos <= 0:
        if target_info and target_info.get("completed", False):
            logger.info(f"[{symbol}] Scheduled trade cycle completed for today. Not re-entering.")
            return

        if buy_time is not None and now_time < buy_time:
            logger.info(
                f"⏳ [{symbol}] Scheduled BUY time is {buy_time.strftime('%H:%M:%S')}. "
                f"Current time: {now_time.strftime('%H:%M:%S')}. Waiting for scheduled time..."
            )
            return

    strategy.sync_position_state(
        position=current_pos,
        avg_entry_price=avg_price,
        highest_price=highest_p,
        stop_limit_price=stop_p,
    )

    # --------------------------------------------------------------------------
    # 4. EVALUATE STRATEGY (Drop Limit / Trailing Stop)
    # --------------------------------------------------------------------------
    signal, metrics = strategy.evaluate(df)

    # If buy_time was set and we reached/passed it, force BUY trigger if flat
    if current_pos <= 0 and buy_time is not None and now_time >= buy_time and not (target_info and target_info.get("bought")):
        signal = 1

    stop_limit_price = metrics.get("stop_limit_price", 0.0)
    stop_info = f" | Active Stop Limit: ₹{stop_limit_price:.2f}" if stop_limit_price > 0 else ""

    logger.info(
        f"[{symbol}] Latest Candle: {candle_time} | Close: ₹{latest_close:.2f}{stop_info} | "
        f"Signal: {signal} ({'BUY 🟢' if signal == 1 else 'SELL 🔴' if signal == -1 else 'HOLD ⚪'})"
    )

    # --------------------------------------------------------------------------
    # 5. EXECUTE BUY OR DROP LIMIT SELL
    # --------------------------------------------------------------------------
    if signal == 1:
        # BUY Trigger
        if current_pos <= 0:
            qty_to_buy = trade_qty if current_pos == 0 else (trade_qty + abs(current_pos))
            buy_reason = f"scheduled buy time {buy_time.strftime('%H:%M:%S')}" if buy_time else "immediate start"
            logger.info(f"🛒 Executing BUY order for {qty_to_buy} shares of {symbol} ({buy_reason}) at ~₹{latest_close:.2f}...")
            order_manager.place_order(
                symbol=symbol,
                exchange=exchange,
                transaction_type="BUY",
                quantity=qty_to_buy,
                price=latest_close,
                product=settings.order_product,
            )
            if target_info:
                target_info["bought"] = True
            strategy.sync_position_state(
                position=order_manager.get_position(symbol),
                avg_entry_price=order_manager.get_avg_price(symbol),
                highest_price=order_manager.get_highest_price(symbol),
            )
        else:
            logger.info(f"[{symbol}] Already holding {current_pos} shares. Monitoring stop/drop limit.")

    elif signal == -1:
        # SELL Trigger (Candle dropped below given limit)
        if current_pos > 0:
            logger.warning(
                f"🚨 [EXIT TRIGGERED: {symbol}] Candle dropped below limit! "
                f"Selling entire position of {current_pos} {symbol} shares to protect capital..."
            )
            order_manager.place_order(
                symbol=symbol,
                exchange=exchange,
                transaction_type="SELL",
                quantity=current_pos,
                price=latest_close,
                product=settings.order_product,
            )
            if target_info:
                target_info["completed"] = True
        else:
            logger.info(f"[{symbol}] Position is already FLAT (0 shares). No position to sell.")


def add_target(
    symbol: str,
    exchange: str,
    qty: int,
    drop_limit: float,
    drop_type: str,
    trailing: bool,
    data_fetcher: DataFetcher,
    order_manager: OrderManager,
    active_targets: Dict[str, Dict[str, Any]],
    buy_time: Optional[dtime] = None,
    sell_time: Optional[dtime] = None,
) -> bool:
    """Dynamically resolves instrument token and registers a new stock into active monitoring."""
    sym = symbol.strip().upper()
    exch = exchange.strip().upper()
    logger.info(f"🔍 Resolving instrument token for {exch}:{sym}...")

    token = data_fetcher.get_instrument_token(trading_symbol=sym, exchange=exch)
    if not token:
        print(f"❌ Error: Could not resolve stock '{sym}' on '{exch}'. Please check spelling.")
        return False

    # If buy_time is specified, don't auto-buy on immediate start; wait for buy_time
    auto_buy = (buy_time is None) and settings.auto_buy_on_start

    strategy = LimitDropStrategy(
        drop_limit_type=drop_type,
        drop_limit_value=drop_limit,
        trailing=trailing,
        auto_buy_on_start=auto_buy,
    )

    if not order_manager.is_paper:
        order_manager.sync_live_positions(sym)

    active_targets[sym] = {
        "symbol": sym,
        "exchange": exch,
        "token": token,
        "qty": qty,
        "strategy": strategy,
        "drop_limit": drop_limit,
        "drop_type": drop_type,
        "trailing": trailing,
        "buy_time": buy_time,
        "sell_time": sell_time,
        "bought": False,
        "completed": False,
    }

    buy_sched = buy_time.strftime("%H:%M") if buy_time else "Immediate"
    sell_sched = sell_time.strftime("%H:%M") if sell_time else f"Drop Limit ({drop_limit}{'%' if drop_type == 'PERCENT' else ''})"
    print(
        f"✅ Successfully added {sym} (Qty: {qty}, Buy: {buy_sched}, Sell: {sell_sched}, Trailing: {trailing}) to active portfolio!"
    )
    return True


def manual_exit_target(
    symbol: str,
    order_manager: OrderManager,
    active_targets: Dict[str, Dict[str, Any]],
    quantity: Optional[int] = None,
) -> bool:
    """Manually sells an active stock position (full or partial)."""
    sym = symbol.strip().upper()
    if sym not in active_targets:
        print(f"❌ Stock '{sym}' is not in active targets list.")
        return False

    target = active_targets[sym]
    pos = order_manager.get_position(sym)
    if pos <= 0:
        print(f"ℹ️ Position for {sym} is already FLAT (0 shares).")
        return False

    sell_qty = min(quantity, pos) if (quantity and quantity > 0) else pos
    remaining = pos - sell_qty

    print(f"⚠️ Manually closing {sell_qty} of {pos} shares of {sym}...")
    try:
        order_manager.place_order(
            symbol=sym,
            exchange=target["exchange"],
            transaction_type="SELL",
            quantity=sell_qty,
            product=settings.order_product,
        )
        strat: LimitDropStrategy = target["strategy"]
        if remaining <= 0:
            strat.is_holding = False
            strat.trade_completed = True
            print(f"✅ Successfully sold all {sell_qty} shares of {sym}. Position is now FLAT.")
        else:
            print(f"✅ Successfully sold {sell_qty} shares of {sym}. Remaining: {remaining} shares.")
        return True
    except Exception as e:
        print(f"❌ Failed to execute sell order for {sym}: {e}")
        return False


def main():
    parser = argparse.ArgumentParser(description="Zerodha Kite Connect Multi-Stock Algorithmic Trading Bot")
    parser.add_argument(
        "--symbol",
        type=str,
        default=None,
        help="Stock symbol to trade (e.g. INFY, TCS, TATAMOTORS, RELIANCE).",
    )
    parser.add_argument(
        "--symbols",
        type=str,
        default=None,
        help="Comma-separated stock symbols to trade simultaneously (e.g. INFY,TCS,RELIANCE).",
    )
    parser.add_argument(
        "--exchange",
        type=str,
        default=settings.exchange,
        help="Exchange: NSE or BSE (default: NSE).",
    )
    parser.add_argument(
        "--qty",
        type=int,
        default=settings.order_quantity,
        help="Order quantity per stock (e.g. 1, 10, 50).",
    )
    parser.add_argument(
        "--drop-limit",
        type=float,
        default=settings.drop_limit_value,
        help="Limit drop value (e.g. 1.0 for 1%% drop, or 25 for 25 points).",
    )
    parser.add_argument(
        "--drop-type",
        type=str,
        choices=["PERCENT", "POINTS", "PRICE"],
        default=settings.drop_limit_type,
        help="Type of drop limit: PERCENT, POINTS, or PRICE.",
    )
    parser.add_argument(
        "--no-trailing",
        action="store_true",
        help="Disable trailing stop (keep stop fixed at entry price drop).",
    )
    parser.add_argument(
        "--paper",
        action="store_true",
        help="Run in simulated Paper Trading mode instead of Live mode.",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Run even if market is currently closed.",
    )
    parser.add_argument(
        "--wait",
        action="store_true",
        help="Wait automatically if started before 09:15 AM until market opens.",
    )
    parser.add_argument(
        "--once",
        action="store_true",
        help="Run strategy evaluation once and exit (no continuous loop).",
    )
    parser.add_argument(
        "--buy-time",
        type=str,
        default=None,
        help="Scheduled time to BUY in HH:MM format (e.g. 09:30, 14:15). If omitted, buys immediately.",
    )
    parser.add_argument(
        "--sell-time",
        type=str,
        default=None,
        help="Scheduled time to SELL in HH:MM format (e.g. 15:15). If omitted, sells according to drop limit.",
    )

    args = parser.parse_args()

    # Determine symbols list
    symbols: List[str] = []
    if args.symbols:
        symbols = [s.strip().upper() for s in args.symbols.split(",") if s.strip()]
    elif args.symbol:
        symbols = [args.symbol.strip().upper()]

    qty = max(1, args.qty)
    drop_limit = args.drop_limit
    drop_type = args.drop_type
    trailing = not args.no_trailing
    exchange = args.exchange.strip().upper()
    cli_buy_time = parse_time_input(args.buy_time)
    cli_sell_time = parse_time_input(args.sell_time)

    # If running interactively from terminal and no symbol passed, prompt user
    if sys.stdin.isatty() and not symbols:
        default_sym = settings.trading_symbol or "TCS"
        prompt_sym = input(f"Enter stock symbol(s) to trade [{default_sym}] (comma-separated for multi-stock): ").strip()
        if prompt_sym:
            symbols = [s.strip().upper() for s in prompt_sym.split(",") if s.strip()]
        else:
            symbols = [default_sym]

        prompt_qty = input(f"Enter quantity to buy per stock [{qty}]: ").strip()
        if prompt_qty:
            try:
                qty = max(1, int(prompt_qty))
            except ValueError:
                pass

        prompt_drop = input(f"Enter drop limit % [{drop_limit}%]: ").strip()
        if prompt_drop:
            try:
                drop_limit = max(0.1, float(prompt_drop.replace("%", "")))
            except ValueError:
                pass

        prompt_buy = input("Enter scheduled BUY time [HH:MM, or press Enter to buy immediately]: ").strip()
        if prompt_buy:
            cli_buy_time = parse_time_input(prompt_buy)

        prompt_sell = input("Enter scheduled SELL time [HH:MM, or press Enter to sell on drop limit]: ").strip()
        if prompt_sell:
            cli_sell_time = parse_time_input(prompt_sell)

    elif not symbols:
        symbols = [settings.trading_symbol or "TCS"]

    settings.order_quantity = qty
    settings.drop_limit_value = drop_limit
    is_paper = args.paper or settings.is_paper_trading

    # Market timing check
    market_open, market_msg = is_market_open()
    if not market_open:
        logger.warning(f"⚠️ {market_msg}")
        if args.wait and "PRE-OPEN" in market_msg and not is_paper:
            logger.info("⏳ Bot standing by until 09:15:00 AM IST market opening bell. Polling every 10s...")
            while not market_open:
                time.sleep(10)
                market_open, market_msg = is_market_open()
                if market_open:
                    logger.info("🔔 Market is now OPEN! Proceeding with strategy execution...")
                    break
        elif not args.force and not args.once and not is_paper:
            logger.info("Tip: Use '--wait' to stand by until 09:15 AM, '--force' to test outside market hours, or '--paper' to simulate.")
            sys.exit(0)

    # Validate Kite credentials
    try:
        settings.validate()
    except ValueError as e:
        logger.error(str(e))
        sys.exit(1)

    # Initialize Kite Client & test connection
    kite_client = KiteClient()
    try:
        kite_client.test_connection()
    except Exception as e:
        logger.critical(f"Could not authenticate with Kite Connect: {e}")
        sys.exit(1)

    kite = kite_client.get_kite()
    data_fetcher = DataFetcher(kite=kite)
    order_manager = OrderManager(kite=kite, is_paper=is_paper)

    # Initialize active targets dictionary
    active_targets: Dict[str, Dict[str, Any]] = {}
    for sym in symbols:
        add_target(
            symbol=sym,
            exchange=exchange,
            qty=qty,
            drop_limit=drop_limit,
            drop_type=drop_type,
            trailing=trailing,
            data_fetcher=data_fetcher,
            order_manager=order_manager,
            active_targets=active_targets,
            buy_time=cli_buy_time,
            sell_time=cli_sell_time,
        )

    if not active_targets:
        logger.critical("No valid stock targets could be initialized. Exiting.")
        sys.exit(1)

    # Print Dashboard Banner
    print_banner(targets=active_targets, is_paper=is_paper)

    # Single execution mode
    if args.once:
        for sym, item in active_targets.items():
            run_cycle(
                symbol=sym,
                exchange=item["exchange"],
                instrument_token=item["token"],
                data_fetcher=data_fetcher,
                order_manager=order_manager,
                strategy=item["strategy"],
                quantity=item["qty"],
                target_info=item,
            )
        logger.info("Single execution cycle completed.")
        return

    # Continuous loop with threading for Interactive Command Line
    stop_event = threading.Event()

    def scanner_worker():
        while not stop_event.is_set():
            for sym, item in list(active_targets.items()):
                if stop_event.is_set():
                    break
                try:
                    run_cycle(
                        symbol=sym,
                        exchange=item["exchange"],
                        instrument_token=item["token"],
                        data_fetcher=data_fetcher,
                        order_manager=order_manager,
                        strategy=item["strategy"],
                        quantity=item["qty"],
                        target_info=item,
                    )
                except Exception as e:
                    logger.error(f"Error during cycle for {sym}: {e}", exc_info=True)

            stop_event.wait(settings.poll_interval_seconds)

    worker_thread = threading.Thread(target=scanner_worker, daemon=True)
    worker_thread.start()

    logger.info(
        f"Continuous monitoring started in background (Every {settings.poll_interval_seconds}s)."
    )

    # Interactive live command prompt on main thread
    if sys.stdin.isatty():
        print("💡 Live Console Ready! Available commands:")
        print("   • buy <symbol> [qty] [drop%] [buy_time] [sell_time] -> Adds stock on-the-fly")
        print("   • status                                            -> Displays live portfolio dashboard")
        print("   • exit <symbol>                                     -> Manually sells & flattens a stock")
        print("   • help                                              -> Shows this command list")
        print("   • quit                                              -> Stops the trading engine\n")

        while not stop_event.is_set():
            try:
                user_cmd = input("> ").strip()
                if not user_cmd:
                    continue

                parts = user_cmd.split()
                cmd = parts[0].lower()

                if cmd in ("quit", "q"):
                    stop_event.set()
                    break

                elif cmd in ("status", "s", "list"):
                    print_status_dashboard(active_targets, order_manager)

                elif cmd in ("buy", "add", "b"):
                    if len(parts) < 2:
                        print("Usage: buy <symbol> [qty] [drop%] [buy_time HH:MM] [sell_time HH:MM]")
                        continue
                    new_sym = parts[1].upper()
                    new_qty = int(parts[2]) if len(parts) > 2 and parts[2].isdigit() else qty
                    new_drop = float(parts[3]) if len(parts) > 3 and not (":" in parts[3]) else drop_limit
                    new_b_time = None
                    new_s_time = None

                    time_parts = [p for p in parts[3:] if ":" in p]
                    if len(time_parts) == 1:
                        new_s_time = parse_time_input(time_parts[0])
                    elif len(time_parts) >= 2:
                        new_b_time = parse_time_input(time_parts[0])
                        new_s_time = parse_time_input(time_parts[1])

                    add_target(
                        symbol=new_sym,
                        exchange=exchange,
                        qty=new_qty,
                        drop_limit=new_drop,
                        drop_type=drop_type,
                        trailing=trailing,
                        data_fetcher=data_fetcher,
                        order_manager=order_manager,
                        active_targets=active_targets,
                        buy_time=new_b_time,
                        sell_time=new_s_time,
                    )

                elif cmd in ("exit", "sell", "close"):
                    if len(parts) < 2:
                        print("Usage: exit <symbol> [qty]")
                        continue
                    exit_qty = int(parts[2]) if len(parts) > 2 and parts[2].isdigit() else None
                    manual_exit_target(parts[1], order_manager, active_targets, quantity=exit_qty)

                elif cmd in ("help", "h"):
                    print("Commands: buy <sym> [qty] [drop%] | status | exit <sym> [qty] | quit")

                else:
                    print(f"Unknown command: '{cmd}'. Type 'help' for available commands.")

            except (EOFError, KeyboardInterrupt):
                stop_event.set()
                break
    else:
        # Non-interactive mode (pipes/cron/scripts): wait on thread
        try:
            while not stop_event.is_set():
                time.sleep(1)
        except KeyboardInterrupt:
            stop_event.set()

    print("\n")
    logger.info("Trading engine shutting down cleanly...")
    for sym in active_targets:
        logger.info(f"Final Position for {sym}: {order_manager.get_position(sym)}")


if __name__ == "__main__":
    main()
