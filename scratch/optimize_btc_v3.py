"""
BTC/USDT V3 Optimizer — Refined MACD + Smart Hold Hybrid

V2 showed MACD Momentum is the only profitable signal, but it still
underperforms B&H during strong uptrends (too much churning).

V3 tests 3 approaches:
  1. Enhanced MACD variations (tighter params around the sweet spot)
  2. Smart Hold: Buy on trend confirmation, HOLD until trend breaks (fewer trades)
  3. Hybrid: Smart Hold during uptrends + MACD during pullbacks

Also tests:
  - Different MACD periods (fast/slow/signal)
  - RSI confirmation filters
  - Cooldown variations
  - Wider/tighter SL/TP around 2.5-3.5 range
  - Exit on trailing stop only (no fixed TP)
"""
import sys, os, time
import pandas as pd
import numpy as np
from itertools import product
import ccxt

sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

SYMBOL = "BTC/USDT"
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
        if len(all_d) % 3000 == 0:
            print(f"    ... {len(all_d)}/{limit}", flush=True)
    df = pd.DataFrame(all_d, columns=['timestamp','open','high','low','close','volume'])
    df['timestamp'] = pd.to_datetime(df['timestamp'], unit='ms')
    return df.drop_duplicates(subset='timestamp').reset_index(drop=True)


def add_indicators(df):
    """Compute all technical indicators."""
    df['EMA_9']  = df['close'].ewm(span=9, adjust=False).mean()
    df['EMA_21'] = df['close'].ewm(span=21, adjust=False).mean()
    df['EMA_50'] = df['close'].ewm(span=50, adjust=False).mean()
    df['EMA_200']= df['close'].ewm(span=200, adjust=False).mean()
    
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
    df['MACD_std'] = ema12 - ema26
    df['MACD_sig_std'] = df['MACD_std'].ewm(span=9, adjust=False).mean()
    df['MACD_hist_std'] = df['MACD_std'] - df['MACD_sig_std']
    
    # MACD fast (8/17/9)
    ema8  = df['close'].ewm(span=8, adjust=False).mean()
    ema17 = df['close'].ewm(span=17, adjust=False).mean()
    df['MACD_fast'] = ema8 - ema17
    df['MACD_sig_fast'] = df['MACD_fast'].ewm(span=9, adjust=False).mean()
    
    # MACD slow (12/26/14) — smoother signal
    df['MACD_sig_slow'] = df['MACD_std'].ewm(span=14, adjust=False).mean()
    
    # Bollinger Bands %B
    sma20 = df['close'].rolling(20).mean()
    std20 = df['close'].rolling(20).std()
    df['BB_pct'] = (df['close'] - (sma20 - 2*std20)) / (4*std20).replace(0, np.nan)
    
    # StochRSI
    rsi_s = df['RSI_14']
    rsi_min = rsi_s.rolling(14).min()
    rsi_max = rsi_s.rolling(14).max()
    stoch = (rsi_s - rsi_min) / (rsi_max - rsi_min).replace(0, np.nan)
    df['StochK'] = stoch.rolling(3).mean() * 100
    
    # ADX
    h, l, c = df['high'].values, df['low'].values, df['close'].values
    plus_dm = np.where((h[1:]-h[:-1]) > (l[:-1]-l[1:]), np.maximum(h[1:]-h[:-1], 0), 0)
    minus_dm = np.where((l[:-1]-l[1:]) > (h[1:]-h[:-1]), np.maximum(l[:-1]-l[1:], 0), 0)
    plus_dm = np.concatenate([[0], plus_dm])
    minus_dm = np.concatenate([[0], minus_dm])
    atr_s = tr.ewm(span=14, adjust=False).mean()
    pdi = 100 * pd.Series(plus_dm).ewm(span=14, adjust=False).mean() / atr_s.replace(0, np.nan)
    mdi = 100 * pd.Series(minus_dm).ewm(span=14, adjust=False).mean() / atr_s.replace(0, np.nan)
    dx = 100 * (pdi - mdi).abs() / (pdi + mdi).replace(0, np.nan)
    df['ADX'] = dx.ewm(span=14, adjust=False).mean()
    
    # Volume SMA
    df['Vol_SMA'] = df['volume'].rolling(20).mean()
    
    # EMA slopes (5-candle rate of change)
    df['EMA50_slope'] = (df['EMA_50'] - df['EMA_50'].shift(5)) / df['EMA_50'].shift(5) * 100
    
    return df


def precompute(df_15m):
    """Pre-compute all signal variations on 15m data."""
    signals = {}
    n = len(df_15m)
    
    c  = df_15m['close'].values
    ema9 = df_15m['EMA_9'].values
    ema21 = df_15m['EMA_21'].values
    ema50 = df_15m['EMA_50'].values
    ema200 = df_15m['EMA_200'].values
    rsi = df_15m['RSI_14'].values
    atr = df_15m['ATR_14'].values
    macd = df_15m['MACD_std'].values
    macd_sig = df_15m['MACD_sig_std'].values
    macd_hist = df_15m['MACD_hist_std'].values
    macd_f = df_15m['MACD_fast'].values
    macd_sig_f = df_15m['MACD_sig_fast'].values
    macd_sig_slow = df_15m['MACD_sig_slow'].values
    adx = df_15m['ADX'].values
    stochk = df_15m['StochK'].values
    bb_pct = df_15m['BB_pct'].values
    ema50_slope = df_15m['EMA50_slope'].values
    ts = df_15m['timestamp'].values
    
    for i in range(201, n - 1):
        j = i  # use closed candle
        if np.isnan(atr[j]) or atr[j] == 0:
            continue
        
        sig = {'atr': float(atr[j]), 'close': float(c[j])}
        
        above_50 = c[j] > ema50[j]
        above_200 = c[j] > ema200[j]
        ema_aligned = ema9[j] > ema21[j] > ema50[j]
        slope_up = ema50_slope[j] > 0 if not np.isnan(ema50_slope[j]) else False
        
        # --- MACD Standard Cross (from V2 winner) ---
        macd_cross = macd[j] > macd_sig[j] and macd[j-1] <= macd_sig[j-1]
        sig['MACD'] = macd_cross and above_50
        
        # --- MACD + RSI filter (only cross when RSI < 55 = not overbought) ---
        sig['MACD_RSI'] = macd_cross and above_50 and rsi[j] < 55
        
        # --- MACD + RSI + above 200 (stricter trend) ---
        sig['MACD_RSI_200'] = macd_cross and above_50 and above_200 and rsi[j] < 55
        
        # --- MACD + EMA slope rising ---
        sig['MACD_SLOPE'] = macd_cross and above_50 and slope_up
        
        # --- MACD fast cross (8/17 instead of 12/26 — earlier entries) ---
        macd_cross_fast = macd_f[j] > macd_sig_f[j] and macd_f[j-1] <= macd_sig_f[j-1]
        sig['MACD_FAST'] = macd_cross_fast and above_50
        
        # --- MACD + histogram turning positive ---
        hist_turn_pos = macd_hist[j] > 0 and macd_hist[j-1] <= 0
        sig['MACD_HIST'] = hist_turn_pos and above_50
        
        # --- MACD + EMA alignment (strongest trend confirmation) ---
        sig['MACD_ALIGNED'] = macd_cross and ema_aligned
        
        # --- Smart Hold: Buy when EMA9 crosses above EMA21 + price above EMA50 ---
        ema_cross_up = ema9[j] > ema21[j] and ema9[j-1] <= ema21[j-1]
        sig['HOLD_EMA'] = ema_cross_up and above_50
        
        # --- Smart Hold v2: Price crosses above EMA50 from below ---
        price_cross_50 = c[j] > ema50[j] and c[j-1] <= ema50[j-1]
        sig['HOLD_50X'] = price_cross_50 and above_200
        
        # --- Trend Ride: Enter when all EMAs aligned + MACD positive, wider SL ---
        sig['TREND_RIDE'] = ema_aligned and above_200 and macd[j] > 0 and not np.isnan(adx[j]) and adx[j] > 20
        # But only on first candle of alignment (check previous was NOT aligned)
        was_aligned = ema9[j-1] > ema21[j-1] > ema50[j-1] if j > 0 else True
        sig['TREND_RIDE_ENTRY'] = sig['TREND_RIDE'] and not was_aligned
        
        # --- Combined: MACD cross + not already in strong uptrend (catch reversals) ---
        sig['MACD_REVERSAL'] = macd_cross and above_200 and rsi[j] < 50
        
        # --- Hybrid: MACD cross when BB%B < 0.5 (buy dips not breakouts) ---
        bb_dip = bb_pct[j] < 0.5 if not np.isnan(bb_pct[j]) else False
        sig['MACD_DIP'] = macd_cross and above_50 and bb_dip
        
        # --- Exit signals ---
        # EMA death cross: EMA9 crosses below EMA21
        ema_cross_dn = ema9[j] < ema21[j] and ema9[j-1] >= ema21[j-1]
        sig['EXIT_EMA'] = ema_cross_dn
        
        # MACD bearish cross
        macd_cross_dn = macd[j] < macd_sig[j] and macd[j-1] >= macd_sig[j-1]
        sig['EXIT_MACD'] = macd_cross_dn
        
        # RSI overbought
        sig['EXIT_RSI70'] = rsi[j] > 70
        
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


def backtest_v3(events, entry_strat, exit_strat, sl_mult, tp_mult, be_mult, tr_mult, cooldown_sec=900):
    """
    V3 backtest with flexible entry/exit strategies.
    exit_strat: 'SL_TP' (standard), 'TRAIL_ONLY' (no TP, trail only), 
                'SIGNAL_EXIT' (exit on bearish signal + trailing SL)
    """
    balance = 1000.0
    pos = 0.0
    entry_px = 0.0
    sl_px = 0.0
    tp_px = 0.0
    highest = 0.0
    be_active = False
    invested = 0.0
    last_exit_ts = None
    entry_atr = 0.0
    
    wins = 0; losses = 0
    total_gain = 0.0; total_loss = 0.0
    peak = 1000.0; max_dd = 0.0
    
    for e in events:
        ts, cl, hi, lo = e['ts'], e['close'], e['high'], e['low']
        
        if pos > 0:
            if hi > highest: highest = hi
            
            # Breakeven
            if not be_active and be_mult < 900:
                if hi >= entry_px + be_mult * entry_atr:
                    be_active = True
                    sl_px = entry_px * 1.001
            
            # Trailing
            if be_active and tr_mult < 900:
                trail = highest - tr_mult * entry_atr
                if trail > sl_px: sl_px = trail
            
            # Check exits
            hit_sl = lo <= sl_px
            hit_tp = (tp_mult < 900) and hi >= tp_px
            
            # Signal-based exit
            sig = e['signal']
            signal_exit = False
            if exit_strat == 'SIGNAL_EXIT' and sig is not None:
                signal_exit = sig.get('EXIT_MACD', False)
            
            exit_price = None
            if hit_sl:
                exit_price = sl_px
            elif hit_tp:
                exit_price = tp_px
            elif signal_exit and cl < entry_px:  # Only exit on signal if underwater
                exit_price = cl
            
            if exit_price is not None:
                gross = pos * exit_price
                net = gross * (1 - FEE)
                balance += net
                pnl = net - invested
                if pnl > 0: wins += 1; total_gain += pnl
                else: losses += 1; total_loss += abs(pnl)
                last_exit_ts = ts
                pos = 0.0
                if balance > peak: peak = balance
                dd = (peak - balance) / peak
                if dd > max_dd: max_dd = dd
                continue
        
        else:
            sig = e['signal']
            if sig is not None and sig.get(entry_strat, False):
                if last_exit_ts is not None:
                    if (ts - last_exit_ts).total_seconds() < cooldown_sec:
                        continue
                
                atr = sig['atr']
                if atr <= 0: continue
                
                entry_px = cl
                entry_atr = atr
                highest = cl
                be_active = False
                invested = balance * 0.90
                pos = (invested * (1 - FEE)) / entry_px
                balance -= invested
                sl_px = entry_px - atr * sl_mult
                tp_px = entry_px + atr * tp_mult if tp_mult < 900 else 999999
    
    # Close remaining
    if pos > 0 and events:
        balance += pos * events[-1]['close'] * (1 - FEE)
    
    ret = (balance - 1000) / 10
    trades = wins + losses
    wr = wins / trades * 100 if trades > 0 else 0
    pf = total_gain / total_loss if total_loss > 0 else (float('inf') if total_gain > 0 else 0)
    
    return {'return': ret, 'trades': trades, 'win_rate': wr, 'profit_factor': pf, 
            'max_dd': max_dd*100, 'wins': wins, 'losses': losses}


def split_events(events, n=4):
    sz = len(events) // n
    return [events[i*sz : (i+1)*sz if i < n-1 else len(events)] for i in range(n)]


def run_grid(events, windows, strat_configs, sl_opts, tp_opts, be_opts, tr_opts, cd_opts):
    """Generic grid search."""
    combos = []
    for (entry, exit_s), sl, tp, be, tr, cd in product(strat_configs, sl_opts, tp_opts, be_opts, tr_opts, cd_opts):
        if tp < 900 and tp <= sl: continue  # TP must beat SL
        combos.append((entry, exit_s, sl, tp, be, tr, cd))
    
    results = []
    t0 = time.time()
    
    for idx, (entry, exit_s, sl, tp, be, tr, cd) in enumerate(combos):
        w_rets = []; w_tr = []; w_wr = []; w_pf = []; w_dd = []
        
        for w in windows:
            r = backtest_v3(w, entry, exit_s, sl, tp, be, tr, cd)
            w_rets.append(r['return']); w_tr.append(r['trades'])
            w_wr.append(r['win_rate']); w_pf.append(r['profit_factor'])
            w_dd.append(r['max_dd'])
        
        avg_ret = np.mean(w_rets)
        tot_tr = sum(w_tr)
        avg_wr = np.mean(w_wr)
        fpf = [p for p in w_pf if p < float('inf')]
        avg_pf = np.mean(fpf) if fpf else 0
        pw = sum(1 for r in w_rets if r > 0)
        avg_dd = np.mean(w_dd)
        
        # Quality scoring
        cons = pw / len(windows)
        tq = 1.0
        if tot_tr < 4: tq = 0.3
        elif tot_tr > 150: tq = 0.4
        
        # Sharpe-like: return / drawdown
        risk_adj = avg_ret / max(avg_dd, 0.5)
        
        comp = (avg_ret * (0.3 + 0.7 * cons) + risk_adj * 0.5 + (avg_wr - 50) * 0.05) * tq
        
        results.append({
            'entry': entry, 'exit': exit_s, 'sl': sl, 'tp': tp, 'be': be, 'tr': tr, 'cd': cd,
            'avg_ret': avg_ret, 'tot_tr': tot_tr, 'avg_wr': avg_wr, 'avg_pf': avg_pf,
            'pw': pw, 'w_rets': w_rets, 'comp': comp, 'avg_dd': avg_dd
        })
        
        if (idx+1) % 500 == 0:
            best = max((r for r in results if r['tot_tr'] >= 3), key=lambda x: x['comp'], default=None)
            if best:
                print(f"  [{idx+1:5d}/{len(combos)}] ({time.time()-t0:.0f}s) "
                      f"Best: {best['entry']} SL={best['sl']},TP={best['tp']} → "
                      f"{best['avg_ret']:+.2f}% (W+:{best['pw']}/{len(windows)}, Tr:{best['tot_tr']})", flush=True)
    
    print(f"  ⏱️  {len(combos)} combos in {time.time()-t0:.1f}s", flush=True)
    return [r for r in results if r['tot_tr'] >= 3]


def main():
    print("=" * 90, flush=True)
    print("🔬 BTC/USDT V3 — MACD Refinement + Smart Hold Hybrid", flush=True)
    print("=" * 90, flush=True)
    
    ex = create_exchange()
    print(f"\n📥 Fetching 60 days of 5m data...", flush=True)
    df_5m = fetch_data(ex, SYMBOL, "5m", LIMIT_5M)
    
    px_s, px_e = df_5m.iloc[0]['close'], df_5m.iloc[-1]['close']
    bh = (px_e - px_s) / px_s * 100
    ds = df_5m.iloc[0]['timestamp'].strftime('%Y-%m-%d')
    de = df_5m.iloc[-1]['timestamp'].strftime('%Y-%m-%d')
    print(f"📅 {ds} → {de} | ${px_s:,.0f}→${px_e:,.0f} (B&H: {bh:+.2f}%)\n", flush=True)
    
    # Resample + indicators
    df_idx = df_5m.set_index('timestamp')
    df_15m = df_idx.resample('15min', origin='start_day').agg({
        'open':'first','high':'max','low':'min','close':'last','volume':'sum'
    }).dropna().reset_index()
    df_15m = add_indicators(df_15m)
    print(f"✅ {len(df_15m)} 15m candles ready\n", flush=True)
    
    # Pre-compute
    print(f"🧠 Pre-computing signals...", flush=True)
    t0 = time.time()
    sigs = precompute(df_15m)
    print(f"✅ {len(sigs)} signal points in {time.time()-t0:.1f}s\n", flush=True)
    
    # Signal counts
    strat_names = {
        'MACD': 'MACD Cross (std 12/26)',
        'MACD_RSI': 'MACD + RSI<55',
        'MACD_RSI_200': 'MACD + RSI + EMA200',
        'MACD_SLOPE': 'MACD + EMA50 rising',
        'MACD_FAST': 'MACD Fast (8/17)',
        'MACD_HIST': 'MACD Histogram flip',
        'MACD_ALIGNED': 'MACD + EMA alignment',
        'HOLD_EMA': 'EMA9/21 Golden Cross',
        'HOLD_50X': 'Price Cross EMA50',
        'TREND_RIDE': 'Full Trend Ride',
        'TREND_RIDE_ENTRY': 'Trend Ride Entry',
        'MACD_REVERSAL': 'MACD Reversal (RSI<50)',
        'MACD_DIP': 'MACD + BB Dip',
    }
    print("📊 Signal counts:", flush=True)
    for s in strat_names:
        cnt = sum(1 for v in sigs.values() if v.get(s, False))
        print(f"  {s:20s} {strat_names[s]:30s} → {cnt:4d}", flush=True)
    
    events = build_events(df_5m, sigs)
    windows = split_events(events, 4)
    print(f"\n📋 Windows:", flush=True)
    for i, w in enumerate(windows):
        ps, pe = w[0]['close'], w[-1]['close']
        print(f"  W{i+1}: {w[0]['ts'].strftime('%m/%d')}→{w[-1]['ts'].strftime('%m/%d')} "
              f"${ps:,.0f}→${pe:,.0f} ({(pe-ps)/ps*100:+.1f}%)", flush=True)
    
    # ================================================================
    # PHASE 1: MACD VARIANT GRID (fine-tuned around V2 winner)
    # ================================================================
    print(f"\n{'='*90}", flush=True)
    print(f"🔄 Phase 1: MACD Variant Grid Search", flush=True)
    print(f"{'='*90}", flush=True)
    
    macd_strats = [
        ('MACD', 'SL_TP'),
        ('MACD_RSI', 'SL_TP'),
        ('MACD_RSI_200', 'SL_TP'),
        ('MACD_SLOPE', 'SL_TP'),
        ('MACD_FAST', 'SL_TP'),
        ('MACD_HIST', 'SL_TP'),
        ('MACD_ALIGNED', 'SL_TP'),
        ('MACD_REVERSAL', 'SL_TP'),
        ('MACD_DIP', 'SL_TP'),
        # Signal-based exit variants
        ('MACD', 'SIGNAL_EXIT'),
        ('MACD_RSI', 'SIGNAL_EXIT'),
    ]
    
    sl_opts = [1.5, 2.0, 2.5, 3.0, 3.5]
    tp_opts = [2.0, 3.0, 4.0, 5.0, 6.0, 8.0, 999]  # 999 = trail only
    be_opts = [1.5, 2.0, 3.0, 999]
    tr_opts = [0.5, 0.8, 1.0, 1.5, 999]
    cd_opts = [600, 900, 1800]  # 10min, 15min, 30min
    
    r1 = run_grid(events, windows, macd_strats, sl_opts, tp_opts, be_opts, tr_opts, cd_opts)
    r1.sort(key=lambda x: x['comp'], reverse=True)
    
    # ================================================================
    # PHASE 2: SMART HOLD (fewer trades, ride trends)
    # ================================================================
    print(f"\n{'='*90}", flush=True)
    print(f"🔄 Phase 2: Smart Hold Grid Search", flush=True)
    print(f"{'='*90}", flush=True)
    
    hold_strats = [
        ('HOLD_EMA', 'SL_TP'),
        ('HOLD_EMA', 'SIGNAL_EXIT'),
        ('HOLD_50X', 'SL_TP'),
        ('HOLD_50X', 'SIGNAL_EXIT'),
        ('TREND_RIDE_ENTRY', 'SL_TP'),
        ('TREND_RIDE_ENTRY', 'SIGNAL_EXIT'),
    ]
    
    # Wider SL for hold strategies (give room to breathe)
    sl_hold = [2.0, 3.0, 4.0, 5.0, 6.0]
    tp_hold = [4.0, 6.0, 8.0, 10.0, 999]  # Let winners run
    be_hold = [2.0, 3.0, 999]
    tr_hold = [0.8, 1.2, 2.0, 3.0, 999]
    cd_hold = [1800, 3600]  # 30min, 1h
    
    r2 = run_grid(events, windows, hold_strats, sl_hold, tp_hold, be_hold, tr_hold, cd_hold)
    r2.sort(key=lambda x: x['comp'], reverse=True)
    
    # ================================================================
    # COMBINED RESULTS
    # ================================================================
    all_valid = r1 + r2
    all_valid.sort(key=lambda x: x['comp'], reverse=True)
    
    nw = len(windows)
    print(f"\n{'='*150}", flush=True)
    print(f"🏆 OVERALL TOP 40", flush=True)
    print(f"{'='*150}", flush=True)
    print(f"{'#':<4} {'Entry':<20} {'Exit':<12} {'SL':>4} {'TP':>4} {'BE':>4} {'TR':>4} {'CD':>5} | "
          f"{'AvgR':>7} {'WR':>5} {'PF':>5} {'W+':>2}/{nw} {'Tr':>5} {'DD':>5} | Per-window", flush=True)
    print("-"*150, flush=True)
    
    for i, r in enumerate(all_valid[:40], 1):
        wr = ", ".join(f"{x:+.1f}%" for x in r['w_rets'])
        tp_s = "TRAIL" if r['tp'] >= 900 else f"{r['tp']:.1f}"
        be_s = "OFF" if r['be'] >= 900 else f"{r['be']:.1f}"
        tr_s = "OFF" if r['tr'] >= 900 else f"{r['tr']:.1f}"
        print(f"  {i:<3} {r['entry']:<20} {r['exit']:<12} {r['sl']:>4.1f} {tp_s:>5} {be_s:>4} {tr_s:>4} "
              f"{r['cd']:>5} | {r['avg_ret']:>+6.2f}% {r['avg_wr']:>4.0f}% {r['avg_pf']:>4.2f} "
              f"{r['pw']:>2}/{nw} {r['tot_tr']:>4} {r['avg_dd']:>4.1f}% | {wr}", flush=True)
    
    # ================================================================
    # BEST PER CATEGORY
    # ================================================================
    print(f"\n{'='*90}", flush=True)
    print(f"📊 BEST PER CATEGORY", flush=True)
    print(f"{'='*90}", flush=True)
    
    # Best overall
    if all_valid:
        b = all_valid[0]
        full = backtest_v3(events, b['entry'], b['exit'], b['sl'], b['tp'], b['be'], b['tr'], b['cd'])
        alpha = full['return'] - bh
        tp_s = "TRAIL" if b['tp'] >= 900 else str(b['tp'])
        be_s = "OFF" if b['be'] >= 900 else str(b['be'])
        tr_s = "OFF" if b['tr'] >= 900 else str(b['tr'])
        print(f"\n  🥇 BEST OVERALL: {b['entry']} ({b['exit']})", flush=True)
        print(f"     SL={b['sl']}, TP={tp_s}, BE={be_s}, TR={tr_s}, CD={b['cd']}s", flush=True)
        print(f"     Full 60d: {full['return']:+.2f}% | B&H: {bh:+.2f}% | Alpha: {alpha:+.2f}%", flush=True)
        print(f"     Trades: {full['trades']} | WR: {full['win_rate']:.0f}% | PF: {full['profit_factor']:.2f}", flush=True)
        wr = ", ".join(f"{x:+.1f}%" for x in b['w_rets'])
        print(f"     Windows: {wr}", flush=True)
    
    # Best consistent (all windows positive)
    consistent = [r for r in all_valid if r['pw'] == nw]
    if consistent:
        consistent.sort(key=lambda x: x['avg_ret'], reverse=True)
        print(f"\n  💎 MOST CONSISTENT (all {nw} windows profitable):", flush=True)
        for i, r in enumerate(consistent[:5], 1):
            full = backtest_v3(events, r['entry'], r['exit'], r['sl'], r['tp'], r['be'], r['tr'], r['cd'])
            wr = ", ".join(f"{x:+.1f}%" for x in r['w_rets'])
            tp_s = "TRAIL" if r['tp'] >= 900 else str(r['tp'])
            be_s = "OFF" if r['be'] >= 900 else str(r['be'])
            tr_s = "OFF" if r['tr'] >= 900 else str(r['tr'])
            print(f"     {i}. {r['entry']}({r['exit']}) SL={r['sl']},TP={tp_s},BE={be_s},TR={tr_s},CD={r['cd']} → "
                  f"Avg:{r['avg_ret']:+.2f}%, Full:{full['return']:+.2f}%, WR:{r['avg_wr']:.0f}%, Tr:{r['tot_tr']}", flush=True)
            print(f"        Windows: {wr}", flush=True)
    else:
        print(f"\n  💎 No combination profitable in ALL {nw} windows.", flush=True)
    
    # Best risk-adjusted
    risk_adj = sorted(all_valid, key=lambda x: x['avg_ret'] / max(x['avg_dd'], 0.3), reverse=True)
    if risk_adj:
        r = risk_adj[0]
        full = backtest_v3(events, r['entry'], r['exit'], r['sl'], r['tp'], r['be'], r['tr'], r['cd'])
        print(f"\n  🛡️  BEST RISK-ADJUSTED: {r['entry']}({r['exit']}) "
              f"SL={r['sl']},TP={r['tp']}", flush=True)
        print(f"     Return:{r['avg_ret']:+.2f}%, DD:{r['avg_dd']:.1f}%, "
              f"Full:{full['return']:+.2f}%, Tr:{full['trades']}", flush=True)
    
    # Best "beats buy&hold in bear window" (W4 positive)
    bear_winners = [r for r in all_valid if r['w_rets'][3] > 0 and r['avg_ret'] > 0]
    if bear_winners:
        bear_winners.sort(key=lambda x: x['avg_ret'], reverse=True)
        r = bear_winners[0]
        print(f"\n  🐻 BEST IN BEAR MARKET (W4 positive + overall positive):", flush=True)
        print(f"     {r['entry']}({r['exit']}) SL={r['sl']},TP={r['tp']} → "
              f"Avg:{r['avg_ret']:+.2f}%, W4:{r['w_rets'][3]:+.2f}%", flush=True)
    
    print(f"\n{'='*90}", flush=True)
    print(f"✅ Optimization complete.", flush=True)
    print(f"{'='*90}", flush=True)


if __name__ == "__main__":
    main()
