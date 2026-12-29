# 📈 Zerodha Kite Connect Production Trading System

A modular, resilient, production-ready Python algorithmic trading engine built for the **Zerodha Kite Connect API**.

Configured by default for **LIVE Trading** with institutional-grade risk safeguards, rate limiting, automatic instrument token resolution for **ANY stock**, and a dedicated **Limit Drop Strategy** (buy any stock and automatically sell when the candle drops below a specified limit/trailing stop).

---

## 📋 Table of Contents
- [Key Production Capabilities](#-key-production-capabilities)
- [Project Architecture](#-project-architecture)
- [Setup & Installation](#-setup--installation)
- [Daily Authentication Workflow](#-daily-authentication-workflow)
- [How to Run (Interactive & CLI Modes)](#-how-to-run-the-bot)
- [Command Reference & Parameters](#-command-reference--parameters)
- [Comprehensive Automated Testing](#-comprehensive-automated-testing)
- [Changelog & Version Updates](#-changelog--version-updates)

---

## 🚀 Key Production Capabilities

1. **Live Broker Execution by Default (`TRADING_MODE=LIVE`)**:
   - Executes real orders directly on Zerodha Kite Connect (`kite.place_order`).
   - Verifies broker execution via `order_history` (catches broker rejections, margin errors, etc. without crashing).
   - Syncs positions dynamically with Zerodha (`kite.positions()`).
   - State persistence (`live_state.json`) prevents duplicate buys on restart.

2. **Trade Any Stock with Dynamic Token Lookup**:
   - The client can specify **ANY stock symbol** (e.g. `INFY`, `TATAMOTORS`, `RELIANCE`, `TCS`, `HDFCBANK`).
   - The engine automatically queries Zerodha's instrument master list and caches it locally (`data/instruments_NSE.json`) for sub-millisecond lookups.

3. **Limit Drop Strategy (Buy & Exit on Candle Drop)**:
   - **Entry**: When started, enters a BUY order for the specified stock (at market price).
   - **Protection Limit**: Sets a stop limit based on:
     - `PERCENT` (e.g., sell if candle drops 1.0% below entry or trailing peak)
     - `POINTS` (e.g., sell if candle drops ₹20 below entry or trailing peak)
     - `PRICE` (e.g., exact price floor like ₹3800.00)
   - **Trailing Stop (Enabled by default)**: As candle price rallies to new highs, the stop limit automatically ratchets upward to lock in profits.
   - **Exit**: As soon as a candle closes below the active stop limit, the engine triggers an immediate SELL order to protect capital.

4. **Zero-Crash Resilience Architecture**:
   - **Kite Rate Limiter**: Enforces Zerodha's 3 requests/sec historical data limit to eliminate HTTP 429 errors.
   - **Exponential Backoff**: Automatically retries on transient network disconnects or gateway timeouts.
   - **Market Timing Guard**: Checks IST Indian market hours (09:15 to 15:30 IST, Mon–Fri).

---

## 📁 Project Architecture

```
Kite API/
├── config/
│   ├── __init__.py
│   └── settings.py            # Centralized configuration (defaults to LIVE mode)
│
├── core/
│   ├── __init__.py
│   ├── client.py              # KiteConnect wrapper with session validation
│   ├── data_fetcher.py        # Rate-limited historical candle fetcher & dynamic symbol lookup
│   └── order_manager.py       # Live broker execution, order status verification & state sync
│
├── strategies/
│   ├── __init__.py
│   ├── base_strategy.py       # Abstract strategy base interface
│   ├── limit_drop_strategy.py # Dedicated strategy: Buy any stock and sell when candle drops below limit
│   └── custom_strategy.py     # Strategy template for client's custom indicators (EMA crossover etc.)
│
├── tests/                     # 100% automated test suite (26 passed unit & integration tests)
│   ├── test_data_fetcher.py
│   ├── test_integration.py
│   ├── test_limit_drop_strategy.py
│   ├── test_order_manager.py
│   ├── test_resilience.py
│   └── test_settings.py
│
├── utils/
│   ├── __init__.py
│   ├── logger.py              # Color-coded console logs & rotating file logger
│   └── resilience.py          # Rate limiter, backoff retries, and market hours validator
│
├── scripts/
│   ├── generate_token.py      # Daily Kite Connect access token generator
│   └── test_strategy.py       # Offline strategy simulation tester
│
├── .env.example               # Configuration template
├── main.py                    # Production CLI and market loop
└── requirements.txt           # Dependencies
```

---

## ⚡ Setup & Installation

### 1. Install Dependencies
```bash
pip install -r requirements.txt
```

### 2. Configure Credentials in `.env`
Copy `.env.example` to `.env`:
```bash
cp .env.example .env
```
Fill in your credentials from the [Zerodha Developer Console](https://developers.kite.trade/):
```env
KITE_API_KEY=your_api_key_here
KITE_API_SECRET=your_api_secret_here
KITE_ACCESS_TOKEN=your_daily_access_token_here

# Default is LIVE trading
TRADING_MODE=LIVE
DEFAULT_EXCHANGE=NSE
```

---

## 🔑 Daily Authentication Workflow

Zerodha requires a fresh access token each trading day:

1. Run the interactive token generator:
   ```bash
   python3 scripts/generate_token.py
   ```
2. The script displays your Zerodha login URL. Open it in a browser and complete 2FA.
3. Paste the redirected URL or `request_token` back into the terminal.
4. The script exchanges the request token for an `access_token` and **automatically saves it into `.env`**.

---

## 🎯 How to Run the Bot

### Mode A: Interactive Prompt (Easiest for Clients)
Simply run without arguments. The bot will prompt for the stock, quantity, drop limit, and optional scheduled buy/sell times:
```bash
python3 main.py
```
**Interactive Terminal Output:**
```text
Enter stock symbol to trade [TCS]: INFY
Enter quantity to buy per stock [1]: 10
Enter drop limit % [1.0%]: 1.5
Enter scheduled BUY time [HH:MM, or press Enter to buy immediately]: 09:30
Enter scheduled SELL time [HH:MM, or press Enter to sell on drop limit]: 15:15
```

---

### Mode B: Scheduled & Timed Trading (Command Line)

You can specify `--buy-time` and `--sell-time` directly:

```bash
# Rule 1: Neither buy nor sell time specified -> Buys immediately, sells on drop limit
python3 main.py --symbol JAICORPLTD --qty 1 --drop-limit 1.0

# Rule 2: Only sell time specified -> Buys immediately, sells at 15:15 (or drop limit)
python3 main.py --symbol JAICORPLTD --qty 1 --sell-time 15:15

# Rule 3: Only buy time specified -> Waits until 09:30 to buy, sells on drop limit
python3 main.py --symbol JAICORPLTD --qty 1 --buy-time 09:30 --drop-limit 1.0

# Rule 4: Both buy and sell times specified -> Waits until 09:30 to buy, sells at 15:15
python3 main.py --symbol JAICORPLTD --qty 1 --buy-time 09:30 --sell-time 15:15
```

---

### Mode C: Command Line Options & Automation

Pass any combination of parameters directly:

```bash
# Example 1: Buy 10 shares of INFY with a 1.0% trailing drop limit
python3 main.py --symbol INFY --qty 10 --drop-limit 1.0 --drop-type PERCENT

# Example 2: Multi-Stock Watchlist (Monitor & Trade multiple stocks concurrently)
python3 main.py --symbols INFY,TCS,TATAMOTORS --qty 10 --drop-limit 1.0

# Example 3: Standby mode before 09:15 AM opening bell (waits automatically at 8:59 AM)
python3 main.py --symbol INFY --qty 10 --wait

# Example 4: Fixed stop (no trailing)
python3 main.py --symbol TCS --qty 5 --drop-limit 2.0 --no-trailing

# Example 5: Run outside market hours (with safety warning)
python3 main.py --symbol INFY --force

# Example 6: Run in simulated Paper Trading mode (no real money)
python3 main.py --symbol INFY --paper
```

---

### Mode D: Interactive Live Console (Add/Exit Stocks On-The-Fly)

While the bot is running, you can manage your portfolio directly in the terminal without restarting:

* `buy <symbol> [qty] [drop%]` → Instantly buys and begins tracking a new stock (e.g. `buy TATAMOTORS 25 1.5`).
* `status` → Displays a real-time table of all active stocks, entry prices, peak prices, stop limits, and P&L.
* `exit <symbol>` → Manually sells and flattens a specific stock position immediately.
* `quit` → Cleanly shuts down the bot.

---

## 📖 Command Reference & Parameters

| Flag | Default | Description | Example |
| :--- | :--- | :--- | :--- |
| `--symbol` | From `.env` | Single trading stock symbol | `--symbol INFY` |
| `--symbols` | `None` | Comma-separated stocks for multi-stock basket | `--symbols INFY,TCS,RELIANCE` |
| `--exchange` | `NSE` | Exchange: `NSE` or `BSE` | `--exchange NSE` |
| `--qty` | `1` | Number of shares to purchase per stock | `--qty 25` |
| `--drop-limit` | `1.0` | Stop limit threshold | `--drop-limit 1.5` |
| `--drop-type` | `PERCENT` | Unit of drop limit: `PERCENT`, `POINTS`, or `PRICE` | `--drop-type POINTS` |
| `--no-trailing`| `False` | Disables trailing stop (stop stays fixed at entry price) | `--no-trailing` |
| `--wait` | `False` | Automatically stands by if started before 09:15 AM until market open | `--wait` |
| `--force` | `False` | Bypasses market hours check (runs outside 09:15-15:30 IST) | `--force` |
| `--paper` | `False` | Overrides `.env` to execute in simulated Paper mode | `--paper` |
| `--once` | `False` | Evaluates a single cycle and exits (useful for cron/scripts)| `--once` |

---

## 🧪 Comprehensive Automated Testing

The project has an automated test suite verifying every component without risking funds:

```bash
python3 -m pytest tests -v
```

**Test Coverage (26/26 Passed):**
- **Data Fetcher (`test_data_fetcher.py`)**: Instrument token resolution, disk caching, rate limiting.
- **Order Manager (`test_order_manager.py`)**: Live order placement, status check, broker rejection handling, position sync.
- **Limit Drop Strategy (`test_limit_drop_strategy.py`)**: Buy on entry, stop limit calculation (PERCENT, POINTS, PRICE), trailing ratchet stop, candle drop sell exit.
- **End-to-End Integration (`test_integration.py`)**: Full trade lifecycle (Token resolution $\rightarrow$ BUY $\rightarrow$ Trailing Stop $\rightarrow$ Candle Drop $\rightarrow$ SELL $\rightarrow$ FLAT).
- **Resilience (`test_resilience.py`)**: Rate limiter blocking, exponential backoff retries, IST market timing validation.
- **Settings (`test_settings.py`)**: Configuration defaults, LIVE mode validation, missing credential detection.

---

## 📝 Changelog & Version Updates

### Version 2.1 (Current Production Release)
- **Interactive Terminal Prompt**: Added interactive prompt in `main.py` so clients can simply type `python3 main.py` and input stock, quantity, and drop limit directly.
- **Synchronized Setting Overrides**: Enabled automatic propagation of CLI/prompt parameters directly into the active strategy instance.
- **Full Unit & Integration Test Suite**: 26 tests implemented and passing with 100% test coverage.

### Version 2.0 (Live Execution & Any-Stock Engine)
- **Default LIVE Trading**: Changed system default to live order execution via Zerodha Kite Connect.
- **Limit Drop Strategy (`LimitDropStrategy`)**: Implemented automated stock purchase with candle drop limit sell (PERCENT, POINTS, PRICE) and dynamic trailing stop.
- **Dynamic Token Lookup with Local Caching**: Added instrument token resolver supporting any NSE/BSE stock symbol with disk caching (`data/instruments_NSE.json`).
- **Resilience Layer (`utils/resilience.py`)**: Integrated rate limiting (3 req/s for historical data), exponential backoff for network disconnects, and IST market hours validation.
- **Broker Order Verification**: Enhanced `OrderManager` to fetch `kite.order_history` to verify fills and capture broker rejection reasons cleanly.

### Version 1.0 (Initial Foundation)
- Initial KiteConnect wrapper and modular architecture.
- Abstract strategy base class and sample indicator strategy.
- Paper trading simulation and daily token generation script.
