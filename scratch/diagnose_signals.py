"""
Diagnostic script: Analyze why the 15m strategy generates so few signals.
Outputs score distribution and breakdown of each scoring component.
"""
import sys, os, time
import pandas as pd
import numpy as np

sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

from config import Config
from strategies import QuantitativeStrategy
from exchange_api import ExchangeAPI
from microstructure import MicrostructureAnalyzer

def fetch_paginated_data(api, symbol, timeframe, limit):
    timeframe_ms = {"5m": 5*60*1000, "1h": 60*60*1000}[timeframe]
    all_ohlcv = []
    now = api.exchange.milliseconds()
    since = now - (limit * timeframe_ms)
    while len(all_ohlcv) < limit:
        chunk_limit = min(1000, limit - len(all_ohlcv))
        ohlcv = api.exchange.fetch_ohlcv(symbol, timeframe, since=since, limit=chunk_limit)
        if not ohlcv: break
        all_ohlcv.extend(ohlcv)
        since = ohlcv[-1][0] + 1
        time.sleep(0.1)
    df = pd.DataFrame(all_ohlcv, columns=['timestamp','open','high','low','close','volume'])
    df['timestamp'] = pd.to_datetime(df['timestamp'], unit='ms')
    return df.tail(limit).reset_index(drop=True)

def diagnose(symbol):
    print(f"\n{'='*60}")
    print(f"🔬 DIAGNOSTIC: {symbol}")
    print(f"{'='*60}")
    
    api = ExchangeAPI()
    df_5m = fetch_paginated_data(api, symbol, "5m", 4032)
    df_1h = fetch_paginated_data(api, symbol, "1h", 1200)
    
    # Resample to 15m
    df_5m_idx = df_5m.set_index('timestamp')
    df_15m = df_5m_idx.resample('15Min', origin='start_day').agg({
        'open':'first','high':'max','low':'min','close':'last','volume':'sum'
    }).dropna().reset_index()
    
    df_15m = QuantitativeStrategy.add_indicators(df_15m, timeframe="15m")
    df_1h = QuantitativeStrategy.add_indicators(df_1h, timeframe="1h")
    
    scores = []
    score_details_list = []
    
    # Iterate over 15m candles (skipping warmup)
    for i in range(50, len(df_15m)):
        ts = df_15m.iloc[i]['timestamp']
        available_15m = df_15m.iloc[:i].copy()
        available_1h = df_1h[df_1h['timestamp'] + pd.Timedelta(hours=1) <= ts].copy()
        
        if len(available_15m) < 15 or len(available_1h) < 10:
            continue
            
        score, details = QuantitativeStrategy.calculate_quantitative_score(available_15m, available_1h)
        scores.append(score)
        if details:
            score_details_list.append(details)
    
    scores = np.array(scores)
    print(f"\nTotal 15m candles evaluated: {len(scores)}")
    print(f"Score range: [{scores.min()}, {scores.max()}]")
    print(f"Score mean: {scores.mean():.1f}")
    print(f"Score median: {np.median(scores):.1f}")
    print(f"Score std: {scores.std():.1f}")
    
    # Distribution
    print(f"\n📊 Score Distribution:")
    for threshold in [0, 10, 20, 30, 40, 50, 60, 70, 80, 90]:
        count = np.sum(scores >= threshold)
        pct = count / len(scores) * 100
        marker = " ◀ CURRENT THRESHOLD" if threshold == Config.MIN_SCORE_THRESHOLD else ""
        print(f"  Score >= {threshold:3d}: {count:4d} ({pct:5.1f}%){marker}")
    
    # Component breakdown (average when score > 0)
    if score_details_list:
        print(f"\n📈 Component Analysis (averages across all evaluations):")
        trend_scores = [d.get('trend_score', 0) for d in score_details_list]
        support_scores = [d.get('support_score', 0) for d in score_details_list]
        vsa_scores = [d.get('vsa_sweep_score', 0) for d in score_details_list]
        momentum_scores = [d.get('momentum_score', 0) for d in score_details_list]
        
        print(f"  Trend (max 30):     avg={np.mean(trend_scores):.1f}  | >0: {np.sum(np.array(trend_scores)>0):d}/{len(trend_scores)}")
        print(f"  Support (max 30):   avg={np.mean(support_scores):.1f}  | >0: {np.sum(np.array(support_scores)>0):d}/{len(support_scores)}")
        print(f"  VSA/Sweep (max 20): avg={np.mean(vsa_scores):.1f}  | >0: {np.sum(np.array(vsa_scores)>0):d}/{len(vsa_scores)}")
        print(f"  Momentum (max 20):  avg={np.mean(momentum_scores):.1f}  | >0: {np.sum(np.array(momentum_scores)>0):d}/{len(momentum_scores)}")
        
        # Show how often each pair aligns
        print(f"\n🔗 Component Alignment (conditions met simultaneously):")
        for combo_name, cond in [
            ("Trend+Support", [t > 0 and s > 0 for t,s in zip(trend_scores, support_scores)]),
            ("Trend+Momentum", [t > 0 and m > 0 for t,m in zip(trend_scores, momentum_scores)]),
            ("Support+VSA", [s > 0 and v > 0 for s,v in zip(support_scores, vsa_scores)]),
            ("Trend+Support+VSA", [t > 0 and s > 0 and v > 0 for t,s,v in zip(trend_scores, support_scores, vsa_scores)]),
            ("All 4 components", [t > 0 and s > 0 and v > 0 and m > 0 for t,s,v,m in zip(trend_scores, support_scores, vsa_scores, momentum_scores)]),
        ]:
            count = sum(cond)
            pct = count / len(cond) * 100
            print(f"  {combo_name:25s}: {count:4d} ({pct:5.1f}%)")
        
        # Show the highest scoring moments
        print(f"\n🏆 Top 10 Highest Scores:")
        top_indices = np.argsort(scores)[-10:][::-1]
        for idx in top_indices:
            d = score_details_list[idx]
            print(f"  Score={scores[idx]:3d} | Trend={d.get('trend_score',0):2d} Support={d.get('support_score',0):2d} VSA={d.get('vsa_sweep_score',0):2d} Mom={d.get('momentum_score',0):2d} | Price={d.get('close_price',0):.2f}")
    
    print()

if __name__ == "__main__":
    for s in ["BTC/USDT", "ETH/USDT", "SUI/USDT", "SOL/USDT"]:
        diagnose(s)
