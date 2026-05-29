import sys
import os
import pandas as pd
import numpy as np
import time

# Add project root to path so we can import project files
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

from config import Config
from strategies import QuantitativeStrategy
from exchange_api import ExchangeAPI

def fetch_paginated_data(api, symbol, timeframe, limit):
    """Fetch OHLCV data in a paginated way to bypass the 1000 candle limit of Binance."""
    try:
        timeframe_ms = {
            "5m": 5 * 60 * 1000,
            "1h": 60 * 60 * 1000
        }[timeframe]
        
        all_ohlcv = []
        # Calculate since timestamp
        now = api.exchange.milliseconds()
        since = now - (limit * timeframe_ms)
        
        while len(all_ohlcv) < limit:
            chunk_limit = min(1000, limit - len(all_ohlcv))
            ohlcv = api.exchange.fetch_ohlcv(symbol, timeframe, since=since, limit=chunk_limit)
            if not ohlcv:
                break
            all_ohlcv.extend(ohlcv)
            since = ohlcv[-1][0] + 1
            # Slight sleep to respect rate limit
            time.sleep(0.1)
            
        df = pd.DataFrame(all_ohlcv, columns=['timestamp', 'open', 'high', 'low', 'close', 'volume'])
        df['timestamp'] = pd.to_datetime(df['timestamp'], unit='ms')
        return df.tail(limit).reset_index(drop=True)
    except Exception as e:
        print(f"Error fetching paginated data for {timeframe}: {e}")
        return None

def run_backtest(symbol, limit_5m=4032, limit_1h=1200):
    print("\n" + "="*55)
    print(f"🚀 HYBRID BACKTESTING (15m/5m): {symbol} (14 Days / {limit_5m} candles)")
    print("="*55)
    
    api = ExchangeAPI()
    
    print(f"Fetching historical data from Binance Testnet (Paginated)...")
    df_5m = fetch_paginated_data(api, symbol, "5m", limit_5m)
    df_1h = fetch_paginated_data(api, symbol, "1h", limit_1h)
    
    if df_5m is None or df_5m.empty or df_1h is None or df_1h.empty:
        print(f"❌ Error fetching backtest data for {symbol}. Skipping.")
        return
        
    print(f"Loaded {len(df_5m)} candles of 5m data.")
    print(f"Loaded {len(df_1h)} candles of 1h data.")
    
    # Resample 5m to 15m
    print("Resampling 5m data to 15m execution timeframe...")
    df_5m_indexed = df_5m.set_index('timestamp')
    df_15m = df_5m_indexed.resample('15Min', origin='start_day').agg({
        'open': 'first',
        'high': 'max',
        'low': 'min',
        'close': 'last',
        'volume': 'sum'
    }).dropna().reset_index()
    
    # Calculate indicators
    print("Calculating technical indicators...")
    df_5m = QuantitativeStrategy.add_indicators(df_5m, timeframe="5m")
    df_15m = QuantitativeStrategy.add_indicators(df_15m, timeframe="15m")
    df_1h = QuantitativeStrategy.add_indicators(df_1h, timeframe="1h")
    
    # Backtest parameters
    initial_balance = 1000.0  # USDT
    balance = initial_balance
    position = 0.0            # Crypto quantity
    entry_price = 0.0
    sl_price = 0.0
    tp_price = 0.0
    highest_price_reached = 0.0
    breakeven_active = False
    last_signal_timestamp = None
    last_sl_timestamp = None
    
    trades = []
    
    # Simulation loop (iterates on 5m candles for monitoring and executions)
    for i in range(50, len(df_5m)):
        candle_5m = df_5m.iloc[i]
        timestamp_5m = candle_5m['timestamp']
        current_close = candle_5m['close']
        current_high = candle_5m['high']
        current_low = candle_5m['low']
        
        # Filter 15m and 1h data dynamically to match real-time constraint (no lookahead bias)
        available_15m = df_15m[df_15m['timestamp'] + pd.Timedelta(minutes=15) <= timestamp_5m].copy()
        available_1h = df_1h[df_1h['timestamp'] + pd.Timedelta(hours=1) <= timestamp_5m].copy()
        
        if len(available_15m) < 15 or len(available_1h) < 10:
            continue
            
        # Get ATR on 15m execution timeframe
        atr_col = f"ATRr_{Config.ATR_PERIOD}"
        atr = available_15m.iloc[-1].get(atr_col)
        if not atr or np.isnan(atr):
            continue
            
        # Append dummy rows for the currently open candles to match the live bot's iloc[-2] behavior
        current_15m_start = timestamp_5m.floor('15Min')
        dummy_15m = pd.DataFrame([{
            'timestamp': current_15m_start,
            'open': current_close,
            'high': current_close,
            'low': current_close,
            'close': current_close,
            'volume': 0.0
        }])
        available_15m = pd.concat([available_15m, dummy_15m], ignore_index=True)
        
        current_1h_start = timestamp_5m.floor('1h')
        dummy_1h = pd.DataFrame([{
            'timestamp': current_1h_start,
            'open': current_close,
            'high': current_close,
            'low': current_close,
            'close': current_close,
            'volume': 0.0
        }])
        available_1h = pd.concat([available_1h, dummy_1h], ignore_index=True)

        # If holding a position, monitor SL/TP every 5 minutes and update trailing stops
        if position > 0:
            highest_price_reached = max(highest_price_reached, current_high)
            
            # A. Check Breakeven Trigger
            if not breakeven_active:
                breakeven_trigger_price = entry_price + (Config.BREAKEVEN_ATR_TRIGGER * atr)
                if current_high >= breakeven_trigger_price:
                    breakeven_active = True
                    sl_price = entry_price
            
            # B. Check Trailing Stop (active only when in profit/breakeven)
            if breakeven_active:
                calculated_trailing_sl = highest_price_reached - (Config.TRAILING_STOP_ATR_MULTIPLIER * atr)
                if calculated_trailing_sl > sl_price:
                    sl_price = calculated_trailing_sl
            
            # C. Check exits
            if current_low <= sl_price:
                # Trigger Stop Loss
                exit_price = sl_price
                gross_return = position * exit_price
                sell_fee = gross_return * 0.001
                net_return = gross_return - sell_fee
                balance += net_return
                pnl = net_return - invested
                pnl_pct = pnl / invested * 100
                
                trades.append({
                    "type": "STOP_LOSS" if not breakeven_active else "TRAILING_STOP",
                    "entry_time": entry_time,
                    "exit_time": timestamp_5m,
                    "entry_price": entry_price,
                    "exit_price": exit_price,
                    "pnl": pnl,
                    "pnl_pct": pnl_pct,
                    "win": pnl > 0
                })
                
                last_sl_timestamp = timestamp_5m
                position = 0.0
                continue
                
            elif current_high >= tp_price:
                # Trigger Take Profit
                exit_price = tp_price
                gross_return = position * exit_price
                sell_fee = gross_return * 0.001
                net_return = gross_return - sell_fee
                balance += net_return
                pnl = net_return - invested
                pnl_pct = pnl / invested * 100
                
                trades.append({
                    "type": "TAKE_PROFIT",
                    "entry_time": entry_time,
                    "exit_time": timestamp_5m,
                    "entry_price": entry_price,
                    "exit_price": exit_price,
                    "pnl": pnl,
                    "pnl_pct": pnl_pct,
                    "win": True
                })
                
                position = 0.0
                continue
                
        # If no position, evaluate buy signals only when a new 15m candle closes
        else:
            latest_15m_ts = available_15m.iloc[-1]['timestamp']
            
            if latest_15m_ts != last_signal_timestamp:
                in_cooldown = False
                if last_sl_timestamp is not None:
                    elapsed_cooldown = (timestamp_5m - last_sl_timestamp).total_seconds()
                    if elapsed_cooldown < Config.COOLDOWN_AFTER_SL_SEC:
                        in_cooldown = True
                
                if not in_cooldown:
                    signal = QuantitativeStrategy.generate_signals(available_15m, available_1h)
                    
                    if signal == 'BUY':
                        entry_price = current_close
                        entry_time = timestamp_5m
                        highest_price_reached = entry_price
                        breakeven_active = False
                        
                        # Sizing (90% allocation)
                        invested = balance * Config.TRADE_ALLOCATION_PCT
                        buy_fee = invested * 0.001
                        position = (invested - buy_fee) / entry_price
                        balance -= invested
                        
                        # Initial SL and TP based on 15m ATR
                        sl_price = entry_price - (atr * Config.STOP_LOSS_ATR_MULTIPLIER)
                        tp_price = entry_price + (atr * Config.TAKE_PROFIT_ATR_MULTIPLIER)
                        
                last_signal_timestamp = latest_15m_ts

    # Compile results
    print("-"*55)
    print(f"📊 RESULTS FOR {symbol}")
    print("-"*55)
    print(f"Initial Balance: {initial_balance:.2f} USDT")
    
    final_equity = balance + (position * df_5m.iloc[-1]['close'])
    print(f"Final Balance/Equity: {final_equity:.2f} USDT")
    print(f"Total Return: {((final_equity - initial_balance)/initial_balance)*100:.2f}%")
    print(f"Total Trades: {len(trades)}")
    
    if len(trades) > 0:
        wins = [t for t in trades if t["win"]]
        win_rate = len(wins) / len(trades) * 100
        print(f"Win Rate (Gross): {win_rate:.2f}%")
        
        # Calculate Win Rate excluding exact breakeven 0% trades
        significant_trades = [t for t in trades if abs(t["pnl_pct"]) > 0.005]
        if significant_trades:
            sig_wins = [t for t in significant_trades if t["win"]]
            sig_win_rate = len(sig_wins) / len(significant_trades) * 100
            print(f"Win Rate (Excl. Breakevens): {sig_win_rate:.2f}%")
        
        losses = [t for t in trades if not t["win"]]
        total_gains = sum([t["pnl"] for t in wins])
        total_losses = abs(sum([t["pnl"] for t in losses]))
        
        profit_factor = total_gains / total_losses if total_losses > 0 else float('inf')
        print(f"Profit Factor: {profit_factor:.2f}")
        print(f"Wins: {len(wins)} | Losses/Breakevens: {len(losses)}")
        
        print("\nDetail of Trades:")
        for idx, t in enumerate(trades):
            status = "✅ WIN" if t["win"] else "❌ LOSS/BE"
            print(f"Trade #{idx+1}: {t['type']} | Entry: {t['entry_price']:.1f} | Exit: {t['exit_price']:.1f} | PnL: {t['pnl_pct']:.2f}% | {status}")
    else:
        print("Win Rate: N/A (0 trades)")
    print("="*55)

if __name__ == "__main__":
    # Test all 4 cryptos for the last 2 weeks (4032 candles of 5m)
    symbols = ["BTC/USDT", "ETH/USDT", "SUI/USDT", "SOL/USDT"]
    for s in symbols:
        run_backtest(s, limit_5m=4032, limit_1h=1200)
