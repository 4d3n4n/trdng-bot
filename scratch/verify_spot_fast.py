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
    
    print("Pre-computing signals...", flush=True)
    signals_15m = {}
    ts_15m_arr = df_15m['timestamp'].values
    ts_1h_arr = df_1h['timestamp'].values
    
    # We pre-compute signals using exactly the same logic as strategies.py generate_signals
    # to avoid the slow dataframe slicing inside the loops.
    # Spot Mode Long-Only logic: regime is UPTREND, 15m RSI <= 50, 15m StochRSI_K <= 30
    rsi_15m = df_15m['RSI_14'].values
    stochk_15m = df_15m['STOCHRSIk_14_14_3_3'].values
    
    # We first calculate the regime for all 1H candles
    regimes_1h = []
    for k in range(len(df_1h)):
        a1h = df_1h.iloc[:k+1]
        regimes_1h.append(QuantitativeStrategy.detect_market_regime(a1h))
    
    for j in range(15, len(df_15m)):
        t_15m = ts_15m_arr[j]
        k = np.searchsorted(ts_1h_arr, t_15m, side='right') - 1
        if k < 10:
            continue
            
        regime = regimes_1h[k]
        if regime == 'UPTREND':
            # Note: generate_signals uses df_exec.iloc[-2] for latest_exec.
            # When evaluating at index j, df_exec is df_15m.iloc[:j+1], so df_exec.iloc[-2] is index j-1.
            # So the indicators checked are at index j-1.
            rsi = rsi_15m[j-1]
            stochk = stochk_15m[j-1]
            if rsi <= 50 and stochk <= 30:
                signals_15m[pd.Timestamp(t_15m)] = 'BUY_LONG'
                
    print(f"Pre-computed {len(signals_15m)} signals.", flush=True)
    
    # Run backtest using different entry prices on the 5m event loop
    atr_col = f"ATRr_{Config.ATR_PERIOD}"
    atr_dict = dict(zip(df_15m['timestamp'], df_15m[atr_col]))
    
    # Map 5m events
    events = []
    ts_5m_arr = df_5m['timestamp'].values
    open_5m_arr = df_5m['open'].values
    close_5m_arr = df_5m['close'].values
    high_5m_arr = df_5m['high'].values
    low_5m_arr = df_5m['low'].values
    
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
        
    for entry_type in ['5m_close_lagged', '5m_open_exact', '15m_close_exact']:
        balance = 1000.0
        position = 0.0
        entry_price = 0.0
        sl_price = 0.0
        tp_price = 0.0
        invested = 0.0
        wins = 0
        losses = 0
        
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
                    position = 0.0
                elif high >= tp_price:
                    balance += position * tp_price * 0.999
                    wins += 1
                    position = 0.0
            else:
                if e['signal'] == 'BUY_LONG':
                    if entry_type == '5m_close_lagged':
                        # Entered at the close of the 5m candle that starts at t_15m_start (which closes 5m later)
                        entry_price = close_p
                    elif entry_type == '5m_open_exact':
                        # Entered immediately at the open of the 5m candle starting at t_15m_start (on the 15m close)
                        entry_price = open_p
                    elif entry_type == '15m_close_exact':
                        # Entered at the exact close of the completed 15m candle (which is equivalent to 5m open_p)
                        # We use open_p of this candle
                        entry_price = open_p
                    
                    invested = balance * Config.TRADE_ALLOCATION_PCT
                    buy_fee = invested * 0.001
                    position = (invested - buy_fee) / entry_price
                    balance -= invested
                    sl_price = entry_price - atr * Config.STOP_LOSS_ATR_MULTIPLIER
                    tp_price = entry_price + atr * Config.TAKE_PROFIT_ATR_MULTIPLIER
                    
        if position > 0:
            balance += position * events[-1]['close'] * 0.999
            
        ret = (balance - 1000.0) / 1000.0 * 100
        total_trades = wins + losses
        wr = wins / total_trades * 100 if total_trades > 0 else 0
        print(f"Entry Type: {entry_type:<20} | Return: {ret:+.2f}% | Trades: {total_trades} | WR: {wr:.1f}%", flush=True)

if __name__ == "__main__":
    main()
