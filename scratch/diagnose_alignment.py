import sys
import os
import pandas as pd
import numpy as np
import ccxt

sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

from config import Config
from strategies import QuantitativeStrategy

exchange = ccxt.binance({'enableRateLimit': True, 'options': {'defaultType': 'spot'}})
exchange.load_markets()

print("Fetching raw data...")
df_5m_raw = exchange.fetch_ohlcv("BTC/USDT", "5m", limit=17280)
df_1h_raw = exchange.fetch_ohlcv("BTC/USDT", "1h", limit=1440)

df_5m_raw = pd.DataFrame(df_5m_raw, columns=['timestamp', 'open', 'high', 'low', 'close', 'volume'])
df_5m_raw['timestamp'] = pd.to_datetime(df_5m_raw['timestamp'], unit='ms')

df_1h_raw = pd.DataFrame(df_1h_raw, columns=['timestamp', 'open', 'high', 'low', 'close', 'volume'])
df_1h_raw['timestamp'] = pd.to_datetime(df_1h_raw['timestamp'], unit='ms')

# Resample
df_5m_indexed = df_5m_raw.set_index('timestamp')
df_15m_raw = df_5m_indexed.resample('15Min', origin='start_day').agg({
    'open': 'first', 'high': 'max', 'low': 'min', 'close': 'last', 'volume': 'sum'
}).dropna().reset_index()

print("Raw lengths:")
print(f"  5m : {len(df_5m_raw)}")
print(f"  15m: {len(df_15m_raw)}")
print(f"  1h : {len(df_1h_raw)}")

print("\nAdding indicators...")
df_5m = QuantitativeStrategy.add_indicators(df_5m_raw.copy(), timeframe="5m")
df_15m = QuantitativeStrategy.add_indicators(df_15m_raw.copy(), timeframe="15m")
df_1h = QuantitativeStrategy.add_indicators(df_1h_raw.copy(), timeframe="1h")

print("Processed lengths:")
print(f"  5m : {len(df_5m)}")
print(f"  15m: {len(df_15m)}")
print(f"  1h : {len(df_1h)}")

ts_15m_arr = df_15m['timestamp'].values
ts_1h_arr = df_1h['timestamp'].values

k_vals = []
skipped = 0
for j in range(15, len(df_15m)):
    t_15m = ts_15m_arr[j]
    k = np.searchsorted(ts_1h_arr, t_15m, side='right') - 1
    k_vals.append(k)
    if k < 10:
        skipped += 1

print(f"\nSkipped count: {skipped}")
print(f"Processed count: {len(df_15m) - 15 - skipped}")
print(f"First 15m timestamp: {df_15m['timestamp'].iloc[0]}")
print(f"First 1h timestamp: {df_1h['timestamp'].iloc[0]}")
