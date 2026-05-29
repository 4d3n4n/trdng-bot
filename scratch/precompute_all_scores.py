import sys
import os
import pandas as pd
import numpy as np
import time

sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

from config import Config
from strategies import QuantitativeStrategy

def main():
    df_5m_raw = pd.read_csv("scratch/btc_5m.csv")
    df_1h_raw = pd.read_csv("scratch/btc_1h.csv")
    df_5m_raw['timestamp'] = pd.to_datetime(df_5m_raw['timestamp'])
    df_1h_raw['timestamp'] = pd.to_datetime(df_1h_raw['timestamp'])
    
    # Resample 5m to 15m
    df_5m_indexed = df_5m_raw.set_index('timestamp')
    df_15m_raw = df_5m_indexed.resample('15Min', origin='start_day').agg({
        'open': 'first', 'high': 'max', 'low': 'min', 'close': 'last', 'volume': 'sum'
    }).dropna().reset_index()
    
    print("Calculating indicators...", flush=True)
    df_5m = QuantitativeStrategy.add_indicators(df_5m_raw.copy(), timeframe="5m")
    df_15m = QuantitativeStrategy.add_indicators(df_15m_raw.copy(), timeframe="15m")
    df_1h = QuantitativeStrategy.add_indicators(df_1h_raw.copy(), timeframe="1h")
    
    ts_15m_arr = df_15m['timestamp'].values
    ts_1h_arr = df_1h['timestamp'].values
    close_15m = df_15m['close'].values
    atr_15m = df_15m['ATRr_14'].values
    
    # Precompute regimes
    print("Pre-computing 1H regimes...", flush=True)
    regimes_1h = []
    for k in range(len(df_1h)):
        a1h = df_1h.iloc[:k+1]
        regimes_1h.append(QuantitativeStrategy.detect_market_regime(a1h))
        
    print("Pre-computing scores and guards (this will take ~2 minutes)...", flush=True)
    scores_data = []
    
    t0 = time.time()
    for j in range(15, len(df_15m)):
        t_15m = ts_15m_arr[j]
        k = np.searchsorted(ts_1h_arr, t_15m, side='right') - 1
        if k < 10:
            continue
            
        a15 = df_15m.iloc[:j+1]
        a1h = df_1h.iloc[:k+1]
        
        regime = regimes_1h[k]
        
        # Bullish score & guards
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
                
        scores_data.append({
            'timestamp': t_15m,
            'close': close_15m[j],
            'atr': atr_15m[j],
            'regime': regime,
            'score': score,
            'guards_passed': 1 if guards_passed else 0
        })
        
        if len(scores_data) % 500 == 0:
            print(f"  Processed {len(scores_data)}/{len(df_15m) - 15} candles...", flush=True)
            
    df_scores = pd.DataFrame(scores_data)
    df_scores.to_csv("scratch/btc_scores_15m.csv", index=False)
    print(f"✅ Saved precomputed scores to scratch/btc_scores_15m.csv in {time.time()-t0:.1f}s.", flush=True)

if __name__ == "__main__":
    main()
