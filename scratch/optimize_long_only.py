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
            time.sleep(0.05)
        df = pd.DataFrame(all_ohlcv, columns=['timestamp', 'open', 'high', 'low', 'close', 'volume'])
        df['timestamp'] = pd.to_datetime(df['timestamp'], unit='ms')
        return df.tail(limit).reset_index(drop=True)
    except Exception as e:
        return None

def run_backtest_with_params(df_5m, df_15m, df_1h, sl_mult, tp_mult, be_trigger_mult, trailing_mult):
    initial_balance = 1000.0
    balance = initial_balance
    position = 0.0
    position_dir = None
    entry_price = 0.0
    sl_price = 0.0
    tp_price = 0.0
    highest_price_reached = 0.0
    breakeven_active = False
    last_signal_timestamp = None
    last_sl_timestamp = None
    invested = 0.0
    entry_time = None
    trades = []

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

        # Alignment dummy rows
        current_15m_start = timestamp_5m.floor('15Min')
        dummy_15m = pd.DataFrame([{'timestamp': current_15m_start, 'open': current_close, 'high': current_close, 'low': current_close, 'close': current_close, 'volume': 0.0}])
        available_15m = pd.concat([available_15m, dummy_15m], ignore_index=True)

        current_1h_start = timestamp_5m.floor('1h')
        dummy_1h = pd.DataFrame([{'timestamp': current_1h_start, 'open': current_close, 'high': current_close, 'low': current_close, 'close': current_close, 'volume': 0.0}])
        available_1h = pd.concat([available_1h, dummy_1h], ignore_index=True)

        # Monitoring
        if position > 0:
            highest_price_reached = max(highest_price_reached, current_high)

            if not breakeven_active:
                be_trigger = entry_price + (be_trigger_mult * atr)
                if current_high >= be_trigger:
                    breakeven_active = True
                    sl_price = entry_price * 1.0022  # Cover fees

            if breakeven_active:
                trailing_sl = highest_price_reached - (trailing_mult * atr)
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
                trades.append(pnl > 0)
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
                trades.append(True)
                position = 0.0
                position_dir = None
                continue

        # Signal
        else:
            latest_15m_ts = available_15m.iloc[-1]['timestamp']
            if latest_15m_ts != last_signal_timestamp:
                in_cooldown = False
                if last_sl_timestamp is not None:
                    elapsed = (timestamp_5m - last_sl_timestamp).total_seconds()
                    if elapsed < Config.COOLDOWN_AFTER_SL_SEC:
                        in_cooldown = True

                if not in_cooldown:
                    # Regime Long-Only Filtered logic: only buy if signal is BUY_LONG (which requires UPTREND or RANGE)
                    signal = QuantitativeStrategy.generate_signals(available_15m, available_1h, regime_mode=True)
                    if signal == 'BUY_LONG':
                        entry_price = current_close
                        entry_time = timestamp_5m
                        highest_price_reached = entry_price
                        breakeven_active = False
                        position_dir = 'LONG'
                        invested = balance * Config.TRADE_ALLOCATION_PCT
                        buy_fee = invested * 0.001
                        position = (invested - buy_fee) / entry_price
                        balance -= invested
                        sl_price = entry_price - (atr * sl_mult)
                        tp_price = entry_price + (atr * tp_mult)

                last_signal_timestamp = latest_15m_ts

    if position > 0:
        last_close = df_5m.iloc[-1]['close']
        gross = position * last_close
        fee = gross * 0.001
        balance += (gross - fee)

    final_equity = balance
    total_return = (final_equity - initial_balance) / initial_balance * 100
    win_rate = (sum(trades) / len(trades) * 100) if trades else 0.0
    return total_return, len(trades), win_rate

def main():
    api = ExchangeAPI()
    symbols = ["BTC/USDT", "ETH/USDT", "SOL/USDT"]
    
    print("Fetching historical data for optimization...")
    data = {}
    for s in symbols:
        df_5m = fetch_paginated_data(api, s, "5m", 4032)
        df_1h = fetch_paginated_data(api, s, "1h", 1200)
        if df_5m is None or df_1h is None:
            print(f"Failed to fetch data for {s}")
            return
        
        # Resample
        df_5m_indexed = df_5m.set_index('timestamp')
        df_15m = df_5m_indexed.resample('15Min', origin='start_day').agg({
            'open': 'first', 'high': 'max', 'low': 'min', 'close': 'last', 'volume': 'sum'
        }).dropna().reset_index()

        df_5m = QuantitativeStrategy.add_indicators(df_5m, timeframe="5m")
        df_15m = QuantitativeStrategy.add_indicators(df_15m, timeframe="15m")
        df_1h = QuantitativeStrategy.add_indicators(df_1h, timeframe="1h")
        data[s] = (df_5m, df_15m, df_1h)

    # Grid search parameters
    sl_options = [1.2, 1.5, 1.8]
    tp_options = [1.5, 2.0, 2.5, 3.0]
    be_options = [0.8, 1.0, 1.2, 1.5]
    trailing_options = [1.0, 1.2, 1.5, 1.8]

    best_score = -999.0
    best_params = None
    results = []

    print("Running Grid Search optimization...")
    # To keep it fast, we can sample or search systematically
    total_iterations = len(sl_options) * len(tp_options) * len(be_options) * len(trailing_options)
    print(f"Total iterations to test: {total_iterations}")
    
    count = 0
    for sl in sl_options:
        for tp in tp_options:
            for be in be_options:
                for tr in trailing_options:
                    # Run on all 3 symbols and compute average return
                    symbol_returns = []
                    symbol_trades = []
                    for s in symbols:
                        df_5m, df_15m, df_1h = data[s]
                        ret, num_trades, wr = run_backtest_with_params(df_5m, df_15m, df_1h, sl, tp, be, tr)
                        symbol_returns.append(ret)
                        symbol_trades.append(num_trades)
                    
                    avg_return = np.mean(symbol_returns)
                    total_trades = sum(symbol_trades)
                    results.append((avg_return, total_trades, sl, tp, be, tr, symbol_returns))
                    
                    if avg_return > best_score and total_trades > 3:
                        best_score = avg_return
                        best_params = (sl, tp, be, tr, symbol_returns)
                    
                    count += 1
                    if count % 20 == 0:
                        print(f"Progress: {count}/{total_iterations} | Current Best Avg Return: {best_score:+.2f}%")

    print("\n" + "="*50)
    print("🏆 BEST PARAMETERS FOUND FOR SPOT LONG-ONLY FILTERED:")
    print("="*50)
    print(f"Stop Loss ATR Multiplier   : {best_params[0]}")
    print(f"Take Profit ATR Multiplier : {best_params[1]}")
    print(f"Breakeven ATR Trigger      : {best_params[2]}")
    print(f"Trailing Stop ATR Mult     : {best_params[3]}")
    print(f"Average Return             : {best_score:+.2f}%")
    print(f"Individual Returns         :")
    for s, ret in zip(symbols, best_params[4]):
        print(f"  - {s}: {ret:+.2f}%")
    print("="*50)

if __name__ == "__main__":
    main()
