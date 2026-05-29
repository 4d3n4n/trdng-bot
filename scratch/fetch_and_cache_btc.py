import os
import sys
import pandas as pd
import ccxt
import time

sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

SYMBOL = "BTC/USDT"
LIMIT_5M = 17280   # ~60 days
LIMIT_1H = 1440

def create_public_exchange():
    exchange = ccxt.binance({'enableRateLimit': True, 'options': {'defaultType': 'spot'}})
    exchange.load_markets()
    return exchange

def fetch_paginated_data(exchange, symbol, timeframe, limit):
    try:
        timeframe_ms = {"5m": 5*60*1000, "15m": 15*60*1000, "1h": 60*60*1000}[timeframe]
        all_ohlcv = []
        now = exchange.milliseconds()
        since = now - (limit * timeframe_ms)
        while len(all_ohlcv) < limit:
            chunk_limit = min(1000, limit - len(all_ohlcv))
            ohlcv = exchange.fetch_ohlcv(symbol, timeframe, since=since, limit=chunk_limit)
            if not ohlcv:
                break
            all_ohlcv.extend(ohlcv)
            since = ohlcv[-1][0] + 1
            time.sleep(0.05)
            print(f"Fetched {len(all_ohlcv)}/{limit} candles for {timeframe}", flush=True)
        df = pd.DataFrame(all_ohlcv, columns=['timestamp', 'open', 'high', 'low', 'close', 'volume'])
        df['timestamp'] = pd.to_datetime(df['timestamp'], unit='ms')
        df = df.drop_duplicates(subset='timestamp').reset_index(drop=True)
        return df
    except Exception as e:
        print(f"Error fetching data for {timeframe}: {e}", flush=True)
        return None

def main():
    os.makedirs("scratch", exist_ok=True)
    
    file_5m = "scratch/btc_5m.csv"
    file_1h = "scratch/btc_1h.csv"
    
    if os.path.exists(file_5m) and os.path.exists(file_1h):
        print("Data is already cached. Skipping fetch.", flush=True)
        return
        
    exchange = create_public_exchange()
    print("Fetching 5m data...", flush=True)
    df_5m = fetch_paginated_data(exchange, SYMBOL, "5m", LIMIT_5M)
    print("Fetching 1h data...", flush=True)
    df_1h = fetch_paginated_data(exchange, SYMBOL, "1h", LIMIT_1H)
    
    if df_5m is not None:
        df_5m.to_csv(file_5m, index=False)
        print(f"Saved 5m data to {file_5m}", flush=True)
    if df_1h is not None:
        df_1h.to_csv(file_1h, index=False)
        print(f"Saved 1h data to {file_1h}", flush=True)

if __name__ == "__main__":
    main()
