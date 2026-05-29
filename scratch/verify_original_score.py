import sys
import os
import pandas as pd
import numpy as np
import time

sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

from config import Config
from strategies import QuantitativeStrategy

# Force Config parameters
Config.SPOT_MODE = True
Config.STOP_LOSS_ATR_MULTIPLIER = 1.5
Config.TAKE_PROFIT_ATR_MULTIPLIER = 4.0
Config.BREAKEVEN_ATR_TRIGGER = 999.0
Config.TRAILING_STOP_ATR_MULTIPLIER = 999.0
Config.MIN_SCORE_THRESHOLD = 50

def load_data():
    df_5m_raw = pd.read_csv("scratch/btc_5m.csv")
    df_1h_raw = pd.read_csv("scratch/btc_1h.csv")
    df_5m_raw['timestamp'] = pd.to_datetime(df_5m_raw['timestamp'])
    df_1h_raw['timestamp'] = pd.to_datetime(df_1h_raw['timestamp'])
    return df_5m_raw, df_1h_raw

def main():
    print("Loading data from cache...", flush=True)
    df_5m_raw, df_1h_raw = load_data()
    
    # Resample 5m to 15m
    df_5m_indexed = df_5m_raw.set_index('timestamp')
    df_15m_raw = df_5m_indexed.resample('15Min', origin='start_day').agg({
        'open': 'first', 'high': 'max', 'low': 'min', 'close': 'last', 'volume': 'sum'
    }).dropna().reset_index()
    
    print("Calculating indicators...", flush=True)
    df_5m = QuantitativeStrategy.add_indicators(df_5m_raw.copy(), timeframe="5m")
    df_15m = QuantitativeStrategy.add_indicators(df_15m_raw.copy(), timeframe="15m")
    df_1h = QuantitativeStrategy.add_indicators(df_1h_raw.copy(), timeframe="1h")
    
    print("Pre-computing signals (using original quantitative scoring)...", flush=True)
    signals_15m = {}
    ts_15m_arr = df_15m['timestamp'].values
    ts_1h_arr = df_1h['timestamp'].values
    
    t0 = time.time()
    for j in range(15, len(df_15m)):
        t_15m = ts_15m_arr[j]
        k = np.searchsorted(ts_1h_arr, t_15m, side='right') - 1
        if k < 10:
            continue
        a15 = df_15m.iloc[:j+1]
        a1h = df_1h.iloc[:k+1]
        
        # spot_mode=False will bypass pullback logic and use standard quantitative score
        sig = QuantitativeStrategy.generate_signals(a15, a1h, regime_mode=True, spot_mode=False)
        if sig == 'BUY_LONG':
            signals_15m[pd.Timestamp(t_15m)] = 'BUY_LONG'
            
    print(f"Pre-computed {len(signals_15m)} signals in {time.time()-t0:.1f}s.", flush=True)
    
    # Map 5m events
    events = []
    ts_5m_arr = df_5m['timestamp'].values
    open_5m_arr = df_5m['open'].values
    close_5m_arr = df_5m['close'].values
    high_5m_arr = df_5m['high'].values
    low_5m_arr = df_5m['low'].values
    atr_col = f"ATRr_{Config.ATR_PERIOD}"
    atr_dict = dict(zip(df_15m['timestamp'], df_15m[atr_col]))
    
    for i in range(50, len(df_5m)):
        ts = pd.Timestamp(ts_5m_arr[i])
        t_15m_start = ts.floor('15Min')
        t_completed_15m = t_15m_start - pd.Timedelta(minutes=15)
        
        atr = atr_dict.get(t_completed_15m)
        if atr is None or np.isnan(atr):
            continue
            
        signal = None
        if ts == t_15m_start:
            signal = signals_15m.get(t_15m_start)
            
        events.append({
            'ts': ts,
            'open': float(open_5m_arr[i]),
            'close': float(close_5m_arr[i]),
            'high': float(high_5m_arr[i]),
            'low': float(low_5m_arr[i]),
            'atr': float(atr),
            'signal': signal
        })
        
    for entry_type in ['5m_close_lagged', '5m_open_exact']:
        balance = 1000.0
        position = 0.0
        entry_price = 0.0
        sl_price = 0.0
        tp_price = 0.0
        invested = 0.0
        wins = 0
        losses = 0
        trades = []
        
        for e in events:
            ts = e['ts']
            open_p = e['open']
            close_p = e['close']
            high = e['high']
            low = e['low']
            atr = e['atr']
            
            if position > 0:
                if low <= sl_price:
                    balance += position * sl_price * 0.999
                    losses += 1
                    trades.append({'type': 'LOSS', 'entry': entry_price, 'exit': sl_price, 'entry_time': entry_time, 'exit_time': ts})
                    position = 0.0
                elif high >= tp_price:
                    balance += position * tp_price * 0.999
                    wins += 1
                    trades.append({'type': 'WIN', 'entry': entry_price, 'exit': tp_price, 'entry_time': entry_time, 'exit_time': ts})
                    position = 0.0
            else:
                if e['signal'] == 'BUY_LONG':
                    if entry_type == '5m_close_lagged':
                        entry_price = close_p
                    elif entry_type == '5m_open_exact':
                        entry_price = open_p
                    
                    entry_time = ts
                    invested = balance * Config.TRADE_ALLOCATION_PCT
                    buy_fee = invested * 0.001
                    position = (invested - buy_fee) / entry_price
                    balance -= invested
                    sl_price = entry_price - atr * Config.STOP_LOSS_ATR_MULTIPLIER
                    tp_price = entry_price + atr * Config.TAKE_PROFIT_ATR_MULTIPLIER
                    
        if position > 0:
            last_close = events[-1]['close']
            balance += position * last_close * 0.999
            trades.append({'type': 'FORCE_CLOSE', 'entry': entry_price, 'exit': last_close, 'entry_time': entry_time, 'exit_time': events[-1]['ts']})
            
        ret = (balance - 1000.0) / 1000.0 * 100
        total_trades = wins + losses
        wr = wins / total_trades * 100 if total_trades > 0 else 0
        print(f"Entry Type: {entry_type:<20} | Return: {ret:+.2f}% | Trades: {total_trades} | WR: {wr:.1f}%", flush=True)

if __name__ == "__main__":
    main()
