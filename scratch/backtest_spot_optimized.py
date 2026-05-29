"""
Backtest Spot Optimized Strategy — Spot Long-Only on BTC/USDT.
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
Config.STOP_LOSS_ATR_MULTIPLIER = 3.0
Config.TAKE_PROFIT_ATR_MULTIPLIER = 5.0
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
    print("🔬 VERIFICATION BACKTEST — OPTIMIZED SPOT LONG-ONLY STRATEGY (BTC/USDT)")
    print("=" * 80)
    
    exchange = create_public_exchange()
    print("Fetching historical data (60 days)...")
    df_5m_raw = fetch_paginated_data(exchange, SYMBOL, "5m", LIMIT_5M)
    df_1h_raw = fetch_paginated_data(exchange, SYMBOL, "1h", LIMIT_1H)
    
    if df_5m_raw is None or df_1h_raw is None:
        print("❌ Failed to fetch data.")
        return
        
    date_start = df_5m_raw.iloc[0]['timestamp'].strftime('%Y-%m-%d')
    date_end = df_5m_raw.iloc[-1]['timestamp'].strftime('%Y-%m-%d')
    price_start = df_5m_raw.iloc[0]['close']
    price_end = df_5m_raw.iloc[-1]['close']
    buy_hold = (price_end - price_start) / price_start * 100
    
    print(f"📅 Period: {date_start} → {date_end}")
    print(f"💰 BTC: ${price_start:,.0f} → ${price_end:,.0f} (Buy & Hold: {buy_hold:+.2f}%)")
    
    # Resample 5m to 15m
    df_5m_indexed = df_5m_raw.set_index('timestamp')
    df_15m_raw = df_5m_indexed.resample('15Min', origin='start_day').agg({
        'open': 'first', 'high': 'max', 'low': 'min', 'close': 'last', 'volume': 'sum'
    }).dropna().reset_index()
    
    df_5m = QuantitativeStrategy.add_indicators(df_5m_raw.copy(), timeframe="5m")
    df_15m = QuantitativeStrategy.add_indicators(df_15m_raw.copy(), timeframe="15m")
    df_1h = QuantitativeStrategy.add_indicators(df_1h_raw.copy(), timeframe="1h")
    
    # Pre-compute signals using the library function directly
    print("\n🧠 Evaluating signals using QuantitativeStrategy.generate_signals...")
    t0 = time.time()
    signals_15m = {}
    
    ts_15m_arr = df_15m['timestamp'].values
    ts_1h_arr = df_1h['timestamp'].values
    
    for j in range(15, len(df_15m)):
        t_15m = ts_15m_arr[j]
        k = np.searchsorted(ts_1h_arr, t_15m, side='right') - 1
        if k < 10:
            continue
        a15 = df_15m.iloc[:j+1]
        a1h = df_1h.iloc[:k+1]
        
        # Call generate_signals with SPOT_MODE
        sig = QuantitativeStrategy.generate_signals(a15, a1h, regime_mode=True, spot_mode=Config.SPOT_MODE)
        if sig == 'BUY_LONG':
            signals_15m[pd.Timestamp(t_15m)] = 'BUY_LONG'
            
    print(f"✅ Evaluated signals in {time.time() - t0:.1f}s. Found {len(signals_15m)} BUY_LONG signals.")
    
    # Map to 5m event loop
    atr_col = f"ATRr_{Config.ATR_PERIOD}"
    events = []
    ts_5m_arr = df_5m['timestamp'].values
    open_5m_arr = df_5m['open'].values
    close_5m_arr = df_5m['close'].values
    high_5m_arr = df_5m['high'].values
    low_5m_arr = df_5m['low'].values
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
        
    for entry_type in ['5m_open_exact', '5m_close_lagged']:
        # Run Backtest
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
            close = e['close']
            high = e['high']
            low = e['low']
            atr = e['atr']
            
            if position > 0:
                # Check exit
                if low <= sl_price:
                    gross = position * sl_price
                    fee = gross * 0.001
                    net = gross - fee
                    balance += net
                    pnl = net - invested
                    losses += 1
                    trades.append({'type': 'LOSS', 'entry': entry_price, 'exit': sl_price, 'pnl': pnl})
                    position = 0.0
                elif high >= tp_price:
                    gross = position * tp_price
                    fee = gross * 0.001
                    net = gross - fee
                    balance += net
                    pnl = net - invested
                    wins += 1
                    trades.append({'type': 'WIN', 'entry': entry_price, 'exit': tp_price, 'pnl': pnl})
                    position = 0.0
            else:
                # Check entry
                if e['signal'] == 'BUY_LONG':
                    entry_price = open_p if entry_type == '5m_open_exact' else close
                    invested = balance * Config.TRADE_ALLOCATION_PCT
                    buy_fee = invested * 0.001
                    position = (invested - buy_fee) / entry_price
                    balance -= invested
                    sl_price = entry_price - atr * Config.STOP_LOSS_ATR_MULTIPLIER
                    tp_price = entry_price + atr * Config.TAKE_PROFIT_ATR_MULTIPLIER
                    
        if position > 0:
            last_close = events[-1]['close']
            gross = position * last_close
            fee = gross * 0.001
            balance += gross - fee
            
        final_return = (balance - 1000.0) / 1000.0 * 100
        total_trades = wins + losses
        win_rate = wins / total_trades * 100 if total_trades > 0 else 0
        
        print("\n" + "=" * 60)
        print(f"📈 FINAL PERFORMANCE REPORT ({entry_type.upper()})")
        print("=" * 60)
        print(f"  Initial Balance   : $1,000.00")
        print(f"  Final Balance     : ${balance:,.2f}")
        print(f"  Strategy Return   : {final_return:+.2f}%")
        print(f"  Buy & Hold Return : {buy_hold:+.2f}%")
        print(f"  Outperformance    : {final_return - buy_hold:+.2f}pp")
        print(f"  Total Trades      : {total_trades}")
        print(f"  Win Rate          : {win_rate:.1f}%")
        print(f"  Wins / Losses     : {wins} W / {losses} L")
        print("=" * 60)

if __name__ == "__main__":
    main()
