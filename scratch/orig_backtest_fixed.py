""""
Backtest Spot Optimized Strategy â Spot Long-Only on BTC/USDT.
Uses the exact codebase structures (config.py, strategies.py) to simulate
the live performance over 60 days of historical data.
"""
import sys
import os
import pandas as pd
import numpy as np
import ccxt
import time

sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

from config import Config
from strategies import QuantitativeStrategy

# Force Config parameters for verification
Config.SPOT_MODE = True
Config.STOP_LOSS_ATR_MULTIPLIER = 1.5
Config.TAKE_PROFIT_ATR_MULTIPLIER = 4.0
Config.BREAKEVEN_ATR_TRIGGER = 999.0
Config.TRAILING_STOP_ATR_MULTIPLIER = 999.0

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
        df = pd.DataFrame(all_ohlcv, columns=['timestamp', 'open', 'high', 'low', 'close', 'volume'])
        df['timestamp'] = pd.to_datetime(df['timestamp'], unit='ms')
        df = df.drop_duplicates(subset='timestamp').reset_index(drop=True)
        return df
    except Exception as e:
        print(f"Error fetching data: {e}", flush=True)
        return None

def main():
    print("=" * 80)
    print("ð¬ VERIFICATION BACKTEST â OPTIMIZED SPOT LONG-ON
<truncated 6115 bytes>
