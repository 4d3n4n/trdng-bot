import sys
import os
import pandas as pd
import numpy as np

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
    
    df_15m = QuantitativeStrategy.add_indicators(df_15m_raw.copy(), timeframe="15m")
    df_1h = QuantitativeStrategy.add_indicators(df_1h_raw.copy(), timeframe="1h")
    
    ts_15m_arr = df_15m['timestamp'].values
    ts_1h_arr = df_1h['timestamp'].values
    close_15m = df_15m['close'].values
    high_15m = df_15m['high'].values
    low_15m = df_15m['low'].values
    atr_15m = df_15m['ATRr_14'].values
    rsi_15m = df_15m['RSI_14'].values
    stochk_15m = df_15m['STOCHRSIk_14_14_3_3'].values
    
    # Precompute regimes
    regimes_1h = []
    for k in range(len(df_1h)):
        a1h = df_1h.iloc[:k+1]
        regimes_1h.append(QuantitativeStrategy.detect_market_regime(a1h))
        
    sl_mult = 1.5
    tp_mult = 4.0
    rsi_thresh = 50
    stoch_thresh = 30
    
    balance = 1000.0
    position = 0.0
    entry_price = 0.0
    sl_price = 0.0
    tp_price = 0.0
    invested = 0.0
    wins = 0
    losses = 0
    trades = []
    
    for j in range(15, len(df_15m)):
        t_15m = ts_15m_arr[j]
        close = close_15m[j]
        high = high_15m[j]
        low = low_15m[j]
        atr = atr_15m[j]
        
        if position > 0:
            if low <= sl_price:
                balance += position * sl_price * 0.999
                losses += 1
                trades.append({
                    'type': 'LOSS', 'entry': entry_price, 'exit': sl_price, 
                    'entry_time': entry_time, 'exit_time': t_15m, 'pnl': position * sl_price * 0.999 - invested
                })
                position = 0.0
            elif high >= tp_price:
                balance += position * tp_price * 0.999
                wins += 1
                trades.append({
                    'type': 'WIN', 'entry': entry_price, 'exit': tp_price, 
                    'entry_time': entry_time, 'exit_time': t_15m, 'pnl': position * tp_price * 0.999 - invested
                })
                position = 0.0
        else:
            k = np.searchsorted(ts_1h_arr, t_15m, side='right') - 1
            if k < 10:
                continue
            
            regime = regimes_1h[k]
            if regime == 'UPTREND':
                cond_rsi = rsi_15m[j] <= rsi_thresh
                cond_stoch = stochk_15m[j] <= stoch_thresh
                
                if cond_rsi and cond_stoch:
                    entry_price = close
                    entry_time = t_15m
                    invested = balance * 0.90
                    position = (invested * 0.999) / entry_price
                    balance -= invested
                    sl_price = entry_price - atr * sl_mult
                    tp_price = entry_price + atr * tp_mult
                    
    if position > 0:
        balance += position * close_15m[-1] * 0.999
        trades.append({
            'type': 'FORCE_CLOSE', 'entry': entry_price, 'exit': close_15m[-1],
            'entry_time': entry_time, 'exit_time': ts_15m_arr[-1], 'pnl': position * close_15m[-1] * 0.999 - invested
        })
        
    ret = (balance - 1000.0) / 1000.0 * 100
    print(f"\nFinal Balance: ${balance:,.2f}")
    print(f"Final Return: {ret:+.2f}%")
    print(f"Total Trades: {len(trades)}")
    print(f"Wins: {wins} | Losses: {losses}")
    print("\n--- First 15 Trades ---")
    for idx, t in enumerate(trades[:15]):
        print(f"{idx+1:02d}. {t['type']:<11} | Entry: {pd.Timestamp(t['entry_time'])} (${t['entry']:.2f}) | Exit: {pd.Timestamp(t['exit_time'])} (${t['exit']:.2f}) | PnL: ${t['pnl']:.2f}")

if __name__ == "__main__":
    main()
