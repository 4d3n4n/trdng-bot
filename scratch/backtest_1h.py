import sys
import os
import pandas as pd
import numpy as np
import ccxt
import time

sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

from config import Config
from strategies import QuantitativeStrategy

# We will fetch data from Binance public API
exchange = ccxt.binance({'enableRateLimit': True, 'options': {'defaultType': 'spot'}})
exchange.load_markets()

SYMBOL = "BTC/USDT"
# We want 60 days of 1H data (1440 candles) and 4H data (360 candles)
LIMIT_1H = 1440
LIMIT_4H = 360

def fetch_paginated(exchange, symbol, timeframe, limit):
    timeframe_ms = {"1h": 60*60*1000, "4h": 4*60*60*1000}[timeframe]
    all_ohlcv = []
    now = exchange.milliseconds()
    since = now - (limit * timeframe_ms)
    while len(all_ohlcv) < limit:
        chunk = exchange.fetch_ohlcv(symbol, timeframe, since=since, limit=1000)
        if not chunk:
            break
        all_ohlcv.extend(chunk)
        since = chunk[-1][0] + 1
        time.sleep(0.05)
    df = pd.DataFrame(all_ohlcv, columns=['timestamp', 'open', 'high', 'low', 'close', 'volume'])
    df['timestamp'] = pd.to_datetime(df['timestamp'], unit='ms')
    return df.tail(limit).reset_index(drop=True)

print("Fetching data...")
df_1h_raw = fetch_paginated(exchange, SYMBOL, "1h", LIMIT_1H)
df_4h_raw = fetch_paginated(exchange, SYMBOL, "4h", LIMIT_4H)

print("Adding indicators...")
df_1h = QuantitativeStrategy.add_indicators(df_1h_raw.copy(), timeframe="15m") # use 15m config to get MACD, RSI, etc.
df_4h = QuantitativeStrategy.add_indicators(df_4h_raw.copy(), timeframe="1h")  # use 1h config to get Supertrend, ADX, EMA_200

# Align datasets
ts_1h = df_1h['timestamp'].values
ts_4h = df_4h['timestamp'].values

# Backtest simple SL/TP grid search
sl_options = [1.5, 2.0, 2.5, 3.0]
tp_options = [2.0, 3.0, 4.0, 5.0]
min_score_options = [50, 60, 70]

best_ret = -999
best_params = None

for sl_mult in sl_options:
    for tp_mult in tp_options:
        for min_score in min_score_options:
            balance = 1000.0
            position = 0.0
            entry_price = 0.0
            sl_price = 0.0
            tp_price = 0.0
            invested = 0.0
            wins = 0
            losses = 0
            total_gain = 0.0
            total_loss = 0.0
            trades_count = 0
            
            # Loop through 1H candles
            for j in range(50, len(df_1h)):
                t_1h_val = ts_1h[j]
                candle_1h = df_1h.iloc[j]
                close = candle_1h['close']
                high = candle_1h['high']
                low = candle_1h['low']
                atr = candle_1h.get('ATRr_14')
                if not atr or np.isnan(atr):
                    continue
                
                if position > 0:
                    # Risk monitoring
                    if low <= sl_price:
                        gross = position * sl_price
                        fee = gross * 0.001
                        balance += gross - fee
                        pnl = (gross - fee) - invested
                        losses += 1
                        total_loss += abs(pnl)
                        position = 0.0
                    elif high >= tp_price:
                        gross = position * tp_price
                        fee = gross * 0.001
                        balance += gross - fee
                        pnl = (gross - fee) - invested
                        wins += 1
                        total_gain += pnl
                        position = 0.0
                else:
                    # Find corresponding 4H candle
                    k = np.searchsorted(ts_4h, t_1h_val, side='right') - 1
                    if k < 10:
                        continue
                    
                    a1h = df_1h.iloc[:j+1]
                    a4h = df_4h.iloc[:k+1]
                    
                    # Evaluate regime on 4H
                    regime = QuantitativeStrategy.detect_market_regime(a4h)
                    
                    if regime == 'UPTREND':
                        score, details = QuantitativeStrategy.calculate_quantitative_score(a1h, a4h)
                        trend_score = details.get('trend_score', 0)
                        
                        latest_exec = a1h.iloc[-2]
                        ema_50_exec = latest_exec.get('EMA_50')
                        close_exec = latest_exec['close']
                        
                        guards_passed = True
                        if trend_score < 13:
                            guards_passed = False
                        if ema_50_exec and close_exec < ema_50_exec:
                            guards_passed = False
                        if len(a1h) > 5:
                            ema_50_prev = a1h.iloc[-5].get('EMA_50')
                            if ema_50_exec and ema_50_prev and ema_50_exec < ema_50_prev:
                                guards_passed = False
                                
                        if guards_passed and score >= min_score:
                            entry_price = close
                            invested = balance * 0.90
                            buy_fee = invested * 0.001
                            position = (invested - buy_fee) / entry_price
                            balance -= invested
                            sl_price = entry_price - atr * sl_mult
                            tp_price = entry_price + atr * tp_mult
                            trades_count += 1
                            
            if position > 0:
                gross = position * df_1h.iloc[-1]['close']
                fee = gross * 0.001
                balance += gross - fee
                
            ret = (balance - 1000.0) / 1000.0 * 100
            if trades_count >= 3 and ret > best_ret:
                best_ret = ret
                best_params = (sl_mult, tp_mult, min_score, trades_count, wins)

if best_params:
    sl, tp, ms, trs, ws = best_params
    wr = ws / trs * 100 if trs > 0 else 0
    print(f"🥇 Best 1H Strategy Return: {best_ret:+.2f}% | SL={sl:.1f}, TP={tp:.1f}, MS={ms} | Trades: {trs} | WR: {wr:.1f}%")
else:
    print("❌ No profitable 1H strategy found.")
