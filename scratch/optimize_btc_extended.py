"""
BTC/USDT FAST Optimizer — Spot Long-Only with Regime Filter.

KEY OPTIMIZATION: Pre-compute ALL signals once, then only vary SL/TP/BE/TR/Threshold
parameters in a pure-arithmetic loop. This is ~100x faster than recomputing
signals for each parameter combination.

Uses PUBLIC Binance production API for OHLCV data.
Tests across 4 historical windows (~60 days) for robustness.
"""
import sys
import os
import pandas as pd
import numpy as np
import time
from itertools import product
import ccxt

sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

from config import Config
from strategies import QuantitativeStrategy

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
            if len(all_ohlcv) % 3000 == 0:
                print(f"    ... fetched {len(all_ohlcv)}/{limit} candles", flush=True)
        df = pd.DataFrame(all_ohlcv, columns=['timestamp', 'open', 'high', 'low', 'close', 'volume'])
        df['timestamp'] = pd.to_datetime(df['timestamp'], unit='ms')
        df = df.drop_duplicates(subset='timestamp').reset_index(drop=True)
        return df
    except Exception as e:
        print(f"Error fetching data: {e}", flush=True)
        return None


def precompute_signals(df_5m, df_15m, df_1h):
    """
    Pre-compute raw signal inputs and ATR values for each 5m candle.
    Returns a list of dicts with: timestamp, close, high, low, atr, signal_data
    `signal_data` is a dict with: regime, guards_passed, bullish_score, range_direction, range_score
    """
    print("  Pre-computing raw signals (fast vector/binary-search version)...", flush=True)
    t0 = time.time()
    
    # 1. Pre-compute signal components on the 15m timeframe
    raw_signals_15m = {}  # timestamp -> signal_data dict
    
    ts_15m_arr = df_15m['timestamp'].values
    ts_1h_arr = df_1h['timestamp'].values
    
    for j in range(15, len(df_15m)):
        t_15m = ts_15m_arr[j]
        # np.searchsorted finds insertion point. Since we want <= t_15m:
        k = np.searchsorted(ts_1h_arr, t_15m, side='right') - 1
        if k < 10:
            continue
            
        a15 = df_15m.iloc[:j+1]
        a1h = df_1h.iloc[:k+1]
        
        # Determine regime
        regime = QuantitativeStrategy.detect_market_regime(a1h)
        
        # Bullish score & guards
        bullish_score, details = QuantitativeStrategy.calculate_quantitative_score(a15, a1h)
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
                
        # Range scoring
        range_direction, range_score, _ = QuantitativeStrategy.calculate_range_score(a15, a1h)
        
        raw_signals_15m[pd.Timestamp(t_15m)] = {
            'regime': regime,
            'guards_passed': guards_passed,
            'bullish_score': bullish_score,
            'range_direction': range_direction,
            'range_score': range_score
        }
            
    print(f"  Pre-computed raw signals for {len(raw_signals_15m)} candles in {time.time() - t0:.1f}s", flush=True)
    
    # 2. Map them to 5m event candles
    atr_col = f"ATRr_{Config.ATR_PERIOD}"
    events = []
    
    total = len(df_5m)
    
    ts_5m_arr = df_5m['timestamp'].values
    close_5m_arr = df_5m['close'].values
    high_5m_arr = df_5m['high'].values
    low_5m_arr = df_5m['low'].values
    
    atr_dict = dict(zip(df_15m['timestamp'], df_15m[atr_col]))
    
    for i in range(50, total):
        ts = pd.Timestamp(ts_5m_arr[i])
        t_15m_start = ts.floor('15Min')
        t_completed_15m = t_15m_start - pd.Timedelta(minutes=15)
        
        atr = atr_dict.get(t_completed_15m)
        if atr is None or np.isnan(atr):
            continue
            
        signal = None
        # Signal is evaluated on the first 5m candle of the 15m window (i.e. ts == t_15m_start)
        if ts == t_15m_start:
            signal = raw_signals_15m.get(t_15m_start)
                
        events.append({
            'idx': i,
            'ts': ts,
            'close': float(close_5m_arr[i]),
            'high': float(high_5m_arr[i]),
            'low': float(low_5m_arr[i]),
            'atr': float(atr),
            'signal': signal, # dict or None
        })
        
    print(f"  ✅ Pre-computed {len(events)} events in {time.time() - t0:.1f}s total.", flush=True)
    return events


def fast_backtest(events, sl_mult, tp_mult, be_mult, tr_mult, min_score, range_score_thresh, cooldown_sec=900):
    """
    Ultra-fast backtest using pre-computed raw signals.
    Evaluates thresholds on the fly.
    """
    balance = 1000.0
    position = 0.0
    entry_price = 0.0
    sl_price = 0.0
    tp_price = 0.0
    highest = 0.0
    be_active = False
    invested = 0.0
    last_sl_ts = None
    alloc = Config.TRADE_ALLOCATION_PCT
    
    wins = 0
    losses = 0
    total_gain = 0.0
    total_loss = 0.0
    
    for e in events:
        ts = e['ts']
        close = e['close']
        high = e['high']
        low = e['low']
        atr = e['atr']
        
        if position > 0:
            # Monitor position
            if high > highest:
                highest = high
            
            if not be_active:
                if high >= entry_price + be_mult * atr:
                    be_active = True
                    sl_price = entry_price * 1.0022
            
            if be_active:
                trail = highest - tr_mult * atr
                if trail > sl_price:
                    sl_price = trail
            
            # SL hit
            if low <= sl_price:
                gross = position * sl_price
                fee = gross * 0.001
                net = gross - fee
                balance += net
                pnl = net - invested
                if pnl > 0:
                    wins += 1
                    total_gain += pnl
                else:
                    losses += 1
                    total_loss += abs(pnl)
                last_sl_ts = ts
                position = 0.0
                continue
            
            # TP hit
            if high >= tp_price:
                gross = position * tp_price
                fee = gross * 0.001
                net = gross - fee
                balance += net
                pnl = net - invested
                wins += 1
                total_gain += pnl
                position = 0.0
                continue
        
        else:
            # Check for entry signal
            sig_data = e['signal']
            if sig_data is not None:
                # Evaluate regime
                regime = sig_data['regime']
                is_buy = False
                
                if regime == 'UPTREND':
                    if sig_data['guards_passed'] and sig_data['bullish_score'] >= min_score:
                        is_buy = True
                elif regime == 'RANGE':
                    if sig_data['range_direction'] == 'LONG' and sig_data['range_score'] >= range_score_thresh:
                        is_buy = True
                
                if is_buy:
                    # Cooldown check
                    if last_sl_ts is not None:
                        elapsed = (ts - last_sl_ts).total_seconds()
                        if elapsed < cooldown_sec:
                            continue
                    
                    entry_price = close
                    highest = close
                    be_active = False
                    invested = balance * alloc
                    buy_fee = invested * 0.001
                    position = (invested - buy_fee) / entry_price
                    balance -= invested
                    sl_price = entry_price - atr * sl_mult
                    tp_price = entry_price + atr * tp_mult
    
    # Close remaining position at last price
    if position > 0 and events:
        last_close = events[-1]['close']
        gross = position * last_close
        fee = gross * 0.001
        balance += gross - fee
    
    total_return = (balance - 1000.0) / 1000.0 * 100
    total_trades = wins + losses
    win_rate = (wins / total_trades * 100) if total_trades > 0 else 0
    pf = total_gain / total_loss if total_loss > 0 else (float('inf') if total_gain > 0 else 0)
    
    return {
        'return': total_return,
        'trades': total_trades,
        'win_rate': win_rate,
        'profit_factor': pf,
    }


def split_events_into_windows(events, num_windows=4):
    """Split pre-computed events into N windows."""
    total = len(events)
    window_size = total // num_windows
    windows = []
    for w in range(num_windows):
        start = w * window_size
        end = (w + 1) * window_size if w < num_windows - 1 else total
        window = events[start:end]
        if len(window) > 100:
            windows.append(window)
    return windows


def main():
    print("=" * 70, flush=True)
    print("🔬 BTC/USDT MULTI-DIMENSIONAL FAST OPTIMIZER — Spot Long-Only", flush=True)
    print("   Pre-compute raw scores once, then grid search 6 dimensions", flush=True)
    print("=" * 70, flush=True)
    
    print(f"\n📡 Connecting to Binance public API...", flush=True)
    exchange = create_public_exchange()
    print(f"✅ Connected.\n", flush=True)
    
    print(f"📥 Fetching ~60 days of 5m data ({LIMIT_5M} candles)...", flush=True)
    df_5m_raw = fetch_paginated_data(exchange, SYMBOL, "5m", LIMIT_5M)
    print(f"📥 Fetching ~60 days of 1h data ({LIMIT_1H} candles)...", flush=True)
    df_1h_raw = fetch_paginated_data(exchange, SYMBOL, "1h", LIMIT_1H)
    
    if df_5m_raw is None or df_1h_raw is None:
        print("❌ Failed to fetch data.", flush=True)
        return
    
    print(f"\n✅ Fetched {len(df_5m_raw)} candles of 5m, {len(df_1h_raw)} candles of 1h", flush=True)
    
    date_start = df_5m_raw.iloc[0]['timestamp'].strftime('%Y-%m-%d')
    date_end = df_5m_raw.iloc[-1]['timestamp'].strftime('%Y-%m-%d')
    price_start = df_5m_raw.iloc[0]['close']
    price_end = df_5m_raw.iloc[-1]['close']
    buy_hold = (price_end - price_start) / price_start * 100
    print(f"📅 Period: {date_start} → {date_end}", flush=True)
    print(f"💰 BTC: ${price_start:,.0f} → ${price_end:,.0f} (Buy&Hold: {buy_hold:+.2f}%)", flush=True)
    
    # Resample & indicators
    print(f"\n📊 Resampling & adding indicators...", flush=True)
    df_5m_indexed = df_5m_raw.set_index('timestamp')
    df_15m_raw = df_5m_indexed.resample('15Min', origin='start_day').agg({
        'open': 'first', 'high': 'max', 'low': 'min', 'close': 'last', 'volume': 'sum'
    }).dropna().reset_index()
    
    df_5m = QuantitativeStrategy.add_indicators(df_5m_raw.copy(), timeframe="5m")
    df_15m = QuantitativeStrategy.add_indicators(df_15m_raw.copy(), timeframe="15m")
    df_1h = QuantitativeStrategy.add_indicators(df_1h_raw.copy(), timeframe="1h")
    print(f"✅ {len(df_5m)} 5m, {len(df_15m)} 15m, {len(df_1h)} 1h candles ready", flush=True)
    
    # ================================================================
    # PRE-COMPUTE SIGNALS (the expensive part — done ONCE)
    # ================================================================
    print(f"\n🧠 Phase 1: Pre-computing raw signals for FULL dataset...", flush=True)
    t0 = time.time()
    all_events = precompute_signals(df_5m, df_15m, df_1h)
    t1 = time.time()
    print(f"⏱️  Signal pre-computation took {t1-t0:.1f}s\n", flush=True)
    
    # Split into windows
    NUM_WINDOWS = 4
    windows = split_events_into_windows(all_events, num_windows=NUM_WINDOWS)
    print(f"📋 Split into {len(windows)} test windows:", flush=True)
    for i, w in enumerate(windows):
        ts_s = w[0]['ts'].strftime('%Y-%m-%d')
        ts_e = w[-1]['ts'].strftime('%Y-%m-%d')
        p_s = w[0]['close']
        p_e = w[-1]['close']
        bh = (p_e - p_s) / p_s * 100
        print(f"  W{i+1}: {ts_s} → {ts_e} | ${p_s:,.0f}→${p_e:,.0f} ({bh:+.1f}%) | {len(w)} events", flush=True)
    
    # ================================================================
    # FAST GRID SEARCH (pure arithmetic — 6 dimensions)
    # ================================================================
    sl_options = [0.8, 1.2, 1.5, 2.0, 2.5]
    tp_options = [1.5, 2.0, 2.5, 3.0, 4.0, 5.0]
    be_options = [0.8, 1.2, 1.5, 2.0, 999]  # 999 = no breakeven / trailing stop
    tr_options = [0.8, 1.2, 1.5, 2.0]
    min_score_options = [50, 60, 70, 75, 80]
    range_score_options = [30, 35, 40, 999]  # 999 = do not trade ranges
    
    combos = [(sl, tp, be, tr, ms, rs) for sl, tp, be, tr, ms, rs in product(
        sl_options, tp_options, be_options, tr_options, min_score_options, range_score_options
    ) if tp > sl]
    
    print(f"\n🔄 Phase 2: Grid Search — {len(combos)} combos × {len(windows)} windows", flush=True)
    print(f"   (Using pre-computed signals — this is FAST!)\n", flush=True)
    
    all_results = []
    t_start = time.time()
    
    for idx, (sl, tp, be, tr, ms, rs) in enumerate(combos):
        w_returns = []
        w_trades = []
        w_wrs = []
        w_pfs = []
        
        for w_events in windows:
            r = fast_backtest(w_events, sl, tp, be, tr, ms, rs)
            w_returns.append(r['return'])
            w_trades.append(r['trades'])
            w_wrs.append(r['win_rate'])
            w_pfs.append(r['profit_factor'])
        
        avg_ret = np.mean(w_returns)
        total_trades = sum(w_trades)
        avg_wr = np.mean(w_wrs)
        finite_pfs = [p for p in w_pfs if p < float('inf')]
        avg_pf = np.mean(finite_pfs) if finite_pfs else 0
        profitable_w = sum(1 for r in w_returns if r > 0)
        
        # Penalize overtrading: keep trade counts reasonable
        trade_penalty = 1.0
        if total_trades < 4:
            trade_penalty = 0.2  # too few trades
        elif total_trades > 80:
            trade_penalty = 0.5  # overtrading (churning commissions)
            
        # Composite score
        consistency = profitable_w / len(windows)
        composite = (avg_ret * (0.4 + 0.6 * consistency) + (avg_wr - 50) * 0.05) * trade_penalty
        
        all_results.append({
            'sl': sl, 'tp': tp, 'be': be, 'tr': tr, 'ms': ms, 'rs': rs,
            'avg_return': avg_ret, 'total_trades': total_trades,
            'avg_wr': avg_wr, 'avg_pf': avg_pf,
            'profitable_windows': profitable_w,
            'window_returns': w_returns, 'composite': composite,
        })
        
        if (idx + 1) % 500 == 0:
            best_so_far = max((r for r in all_results if r['total_trades'] >= 3), 
                            key=lambda x: x['composite'], default=None)
            elapsed = time.time() - t_start
            if best_so_far:
                rs_str = "OFF" if best_so_far['rs'] == 999 else str(best_so_far['rs'])
                print(f"  [{idx+1:5d}/{len(combos)}] ({elapsed:.0f}s) Best: SL={best_so_far['sl']}, TP={best_so_far['tp']}, "
                      f"BE={best_so_far['be']}, TR={best_so_far['tr']}, MS={best_so_far['ms']}, RS={rs_str} → "
                      f"{best_so_far['avg_return']:+.2f}% "
                      f"(W+: {best_so_far['profitable_windows']}/{len(windows)} | Tr: {best_so_far['total_trades']})", flush=True)
    
    t_grid = time.time() - t_start
    print(f"\n⏱️  Grid search completed in {t_grid:.1f}s", flush=True)
    
    # ================================================================
    # RESULTS
    # ================================================================
    valid = [r for r in all_results if r['total_trades'] >= 3]
    valid.sort(key=lambda x: x['composite'], reverse=True)
    
    print(f"\n{'='*120}", flush=True)
    print(f"🏆 TOP 20 PARAMETER COMBINATIONS (sorted by composite score)", flush=True)
    print(f"{'='*120}", flush=True)
    print(f"{'#':<4} {'SL':>4} {'TP':>4} {'BE':>4} {'TR':>4} {'MS':>3} {'RS':>4} | {'AvgRet':>8} {'WR':>6} {'PF':>6} {'W+':>3}/{len(windows)} {'Tr':>4} | Per-window returns", flush=True)
    print(f"{'-'*120}", flush=True)
    
    for rank, r in enumerate(valid[:20], 1):
        wr_str = ", ".join(f"{ret:+.1f}%" for ret in r['window_returns'])
        rs_str = "OFF" if r['rs'] == 999 else f"{r['rs']:>3}"
        print(f"  {rank:<3} {r['sl']:>4.1f} {r['tp']:>4.1f} {r['be']:>4.1f} {r['tr']:>4.1f} {r['ms']:>3d} {rs_str:>4} | "
              f"{r['avg_return']:>+7.2f}% {r['avg_wr']:>5.1f}% {r['avg_pf']:>5.2f} "
              f"{r['profitable_windows']:>2}/{len(windows)} {r['total_trades']:>3} | {wr_str}", flush=True)
    
    # ================================================================
    # FULL 60-DAY VALIDATION WITH BEST PARAMS
    # ================================================================
    if valid:
        best = valid[0]
        print(f"\n{'='*70}", flush=True)
        print(f"🥇 BEST PARAMETERS", flush=True)
        print(f"{'='*70}", flush=True)
        print(f"  STOP_LOSS_ATR_MULTIPLIER      = {best['sl']}", flush=True)
        print(f"  TAKE_PROFIT_ATR_MULTIPLIER     = {best['tp']}", flush=True)
        print(f"  BREAKEVEN_ATR_TRIGGER          = {best['be']}", flush=True)
        print(f"  TRAILING_STOP_ATR_MULTIPLIER   = {best['tr']}", flush=True)
        print(f"  MIN_SCORE_THRESHOLD            = {best['ms']}", flush=True)
        print(f"  RANGE_SCORE_THRESHOLD          = {'OFF' if best['rs'] == 999 else best['rs']}", flush=True)
        
        for i, ret in enumerate(best['window_returns']):
            status = "✅" if ret > 0 else "❌"
            print(f"  Window {i+1}: {ret:+.2f}% {status}", flush=True)
        
        # Full validation
        print(f"\n📊 Full 60-day validation...", flush=True)
        full = fast_backtest(all_events, best['sl'], best['tp'], best['be'], best['tr'], best['ms'], best['rs'])
        
        print(f"\n{'='*70}", flush=True)
        print(f"📈 FULL 60-DAY BACKTEST — OPTIMAL PARAMS", flush=True)
        print(f"{'='*70}", flush=True)
        print(f"  Period           : {date_start} → {date_end}", flush=True)
        print(f"  Buy & Hold       : {buy_hold:+.2f}%", flush=True)
        print(f"  Strategy Return  : {full['return']:+.2f}%", flush=True)
        print(f"  Total Trades     : {full['trades']}", flush=True)
        print(f"  Win Rate         : {full['win_rate']:.1f}%", flush=True)
        print(f"  Profit Factor    : {full['profit_factor']:.2f}", flush=True)
        
        alpha = full['return'] - buy_hold
        print(f"  Alpha vs B&H     : {alpha:+.2f}%", flush=True)
        
        if full['return'] > 0:
            print(f"\n  🎯 Strategy is PROFITABLE: {full['return']:+.2f}%!", flush=True)
        if alpha > 0:
            print(f"  🏆 Strategy BEATS Buy & Hold by {alpha:.2f}pp!", flush=True)
        elif alpha > -2:
            print(f"  ⚠️  Strategy slightly trails B&H but with much lower risk exposure", flush=True)
        else:
            print(f"  ❌ Strategy underperforms B&H by {abs(alpha):.2f}pp", flush=True)
        
        print(f"{'='*70}", flush=True)
        
        # Also show stats by category
        print(f"\n📊 ANALYSIS: Results grouped by risk profile", flush=True)
        print(f"{'-'*70}", flush=True)
        
        # Best conservative (high WR, low drawdown)
        conservative = sorted([r for r in valid if r['avg_wr'] >= 55 and r['profitable_windows'] >= 3], 
                            key=lambda x: x['avg_return'], reverse=True)
        if conservative:
            c = conservative[0]
            print(f"  🛡️  Best Conservative (WR≥55%, 3+/4 windows):", flush=True)
            print(f"     SL={c['sl']}, TP={c['tp']}, BE={c['be']}, TR={c['tr']}, MS={c['ms']}, RS={'OFF' if c['rs']==999 else c['rs']} → "
                  f"{c['avg_return']:+.2f}%, WR={c['avg_wr']:.0f}%, PF={c['avg_pf']:.2f}", flush=True)
        
        # Best aggressive (highest return)
        aggressive = sorted(valid, key=lambda x: x['avg_return'], reverse=True)
        if aggressive:
            a = aggressive[0]
            print(f"  🚀 Best Aggressive (highest avg return):", flush=True)
            print(f"     SL={a['sl']}, TP={a['tp']}, BE={a['be']}, TR={a['tr']}, MS={a['ms']}, RS={'OFF' if a['rs']==999 else a['rs']} → "
                  f"{a['avg_return']:+.2f}%, WR={a['avg_wr']:.0f}%, PF={a['avg_pf']:.2f}", flush=True)
        
        # Best consistent (all 4 windows profitable)
        consistent = sorted([r for r in valid if r['profitable_windows'] == len(windows)], 
                          key=lambda x: x['avg_return'], reverse=True)
        if consistent:
            co = consistent[0]
            print(f"  💎 Best Consistent (ALL {len(windows)} windows profitable):", flush=True)
            print(f"     SL={co['sl']}, TP={co['tp']}, BE={co['be']}, TR={co['tr']}, MS={co['ms']}, RS={'OFF' if co['rs']==999 else co['rs']} → "
                  f"{co['avg_return']:+.2f}%, WR={co['avg_wr']:.0f}%, PF={co['avg_pf']:.2f}", flush=True)
        else:
            print(f"  💎 No combination was profitable across ALL {len(windows)} windows.", flush=True)
        
        print(f"{'='*70}", flush=True)
    else:
        print("\n❌ No profitable parameter combination found.", flush=True)


if __name__ == "__main__":
    main()
