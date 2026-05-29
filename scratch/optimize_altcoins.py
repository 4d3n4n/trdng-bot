"""
Altcoin Grid Search Optimizer — Paramètres sur mesure pour ETH/USDT et SOL/USDT.
Optimise la stratégie MACD_RSI sur 60 jours d'historique.
"""
import sys, os, time
import pandas as pd
import numpy as np
from itertools import product
import ccxt

sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

LIMIT_5M = 17280
FEE = 0.001

def create_exchange():
    ex = ccxt.binance({'enableRateLimit': True, 'options': {'defaultType': 'spot'}})
    ex.load_markets()
    return ex

def fetch_data(exchange, symbol, timeframe, limit):
    tf_ms = {"5m": 5*60*1000, "15m": 15*60*1000, "1h": 60*60*1000}[timeframe]
    all_d = []
    since = exchange.milliseconds() - (limit * tf_ms)
    while len(all_d) < limit:
        chunk = min(1000, limit - len(all_d))
        ohlcv = exchange.fetch_ohlcv(symbol, timeframe, since=since, limit=chunk)
        if not ohlcv: break
        all_d.extend(ohlcv)
        since = ohlcv[-1][0] + 1
        time.sleep(0.05)
    df = pd.DataFrame(all_d, columns=['timestamp','open','high','low','close','volume'])
    df['timestamp'] = pd.to_datetime(df['timestamp'], unit='ms')
    return df.drop_duplicates(subset='timestamp').reset_index(drop=True)

def add_indicators(df):
    df['EMA_50'] = df['close'].ewm(span=50, adjust=False).mean()
    
    # RSI
    delta = df['close'].diff()
    gain = delta.where(delta > 0, 0).ewm(alpha=1/14, adjust=False).mean()
    loss = (-delta.where(delta < 0, 0)).ewm(alpha=1/14, adjust=False).mean()
    df['RSI_14'] = 100 - (100 / (1 + gain / loss.replace(0, np.nan)))
    
    # ATR
    tr = pd.DataFrame({
        'hl': df['high'] - df['low'],
        'hc': (df['high'] - df['close'].shift(1)).abs(),
        'lc': (df['low']  - df['close'].shift(1)).abs()
    }).max(axis=1)
    df['ATR_14'] = tr.ewm(span=14, adjust=False).mean()
    
    # MACD (standard 12/26/9)
    ema12 = df['close'].ewm(span=12, adjust=False).mean()
    ema26 = df['close'].ewm(span=26, adjust=False).mean()
    df['MACD'] = ema12 - ema26
    df['MACD_sig'] = df['MACD'].ewm(span=9, adjust=False).mean()
    
    return df

def precompute(df_15m):
    signals = {}
    n = len(df_15m)
    
    c = df_15m['close'].values
    ema50 = df_15m['EMA_50'].values
    rsi = df_15m['RSI_14'].values
    atr = df_15m['ATR_14'].values
    macd = df_15m['MACD'].values
    macd_sig = df_15m['MACD_sig'].values
    ts = df_15m['timestamp'].values
    
    for i in range(50, n - 1):
        j = i  # use closed candle
        if np.isnan(atr[j]) or atr[j] == 0:
            continue
        
        macd_cross = macd[j] > macd_sig[j] and macd[j-1] <= macd_sig[j-1]
        above_50 = c[j] > ema50[j]
        rsi_ok = rsi[j] < 55
        
        sig = {
            'atr': float(atr[j]),
            'close': float(c[j]),
            'MACD_RSI': macd_cross and above_50 and rsi_ok
        }
        signals[pd.Timestamp(ts[j])] = sig
        
    return signals

def build_events(df_5m, signals):
    events = []
    ts_arr = df_5m['timestamp'].values
    c = df_5m['close'].values.astype(float)
    h = df_5m['high'].values.astype(float)
    l = df_5m['low'].values.astype(float)
    
    for i in range(50, len(df_5m)):
        t = pd.Timestamp(ts_arr[i])
        t15 = t.floor('15min')
        tc = t15 - pd.Timedelta(minutes=15)
        sig = signals.get(tc) if t == t15 else None
        events.append({'ts': t, 'close': float(c[i]), 'high': float(h[i]), 'low': float(l[i]), 'signal': sig})
    return events

def backtest_macd_rsi(events, sl_mult, tp_mult, cooldown_sec):
    balance = 1000.0
    pos = 0.0
    entry_px = 0.0
    sl_px = 0.0
    tp_px = 0.0
    invested = 0.0
    last_exit_ts = None
    entry_atr = 0.0
    
    wins = 0; losses = 0
    total_gain = 0.0; total_loss = 0.0
    peak = 1000.0; max_dd = 0.0
    
    for e in events:
        ts, cl, hi, lo = e['ts'], e['close'], e['high'], e['low']
        
        if pos > 0:
            hit_sl = lo <= sl_px
            hit_tp = hi >= tp_px
            
            exit_price = None
            if hit_sl:
                exit_price = sl_px
            elif hit_tp:
                exit_price = tp_px
                
            if exit_price is not None:
                gross = pos * exit_price
                net = gross * (1 - FEE)
                balance += net
                pnl = net - invested
                if pnl > 0:
                    wins += 1
                    total_gain += pnl
                else:
                    losses += 1
                    total_loss += abs(pnl)
                last_exit_ts = ts
                pos = 0.0
                if balance > peak: peak = balance
                dd = (peak - balance) / peak
                if dd > max_dd: max_dd = dd
                continue
        else:
            sig = e['signal']
            if sig is not None and sig.get('MACD_RSI', False):
                if last_exit_ts is not None:
                    if (ts - last_exit_ts).total_seconds() < cooldown_sec:
                        continue
                
                atr = sig['atr']
                if atr <= 0: continue
                
                entry_px = cl
                entry_atr = atr
                invested = balance * 0.90
                pos = (invested * (1 - FEE)) / entry_px
                balance -= invested
                sl_px = entry_px - atr * sl_mult
                tp_px = entry_px + atr * tp_mult
                
    if pos > 0 and events:
        balance += pos * events[-1]['close'] * (1 - FEE)
        
    ret = (balance - 1000) / 10
    trades = wins + losses
    wr = wins / trades * 100 if trades > 0 else 0
    pf = total_gain / total_loss if total_loss > 0 else (float('inf') if total_gain > 0 else 0)
    
    return {'return': ret, 'trades': trades, 'win_rate': wr, 'profit_factor': pf, 'max_dd': max_dd*100}

def split_events(events, n=4):
    sz = len(events) // n
    return [events[i*sz : (i+1)*sz if i < n-1 else len(events)] for i in range(n)]

def run_optimization_for_symbol(ex, symbol):
    print(f"\n📥 Fetching data for {symbol}...", flush=True)
    df_5m = fetch_data(ex, symbol, "5m", LIMIT_5M)
    
    px_s, px_e = df_5m.iloc[0]['close'], df_5m.iloc[-1]['close']
    bh = (px_e - px_s) / px_s * 100
    print(f"📅 Period: {df_5m.iloc[0]['timestamp']} -> {df_5m.iloc[-1]['timestamp']} (Buy & Hold: {bh:+.2f}%)")
    
    # Resample
    df_idx = df_5m.set_index('timestamp')
    df_15m = df_idx.resample('15min', origin='start_day').agg({
        'open':'first','high':'max','low':'min','close':'last','volume':'sum'
    }).dropna().reset_index()
    df_15m = add_indicators(df_15m)
    
    sigs = precompute(df_15m)
    events = build_events(df_5m, sigs)
    windows = split_events(events, 4)
    
    sl_opts = [1.5, 2.0, 2.5, 3.0, 3.5, 4.0]
    tp_opts = [2.5, 3.0, 4.0, 5.0, 6.0, 8.0]
    cd_opts = [600, 900, 1800]
    
    combos = list(product(sl_opts, tp_opts, cd_opts))
    results = []
    
    for sl, tp, cd in combos:
        if tp <= sl: continue
        w_rets = []; w_tr = []; w_dd = []
        for w in windows:
            r = backtest_macd_rsi(w, sl, tp, cd)
            w_rets.append(r['return'])
            w_tr.append(r['trades'])
            w_dd.append(r['max_dd'])
            
        avg_ret = np.mean(w_rets)
        tot_tr = sum(w_tr)
        avg_dd = np.mean(w_dd)
        pw = sum(1 for r in w_rets if r > 0)
        
        # Scoring: favor return, trades consistency, low drawdown
        cons = pw / 4.0
        comp = avg_ret * (0.3 + 0.7 * cons) - avg_dd * 0.2
        if tot_tr < 5: comp -= 50  # penalty for too few trades
        
        results.append({
            'sl': sl, 'tp': tp, 'cd': cd,
            'avg_ret': avg_ret, 'tot_tr': tot_tr, 'pw': pw, 'avg_dd': avg_dd, 'comp': comp,
            'w_rets': w_rets
        })
        
    results.sort(key=lambda x: x['comp'], reverse=True)
    
    print(f"\n🏆 TOP 5 PARAMETERS FOR {symbol}:")
    print(f"{'SL':>4} {'TP':>4} {'CD':>5} | {'AvgR':>7} {'Tr':>4} {'PW':>4} {'AvgDD':>6} | Windows", flush=True)
    print("-" * 75)
    for r in results[:5]:
        wr_str = ", ".join(f"{x:+.1f}%" for x in r['w_rets'])
        print(f"{r['sl']:>4.1f} {r['tp']:>4.1f} {r['cd']:>5d} | {r['avg_ret']:>+6.2f}% {r['tot_tr']:>4d} {r['pw']:>2d}/4 {r['avg_dd']:>5.1f}% | {wr_str}", flush=True)
        
def main():
    ex = create_exchange()
    run_optimization_for_symbol(ex, "ETH/USDT")
    run_optimization_for_symbol(ex, "SOL/USDT")

if __name__ == "__main__":
    main()
