import sys
import os
import pandas as pd
import numpy as np
import ccxt

sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

from config import Config
from strategies import QuantitativeStrategy
from scratch.optimize_btc_extended import create_public_exchange, fetch_paginated_data

exchange = create_public_exchange()
df_5m_raw = fetch_paginated_data(exchange, 'BTC/USDT', '5m', 17280)
df_1h_raw = fetch_paginated_data(exchange, 'BTC/USDT', '1h', 1440)
df_5m_indexed = df_5m_raw.set_index('timestamp')
df_15m_raw = df_5m_indexed.resample('15Min', origin='start_day').agg({
    'open': 'first', 'high': 'max', 'low': 'min', 'close': 'last', 'volume': 'sum'
}).dropna().reset_index()

# Add indicators
# Note: df_15m needs Supertrend, so we calculate it on 15m!
df_15m = df_15m_raw.copy()
df_15m.set_index('timestamp', inplace=True)
df_15m.ta.supertrend(length=7, multiplier=3, append=True)
df_15m.ta.atr(length=14, append=True)
df_15m.reset_index(inplace=True)

df_1h = QuantitativeStrategy.add_indicators(df_1h_raw.copy(), timeframe='1h')

ts_15m_arr = df_15m['timestamp'].values
ts_1h_arr = df_1h['timestamp'].values
close_15m = df_15m['close'].values
high_15m = df_15m['high'].values
low_15m = df_15m['low'].values
atr_15m = df_15m['ATRr_14'].values

# Supertrend columns
st_dir_col = 'SUPERTd_7_3.0'
if st_dir_col not in df_15m.columns:
    # Try to find supertrend column name
    st_cols = [c for c in df_15m.columns if 'SUPERTd' in c]
    if st_cols:
        st_dir_col = st_cols[0]
    else:
        print("Supertrend column not found!")
        sys.exit()

st_dir = df_15m[st_dir_col].values

# Backtest parameters
sl_mults = [1.5, 2.0, 2.5, 3.0]
tp_mults = [2.0, 3.0, 4.0, 5.0]

for sl_mult in sl_mults:
    for tp_mult in tp_mults:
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
        
        # Loop through 15m candles
        for j in range(15, len(df_15m)):
            t_15m = ts_15m_arr[j]
            close = close_15m[j]
            high = high_15m[j]
            low = low_15m[j]
            atr = atr_15m[j]
            
            if position > 0:
                # Check exit
                if low <= sl_price:
                    # SL hit
                    gross = position * sl_price
                    fee = gross * 0.001
                    balance += gross - fee
                    pnl = (gross - fee) - invested
                    losses += 1
                    total_loss += abs(pnl)
                    position = 0.0
                elif high >= tp_price:
                    # TP hit
                    gross = position * tp_price
                    fee = gross * 0.001
                    balance += gross - fee
                    pnl = (gross - fee) - invested
                    wins += 1
                    total_gain += pnl
                    position = 0.0
                elif st_dir[j] == -1 and st_dir[j-1] == 1:
                    # Supertrend turned bearish - exit at close
                    gross = position * close
                    fee = gross * 0.001
                    balance += gross - fee
                    pnl = (gross - fee) - invested
                    if pnl > 0:
                        wins += 1
                        total_gain += pnl
                    else:
                        losses += 1
                        total_loss += abs(pnl)
                    position = 0.0
            else:
                # Check entry
                # Supertrend turns bullish
                if st_dir[j] == 1 and st_dir[j-1] == -1:
                    # Trend filter on 1H
                    k = np.searchsorted(ts_1h_arr, t_15m, side='right') - 1
                    if k >= 0:
                        ema_200 = df_1h.iloc[k].get('EMA_200')
                        close_1h = df_1h.iloc[k]['close']
                        if ema_200 and close_1h > ema_200:
                            # Buy entry
                            entry_price = close
                            invested = balance * 0.90
                            buy_fee = invested * 0.001
                            position = (invested - buy_fee) / entry_price
                            balance -= invested
                            sl_price = entry_price - atr * sl_mult
                            tp_price = entry_price + atr * tp_mult
                            trades_count += 1
                            
        if position > 0:
            gross = position * close_15m[-1]
            fee = gross * 0.001
            balance += gross - fee
            
        ret = (balance - 1000.0) / 1000.0 * 100
        wr = wins / trades_count * 100 if trades_count > 0 else 0
        print(f"SL={sl_mult:.1f} | TP={tp_mult:.1f} | Return: {ret:+.2f}% | Trades: {trades_count} | WR: {wr:.1f}%")
