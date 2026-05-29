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

df_5m = QuantitativeStrategy.add_indicators(df_5m_raw.copy(), timeframe='5m')
df_15m = QuantitativeStrategy.add_indicators(df_15m_raw.copy(), timeframe='15m')
df_1h = QuantitativeStrategy.add_indicators(df_1h_raw.copy(), timeframe='1h')

ts_15m_arr = df_15m['timestamp'].values
ts_1h_arr = df_1h['timestamp'].values
close_15m = df_15m['close'].values

# Pre-compute signals
signals = []
for j in range(15, len(df_15m) - 96): # leave room for 24h forward returns (96 candles of 15m)
    t_15m = ts_15m_arr[j]
    k = np.searchsorted(ts_1h_arr, t_15m, side='right') - 1
    if k < 10:
        continue
    a15 = df_15m.iloc[:j+1]
    a1h = df_1h.iloc[:k+1]
    regime = QuantitativeStrategy.detect_market_regime(a1h)
    
    is_buy = False
    # Test UPTREND signal with default threshold (50)
    if regime == 'UPTREND':
        score, details = QuantitativeStrategy.calculate_quantitative_score(a15, a1h)
        trend_score = details.get('trend_score', 0)
        latest_exec = a15.iloc[-2]
        ema_50_exec = latest_exec.get('EMA_50')
        close_exec = latest_exec['close']
        guards_passed = True
        if trend_score < 13:
            guards_passed = False
        if ema_50_exec and close_exec < ema_50_exec:
            guards_passed = False
        if len(a15) > 5:
            ema_50_prev = a15.iloc[-5].get('EMA_50')
            if ema_50_exec and ema_50_prev and ema_50_exec < ema_50_prev:
                guards_passed = False
        if guards_passed and score >= 60: # let's test score threshold of 60
            is_buy = True
            
    # Test RANGE signal
    elif regime == 'RANGE':
        direction, score, _ = QuantitativeStrategy.calculate_range_score(a15, a1h)
        if direction == 'LONG' and score >= 35: # range threshold 35
            is_buy = True
            
    if is_buy:
        signals.append({
            'index': j,
            'timestamp': t_15m,
            'regime': regime,
            'price': close_15m[j]
        })

print(f"Total BUY_LONG signals found: {len(signals)}")
if not signals:
    sys.exit()

df_sigs = pd.DataFrame(signals)

# Calculate forward returns for 1h, 2h, 4h, 8h, 12h, 24h
# On 15m timeframe, these correspond to 4, 8, 16, 32, 48, 96 candles
horizons = {
    '1h': 4,
    '2h': 8,
    '4h': 16,
    '8h': 32,
    '12h': 48,
    '24h': 96
}

for name, shift in horizons.items():
    rets = []
    for sig in signals:
        idx = sig['index']
        entry_price = sig['price']
        exit_price = close_15m[idx + shift]
        ret = (exit_price - entry_price) / entry_price * 100
        rets.append(ret)
    
    rets = np.array(rets)
    win_rate = np.sum(rets > 0) / len(rets) * 100
    avg_ret = np.mean(rets)
    print(f"Horizon {name:<3} ({shift:>2} candles) | Avg Return: {avg_ret:+.3f}% | Win Rate: {win_rate:.1f}%")
