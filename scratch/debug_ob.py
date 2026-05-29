import sys
import os
import pandas as pd

sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

from exchange_api import ExchangeAPI
from microstructure import MicrostructureAnalyzer
from config import Config

def debug():
    api = ExchangeAPI()
    df_1h = api.get_ohlcv(Config.SYMBOL, "1h", limit=300)
    
    if df_1h is None or df_1h.empty:
        print("Failed to fetch 1H data")
        return
        
    print(f"Loaded {len(df_1h)} candles of 1H data.")
    
    # Run OB detection
    active_obs = MicrostructureAnalyzer.detect_order_blocks(df_1h, lookback=120, swing_period=5)
    print(f"\nActive (Unmitigated) OBs detected: {len(active_obs)}")
    for ob in active_obs:
        print(f"- {ob['type']} OB | Top: {ob['top']:.2f} | Bottom: {ob['bottom']:.2f} | Time: {ob.get('time')}")

    # Let's see the total OBs detected before mitigation
    # We will modify a copy of detect_order_blocks locally to see
    sub_df = df_1h.tail(120).copy().reset_index(drop=True)
    n = len(sub_df)
    swing_period = 5
    
    swing_highs = []
    swing_lows = []

    for i in range(swing_period, n - swing_period):
        is_high = True
        for j in range(1, swing_period + 1):
            if sub_df.loc[i, 'high'] < sub_df.loc[i - j, 'high'] or sub_df.loc[i, 'high'] < sub_df.loc[i + j, 'high']:
                is_high = False
                break
        if is_high:
            swing_highs.append((i, sub_df.loc[i, 'high']))

        is_low = True
        for j in range(1, swing_period + 1):
            if sub_df.loc[i, 'low'] > sub_df.loc[i - j, 'low'] or sub_df.loc[i, 'low'] > sub_df.loc[i + j, 'low']:
                is_low = False
                break
        if is_low:
            swing_lows.append((i, sub_df.loc[i, 'low']))
            
    print(f"\nSwing Highs detected: {len(swing_highs)}")
    for sh in swing_highs:
        print(f"  Index {sh[0]}: High = {sh[1]:.2f}")
        
    print(f"\nSwing Lows detected: {len(swing_lows)}")
    for sl in swing_lows:
        print(f"  Index {sl[0]}: Low = {sl[1]:.2f}")
    
    # Check BOS
    bos_count = 0
    for i in range(1, n):
        close = sub_df.loc[i, 'close']
        prev_close = sub_df.loc[i - 1, 'close']
        recent_highs = [sh for sh in swing_highs if sh[0] < i]
        if recent_highs:
            last_swing_high_idx, last_swing_high_val = recent_highs[-1]
            if close > last_swing_high_val and prev_close <= last_swing_high_val:
                bos_count += 1
                print(f"  [BOS Bullish] At index {i}: Close ({close:.2f}) broke High at index {last_swing_high_idx} ({last_swing_high_val:.2f})")
                
    print(f"BOS count: {bos_count}")


if __name__ == "__main__":
    debug()
