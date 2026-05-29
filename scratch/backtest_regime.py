"""
Backtest script with Market Regime Detection + Long & Short support.
Compares regime-aware performance against Long-only baseline.
"""
import sys
import os
import pandas as pd
import numpy as np
import time

sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

from config import Config
from strategies import QuantitativeStrategy
from exchange_api import ExchangeAPI


def fetch_paginated_data(api, symbol, timeframe, limit):
    """Fetch OHLCV data in a paginated way to bypass the 1000 candle limit."""
    try:
        timeframe_ms = {"5m": 5 * 60 * 1000, "1h": 60 * 60 * 1000}[timeframe]
        all_ohlcv = []
        now = api.exchange.milliseconds()
        since = now - (limit * timeframe_ms)
        while len(all_ohlcv) < limit:
            chunk_limit = min(1000, limit - len(all_ohlcv))
            ohlcv = api.exchange.fetch_ohlcv(symbol, timeframe, since=since, limit=chunk_limit)
            if not ohlcv:
                break
            all_ohlcv.extend(ohlcv)
            since = ohlcv[-1][0] + 1
            time.sleep(0.1)
        df = pd.DataFrame(all_ohlcv, columns=['timestamp', 'open', 'high', 'low', 'close', 'volume'])
        df['timestamp'] = pd.to_datetime(df['timestamp'], unit='ms')
        return df.tail(limit).reset_index(drop=True)
    except Exception as e:
        print(f"Error fetching paginated data for {timeframe}: {e}")
        return None


def run_backtest(symbol, regime_mode=True, allow_shorts=True, limit_5m=4032, limit_1h=1200):
    if regime_mode:
        mode_label = "REGIME (Long+Short)" if allow_shorts else "REGIME (Long-Only Filtered)"
    else:
        mode_label = "LONG-ONLY (Baseline)"
    print("\n" + "=" * 65)
    print(f"🚀 BACKTEST [{mode_label}]: {symbol} (14 Days)")
    print("=" * 65)

    api = ExchangeAPI()

    print(f"Fetching historical data...")
    df_5m = fetch_paginated_data(api, symbol, "5m", limit_5m)
    df_1h = fetch_paginated_data(api, symbol, "1h", limit_1h)

    if df_5m is None or df_5m.empty or df_1h is None or df_1h.empty:
        print(f"❌ Error fetching data for {symbol}. Skipping.")
        return None

    print(f"Loaded {len(df_5m)} candles of 5m data, {len(df_1h)} candles of 1h data.")

    # Resample 5m to 15m
    df_5m_indexed = df_5m.set_index('timestamp')
    df_15m = df_5m_indexed.resample('15Min', origin='start_day').agg({
        'open': 'first', 'high': 'max', 'low': 'min', 'close': 'last', 'volume': 'sum'
    }).dropna().reset_index()

    # Indicators
    df_5m = QuantitativeStrategy.add_indicators(df_5m, timeframe="5m")
    df_15m = QuantitativeStrategy.add_indicators(df_15m, timeframe="15m")
    df_1h = QuantitativeStrategy.add_indicators(df_1h, timeframe="1h")

    # ============ Backtest State ============
    initial_balance = 1000.0
    balance = initial_balance
    position = 0.0          # Positive for LONG qty, negative notional not used; we track direction separately
    position_dir = None     # 'LONG' or 'SHORT'
    entry_price = 0.0
    sl_price = 0.0
    tp_price = 0.0
    highest_price_reached = 0.0
    lowest_price_reached = 999999999.0
    breakeven_active = False
    last_signal_timestamp = None
    last_sl_timestamp = None
    invested = 0.0
    entry_time = None

    trades = []
    regime_log = {'UPTREND': 0, 'DOWNTREND': 0, 'RANGE': 0}

    for i in range(50, len(df_5m)):
        candle_5m = df_5m.iloc[i]
        timestamp_5m = candle_5m['timestamp']
        current_close = candle_5m['close']
        current_high = candle_5m['high']
        current_low = candle_5m['low']

        available_15m = df_15m[df_15m['timestamp'] + pd.Timedelta(minutes=15) <= timestamp_5m].copy()
        available_1h = df_1h[df_1h['timestamp'] + pd.Timedelta(hours=1) <= timestamp_5m].copy()

        if len(available_15m) < 15 or len(available_1h) < 10:
            continue

        atr_col = f"ATRr_{Config.ATR_PERIOD}"
        atr = available_15m.iloc[-1].get(atr_col)
        if not atr or np.isnan(atr):
            continue

        # Append dummy rows for open candle alignment
        current_15m_start = timestamp_5m.floor('15Min')
        dummy_15m = pd.DataFrame([{
            'timestamp': current_15m_start, 'open': current_close, 'high': current_close,
            'low': current_close, 'close': current_close, 'volume': 0.0
        }])
        available_15m = pd.concat([available_15m, dummy_15m], ignore_index=True)

        current_1h_start = timestamp_5m.floor('1h')
        dummy_1h = pd.DataFrame([{
            'timestamp': current_1h_start, 'open': current_close, 'high': current_close,
            'low': current_close, 'close': current_close, 'volume': 0.0
        }])
        available_1h = pd.concat([available_1h, dummy_1h], ignore_index=True)

        # ============ POSITION MONITORING ============
        if position > 0:
            if position_dir == 'LONG':
                # ---------- LONG monitoring ----------
                highest_price_reached = max(highest_price_reached, current_high)

                if not breakeven_active:
                    be_trigger = entry_price + (Config.BREAKEVEN_ATR_TRIGGER * atr)
                    if current_high >= be_trigger:
                        breakeven_active = True
                        sl_price = entry_price * 1.0022  # Cover fees on breakeven

                if breakeven_active:
                    trailing_sl = highest_price_reached - (Config.TRAILING_STOP_ATR_MULTIPLIER * atr)
                    if trailing_sl > sl_price:
                        sl_price = trailing_sl

                # Check SL
                if current_low <= sl_price:
                    exit_price = sl_price
                    gross = position * exit_price
                    fee = gross * 0.001
                    net = gross - fee
                    balance += net
                    pnl = net - invested
                    pnl_pct = pnl / invested * 100
                    trades.append({
                        "direction": "LONG",
                        "type": "STOP_LOSS" if not breakeven_active else "TRAILING_STOP",
                        "entry_time": entry_time, "exit_time": timestamp_5m,
                        "entry_price": entry_price, "exit_price": exit_price,
                        "pnl": pnl, "pnl_pct": pnl_pct, "win": pnl > 0
                    })
                    last_sl_timestamp = timestamp_5m
                    position = 0.0
                    position_dir = None
                    continue

                # Check TP
                if current_high >= tp_price:
                    exit_price = tp_price
                    gross = position * exit_price
                    fee = gross * 0.001
                    net = gross - fee
                    balance += net
                    pnl = net - invested
                    pnl_pct = pnl / invested * 100
                    trades.append({
                        "direction": "LONG", "type": "TAKE_PROFIT",
                        "entry_time": entry_time, "exit_time": timestamp_5m,
                        "entry_price": entry_price, "exit_price": exit_price,
                        "pnl": pnl, "pnl_pct": pnl_pct, "win": True
                    })
                    position = 0.0
                    position_dir = None
                    continue

            elif position_dir == 'SHORT':
                # ---------- SHORT monitoring ----------
                lowest_price_reached = min(lowest_price_reached, current_low)

                if not breakeven_active:
                    be_trigger = entry_price - (Config.BREAKEVEN_ATR_TRIGGER * atr)
                    if current_low <= be_trigger:
                        breakeven_active = True
                        sl_price = entry_price * 1.0022  # Breakeven SL for short = ABOVE entry (cover fees)

                if breakeven_active:
                    # For shorts, trailing SL tracks downward from the lowest price reached
                    trailing_sl = lowest_price_reached + (Config.TRAILING_STOP_ATR_MULTIPLIER * atr)
                    # Only update if trailing is LOWER than current SL (tightening the stop)
                    if trailing_sl < sl_price:
                        sl_price = trailing_sl

                # Check SL (for short: price goes UP past SL)
                if current_high >= sl_price:
                    exit_price = sl_price
                    # Short PnL: profit when price drops
                    price_diff = entry_price - exit_price
                    gross_pnl = position * price_diff  # position is notional_qty
                    fee = position * exit_price * 0.001
                    net_pnl = gross_pnl - fee
                    balance += invested + net_pnl
                    pnl_pct = net_pnl / invested * 100
                    trades.append({
                        "direction": "SHORT",
                        "type": "STOP_LOSS" if not breakeven_active else "TRAILING_STOP",
                        "entry_time": entry_time, "exit_time": timestamp_5m,
                        "entry_price": entry_price, "exit_price": exit_price,
                        "pnl": net_pnl, "pnl_pct": pnl_pct, "win": net_pnl > 0
                    })
                    last_sl_timestamp = timestamp_5m
                    position = 0.0
                    position_dir = None
                    continue

                # Check TP (for short: price goes DOWN past TP)
                if current_low <= tp_price:
                    exit_price = tp_price
                    price_diff = entry_price - exit_price
                    gross_pnl = position * price_diff
                    fee = position * exit_price * 0.001
                    net_pnl = gross_pnl - fee
                    balance += invested + net_pnl
                    pnl_pct = net_pnl / invested * 100
                    trades.append({
                        "direction": "SHORT", "type": "TAKE_PROFIT",
                        "entry_time": entry_time, "exit_time": timestamp_5m,
                        "entry_price": entry_price, "exit_price": exit_price,
                        "pnl": net_pnl, "pnl_pct": pnl_pct, "win": True
                    })
                    position = 0.0
                    position_dir = None
                    continue

        # ============ SIGNAL EVALUATION (no position) ============
        else:
            latest_15m_ts = available_15m.iloc[-1]['timestamp']
            if latest_15m_ts != last_signal_timestamp:
                in_cooldown = False
                if last_sl_timestamp is not None:
                    elapsed = (timestamp_5m - last_sl_timestamp).total_seconds()
                    if elapsed < Config.COOLDOWN_AFTER_SL_SEC:
                        in_cooldown = True

                if not in_cooldown:
                    signal = QuantitativeStrategy.generate_signals(
                        available_15m, available_1h, regime_mode=regime_mode
                    )

                    # Track regime for stats
                    if regime_mode:
                        regime = QuantitativeStrategy.detect_market_regime(available_1h)
                        regime_log[regime] = regime_log.get(regime, 0) + 1

                    if signal in ('BUY', 'BUY_LONG'):
                        entry_price = current_close
                        entry_time = timestamp_5m
                        highest_price_reached = entry_price
                        lowest_price_reached = entry_price
                        breakeven_active = False
                        position_dir = 'LONG'
                        invested = balance * Config.TRADE_ALLOCATION_PCT
                        buy_fee = invested * 0.001
                        position = (invested - buy_fee) / entry_price
                        balance -= invested
                        sl_price = entry_price - (atr * Config.STOP_LOSS_ATR_MULTIPLIER)
                        tp_price = entry_price + (atr * Config.TAKE_PROFIT_ATR_MULTIPLIER)

                    elif signal == 'SELL_SHORT':
                        if allow_shorts:
                            entry_price = current_close
                            entry_time = timestamp_5m
                            highest_price_reached = entry_price
                            lowest_price_reached = entry_price
                            breakeven_active = False
                            position_dir = 'SHORT'
                            invested = balance * Config.TRADE_ALLOCATION_PCT
                            sell_fee = invested * 0.001
                            position = (invested - sell_fee) / entry_price
                            balance -= invested
                            sl_price = entry_price + (atr * Config.STOP_LOSS_ATR_MULTIPLIER)  # SL above for short
                            tp_price = entry_price - (atr * Config.TAKE_PROFIT_ATR_MULTIPLIER)  # TP below for short

                last_signal_timestamp = latest_15m_ts

    # ============ RESULTS ============
    # Close any remaining open position at market
    if position > 0:
        last_close = df_5m.iloc[-1]['close']
        if position_dir == 'LONG':
            gross = position * last_close
            fee = gross * 0.001
            net = gross - fee
            balance += net
        elif position_dir == 'SHORT':
            price_diff = entry_price - last_close
            gross_pnl = position * price_diff
            fee = position * last_close * 0.001
            net_pnl = gross_pnl - fee
            balance += invested + net_pnl
        position = 0.0

    final_equity = balance
    total_return = (final_equity - initial_balance) / initial_balance * 100

    print("-" * 65)
    print(f"📊 RESULTS [{mode_label}]: {symbol}")
    print("-" * 65)
    print(f"Initial Balance: {initial_balance:.2f} USDT")
    print(f"Final Equity:    {final_equity:.2f} USDT")
    print(f"Total Return:    {total_return:+.2f}%")
    print(f"Total Trades:    {len(trades)}")

    long_trades = [t for t in trades if t.get("direction") == "LONG"]
    short_trades = [t for t in trades if t.get("direction") == "SHORT"]
    print(f"  ├─ Long Trades:  {len(long_trades)}")
    print(f"  └─ Short Trades: {len(short_trades)}")

    if regime_mode and regime_log:
        total_evals = sum(regime_log.values())
        if total_evals > 0:
            print(f"\n📈 Regime Distribution:")
            for r, c in regime_log.items():
                print(f"  {r:12s}: {c:5d} candles ({c/total_evals*100:.1f}%)")

    if len(trades) > 0:
        wins = [t for t in trades if t["win"]]
        losses = [t for t in trades if not t["win"]]
        win_rate = len(wins) / len(trades) * 100

        total_gains = sum(t["pnl"] for t in wins)
        total_losses = abs(sum(t["pnl"] for t in losses))
        profit_factor = total_gains / total_losses if total_losses > 0 else float('inf')

        print(f"\nWin Rate:        {win_rate:.2f}%")
        print(f"Profit Factor:   {profit_factor:.2f}")
        print(f"Wins: {len(wins)} | Losses: {len(losses)}")

        print("\nDetail of Trades:")
        for idx, t in enumerate(trades):
            d = t.get("direction", "?")
            status = "✅ WIN" if t["win"] else "❌ LOSS"
            arrow = "🟢" if d == "LONG" else "🔴"
            print(f"  {arrow} #{idx+1} {d:5s} | {t['type']:14s} | Entry: {t['entry_price']:.2f} → Exit: {t['exit_price']:.2f} | PnL: {t['pnl_pct']:+.2f}% | {status}")

    else:
        print("Win Rate: N/A (0 trades)")

    print("=" * 65)

    return {
        "symbol": symbol,
        "mode": mode_label,
        "trades": len(trades),
        "long_trades": len(long_trades),
        "short_trades": len(short_trades),
        "return": total_return,
        "win_rate": len([t for t in trades if t["win"]]) / len(trades) * 100 if trades else 0,
        "profit_factor": profit_factor if trades else 0,
    }


if __name__ == "__main__":
    symbols = ["BTC/USDT", "ETH/USDT", "SUI/USDT", "SOL/USDT"]
    results = []

    for s in symbols:
        # Run Long-only baseline
        r1 = run_backtest(s, regime_mode=False, allow_shorts=False, limit_5m=4032, limit_1h=1200)
        if r1:
            results.append(r1)

        # Run Regime-filtered Long-only (Spot compatible)
        r2 = run_backtest(s, regime_mode=True, allow_shorts=False, limit_5m=4032, limit_1h=1200)
        if r2:
            results.append(r2)

        # Run Regime-aware (Long + Short)
        r3 = run_backtest(s, regime_mode=True, allow_shorts=True, limit_5m=4032, limit_1h=1200)
        if r3:
            results.append(r3)

    # ============ COMPARISON TABLE ============
    print("\n\n" + "=" * 90)
    print("📊 COMPARAISON FINALE : Long-Only vs Regime (Long+Short)")
    print("=" * 90)
    print(f"{'Crypto':<12} {'Mode':<28} {'Trades':>7} {'Long':>5} {'Short':>6} {'Return':>9} {'WR':>7} {'PF':>6}")
    print("-" * 90)

    for r in results:
        print(f"{r['symbol']:<12} {r['mode']:<28} {r['trades']:>7} {r['long_trades']:>5} {r['short_trades']:>6} {r['return']:>+8.2f}% {r['win_rate']:>6.1f}% {r['profit_factor']:>6.2f}")

    print("=" * 90)
