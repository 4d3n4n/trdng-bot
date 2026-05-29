"""
BTC/USDT V2 Optimizer — Tests MULTIPLE signal strategies to find real edge.

The V1 optimizer showed the current complex scoring (OB + VP + VSA + Regime)
produces only 6 trades in 60 days → no edge. This V2 tests simpler, higher-
frequency approaches:

  Strategy A: "Pullback in Trend" — EMA alignment + RSI dip
  Strategy B: "MACD Momentum"    — MACD cross-up + trend filter
  Strategy C: "BB Bounce"        — Bollinger Band lower touch + CMF confirm
  Strategy D: "StochRSI Oversold"— StochRSI < 20 cross-up + EMA filter
  Strategy E: "Multi-Confirm"    — 3 of 5 conditions met (flexible)

Each strategy is tested with multiple SL/TP/BE/TR parameters.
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

SYMBOL = "BTC/USDT"
LIMIT_5M = 17280   # ~60 days
LIMIT_1H = 1440
FEE_RATE = 0.001   # 0.1% per side


def create_exchange():
    ex = ccxt.binance({'enableRateLimit': True, 'options': {'defaultType': 'spot'}})
    ex.load_markets()
    return ex


def fetch_data(exchange, symbol, timeframe, limit):
    tf_ms = {"5m": 5*60*1000, "15m": 15*60*1000, "1h": 60*60*1000}[timeframe]
    all_ohlcv = []
    now = exchange.milliseconds()
    since = now - (limit * tf_ms)
    while len(all_ohlcv) < limit:
        chunk = min(1000, limit - len(all_ohlcv))
        ohlcv = exchange.fetch_ohlcv(symbol, timeframe, since=since, limit=chunk)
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


def add_indicators(df):
    """Add all indicators needed for the 5 strategies, directly with numpy/pandas."""
    c = df['close'].values.astype(float)
    h = df['high'].values.astype(float)
    l = df['low'].values.astype(float)
    v = df['volume'].values.astype(float)
    o = df['open'].values.astype(float)

    # EMAs
    df['EMA_9'] = df['close'].ewm(span=9, adjust=False).mean()
    df['EMA_21'] = df['close'].ewm(span=21, adjust=False).mean()
    df['EMA_50'] = df['close'].ewm(span=50, adjust=False).mean()
    df['EMA_200'] = df['close'].ewm(span=200, adjust=False).mean()

    # RSI 14
    delta = df['close'].diff()
    gain = delta.where(delta > 0, 0).ewm(alpha=1/14, adjust=False).mean()
    loss = (-delta.where(delta < 0, 0)).ewm(alpha=1/14, adjust=False).mean()
    rs = gain / loss.replace(0, np.nan)
    df['RSI_14'] = 100 - (100 / (1 + rs))

    # ATR 14
    tr = pd.DataFrame({
        'hl': df['high'] - df['low'],
        'hc': (df['high'] - df['close'].shift(1)).abs(),
        'lc': (df['low'] - df['close'].shift(1)).abs()
    }).max(axis=1)
    df['ATR_14'] = tr.ewm(span=14, adjust=False).mean()

    # MACD
    ema12 = df['close'].ewm(span=12, adjust=False).mean()
    ema26 = df['close'].ewm(span=26, adjust=False).mean()
    df['MACD'] = ema12 - ema26
    df['MACD_signal'] = df['MACD'].ewm(span=9, adjust=False).mean()
    df['MACD_hist'] = df['MACD'] - df['MACD_signal']

    # Bollinger Bands
    sma20 = df['close'].rolling(20).mean()
    std20 = df['close'].rolling(20).std()
    df['BB_upper'] = sma20 + 2 * std20
    df['BB_lower'] = sma20 - 2 * std20
    df['BB_mid'] = sma20
    df['BB_pct'] = (df['close'] - df['BB_lower']) / (df['BB_upper'] - df['BB_lower'])

    # Stochastic RSI
    rsi_series = df['RSI_14']
    rsi_min = rsi_series.rolling(14).min()
    rsi_max = rsi_series.rolling(14).max()
    stoch_rsi = (rsi_series - rsi_min) / (rsi_max - rsi_min).replace(0, np.nan)
    df['StochRSI_K'] = stoch_rsi.rolling(3).mean() * 100
    df['StochRSI_D'] = df['StochRSI_K'].rolling(3).mean()

    # CMF (Chaikin Money Flow)
    mfm = ((c - l) - (h - c)) / np.where((h - l) == 0, np.nan, h - l)
    mfv = mfm * v
    df['CMF_20'] = pd.Series(mfv).rolling(20).sum() / pd.Series(v).rolling(20).sum()

    # ADX 14
    plus_dm = np.where((h[1:] - h[:-1]) > (l[:-1] - l[1:]), np.maximum(h[1:] - h[:-1], 0), 0)
    minus_dm = np.where((l[:-1] - l[1:]) > (h[1:] - h[:-1]), np.maximum(l[:-1] - l[1:], 0), 0)
    plus_dm = np.concatenate([[0], plus_dm])
    minus_dm = np.concatenate([[0], minus_dm])

    atr_s = tr.ewm(span=14, adjust=False).mean()
    plus_di = 100 * pd.Series(plus_dm).ewm(span=14, adjust=False).mean() / atr_s.replace(0, np.nan)
    minus_di = 100 * pd.Series(minus_dm).ewm(span=14, adjust=False).mean() / atr_s.replace(0, np.nan)
    dx = 100 * (plus_di - minus_di).abs() / (plus_di + minus_di).replace(0, np.nan)
    df['ADX_14'] = dx.ewm(span=14, adjust=False).mean()

    # Volume SMA
    df['Vol_SMA_20'] = df['volume'].rolling(20).mean()

    return df


def precompute_signals_v2(df_15m):
    """
    Pre-compute signal conditions for ALL 5 strategies on 15m candles.
    Returns dict: timestamp -> signal_dict
    """
    signals = {}
    n = len(df_15m)

    ema9 = df_15m['EMA_9'].values
    ema21 = df_15m['EMA_21'].values
    ema50 = df_15m['EMA_50'].values
    ema200 = df_15m['EMA_200'].values
    rsi = df_15m['RSI_14'].values
    close = df_15m['close'].values
    macd = df_15m['MACD'].values
    macd_sig = df_15m['MACD_signal'].values
    macd_hist = df_15m['MACD_hist'].values
    bb_lower = df_15m['BB_lower'].values
    bb_pct = df_15m['BB_pct'].values
    stoch_k = df_15m['StochRSI_K'].values
    stoch_d = df_15m['StochRSI_D'].values
    cmf = df_15m['CMF_20'].values
    adx = df_15m['ADX_14'].values
    atr = df_15m['ATR_14'].values
    vol = df_15m['volume'].values
    vol_sma = df_15m['Vol_SMA_20'].values
    ts_arr = df_15m['timestamp'].values

    for i in range(201, n - 1):  # Use -2 (closed candle)
        j = i  # closed candle index

        if np.isnan(atr[j]) or atr[j] == 0:
            continue

        sig = {
            'atr': float(atr[j]),
            'close': float(close[j]),
        }

        # ---- Strategy A: Pullback in Trend ----
        # EMA_9 > EMA_21 > EMA_50 (trend aligned) + RSI dip
        trend_aligned = ema9[j] > ema21[j] > ema50[j]
        above_ema200 = close[j] > ema200[j]
        rsi_pullback = rsi[j] < 45  # Pulled back from recent move

        sig['A'] = trend_aligned and above_ema200 and rsi_pullback

        # ---- Strategy B: MACD Momentum ----
        # MACD crosses above signal line + price above EMA50
        macd_cross_up = macd[j] > macd_sig[j] and macd[j-1] <= macd_sig[j-1]
        sig['B'] = macd_cross_up and close[j] > ema50[j]

        # ---- Strategy C: BB Bounce ----
        # Price touches/crosses lower BB + CMF positive (accumulation)
        bb_touch = bb_pct[j] < 0.1  # Near lower band
        cmf_pos = cmf[j] > 0 if not np.isnan(cmf[j]) else False
        sig['C'] = bb_touch and cmf_pos and close[j] > ema200[j]

        # ---- Strategy D: StochRSI Oversold Cross ----
        # StochK < 20 crossing above StochD + price above EMA_50
        if not np.isnan(stoch_k[j]) and not np.isnan(stoch_d[j]):
            stoch_oversold_cross = stoch_k[j] < 25 and stoch_k[j] > stoch_d[j]
            if j > 0 and not np.isnan(stoch_k[j-1]) and not np.isnan(stoch_d[j-1]):
                was_below = stoch_k[j-1] <= stoch_d[j-1]
                stoch_oversold_cross = stoch_oversold_cross and was_below
        else:
            stoch_oversold_cross = False
        sig['D'] = stoch_oversold_cross and close[j] > ema50[j]

        # ---- Strategy E: Multi-Confirm (3 of 5) ----
        conditions = [
            close[j] > ema50[j],                         # Above EMA50
            rsi[j] < 50 and rsi[j] > 30,                 # RSI in buy zone
            macd[j] > macd_sig[j],                        # MACD bullish
            cmf[j] > 0 if not np.isnan(cmf[j]) else False,  # Money flowing in
            stoch_k[j] < 40 if not np.isnan(stoch_k[j]) else False,  # Not overbought
        ]
        sig['E'] = sum(conditions) >= 3 and close[j] > ema200[j]

        # ---- Strategy F: Aggressive Pullback (looser) ----
        # Price above EMA_50 + RSI dip below 50 (no EMA alignment needed)
        sig['F'] = close[j] > ema50[j] and rsi[j] < 50 and close[j] > ema200[j]

        # ---- Strategy G: Volume Breakout ----
        # Price above EMA_50 + volume spike + MACD positive
        vol_spike = vol[j] > 1.5 * vol_sma[j] if not np.isnan(vol_sma[j]) and vol_sma[j] > 0 else False
        sig['G'] = vol_spike and close[j] > ema50[j] and macd[j] > macd_sig[j]

        # ---- Strategy H: Trend + ADX (strong trend only) ----
        strong_trend = adx[j] > 25 if not np.isnan(adx[j]) else False
        sig['H'] = strong_trend and close[j] > ema50[j] and rsi[j] < 55 and close[j] > ema200[j]

        signals[pd.Timestamp(ts_arr[j])] = sig

    return signals


def build_events(df_5m, signals_15m):
    """Map 15m signals to 5m execution candles."""
    events = []
    ts_arr = df_5m['timestamp'].values
    c_arr = df_5m['close'].values.astype(float)
    h_arr = df_5m['high'].values.astype(float)
    l_arr = df_5m['low'].values.astype(float)

    for i in range(50, len(df_5m)):
        ts = pd.Timestamp(ts_arr[i])
        t_15m = ts.floor('15min')
        t_completed = t_15m - pd.Timedelta(minutes=15)

        # Check if this is the first 5m candle of a new 15m period
        sig = None
        if ts == t_15m:
            sig = signals_15m.get(t_completed)

        events.append({
            'ts': ts,
            'close': float(c_arr[i]),
            'high': float(h_arr[i]),
            'low': float(l_arr[i]),
            'signal': sig,
        })

    return events


def backtest(events, strategy, sl_mult, tp_mult, be_mult, tr_mult, cooldown_sec=900):
    """
    Fast backtest for a given strategy label and risk params.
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
    alloc = 0.90
    peak_balance = 1000.0
    max_dd = 0.0

    wins = 0
    losses = 0
    total_gain = 0.0
    total_loss = 0.0

    for e in events:
        ts = e['ts']
        close = e['close']
        high = e['high']
        low = e['low']

        if position > 0:
            if high > highest:
                highest = high

            # Breakeven activation
            if not be_active and be_mult < 900:
                atr_entry = (entry_price - sl_price) / sl_mult if sl_mult > 0 else 0
                if atr_entry > 0 and high >= entry_price + be_mult * atr_entry:
                    be_active = True
                    sl_price = entry_price * 1.001  # Slightly above entry

            # Trailing stop
            if be_active and tr_mult < 900:
                atr_entry = (entry_price - sl_price) / sl_mult if sl_mult > 0 and not be_active else (highest - entry_price) / be_mult if be_mult > 0 else 0
                # Use a simpler trailing: highest - tr_mult * initial_atr
                pass

            # Simple trailing (always active): trail from highest
            if be_active and tr_mult < 900:
                # Approximate ATR from entry context
                initial_atr = (entry_price - (sl_price if not be_active else entry_price * 0.999)) / sl_mult if sl_mult > 0 else close * 0.01
                trail = highest - tr_mult * initial_atr
                if trail > sl_price:
                    sl_price = trail

            # SL hit
            if low <= sl_price:
                exit_price = sl_price
                gross = position * exit_price
                fee = gross * FEE_RATE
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
                if balance > peak_balance:
                    peak_balance = balance
                dd = (peak_balance - balance) / peak_balance
                if dd > max_dd:
                    max_dd = dd
                continue

            # TP hit
            if high >= tp_price:
                exit_price = tp_price
                gross = position * exit_price
                fee = gross * FEE_RATE
                net = gross - fee
                balance += net
                pnl = net - invested
                wins += 1
                total_gain += pnl
                position = 0.0
                if balance > peak_balance:
                    peak_balance = balance
                continue

        else:
            # Check for entry
            sig = e['signal']
            if sig is not None and sig.get(strategy, False):
                # Cooldown check
                if last_sl_ts is not None:
                    elapsed = (ts - last_sl_ts).total_seconds()
                    if elapsed < cooldown_sec:
                        continue

                atr = sig['atr']
                if atr <= 0:
                    continue

                entry_price = close
                highest = close
                be_active = False
                invested = balance * alloc
                buy_fee = invested * FEE_RATE
                position = (invested - buy_fee) / entry_price
                balance -= invested
                sl_price = entry_price - atr * sl_mult
                tp_price = entry_price + atr * tp_mult

    # Close remaining position
    if position > 0 and events:
        last_close = events[-1]['close']
        gross = position * last_close
        fee = gross * FEE_RATE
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
        'max_dd': max_dd * 100,
        'wins': wins,
        'losses': losses,
    }


def split_events(events, n=4):
    size = len(events) // n
    windows = []
    for w in range(n):
        s = w * size
        e = (w + 1) * size if w < n - 1 else len(events)
        if e - s > 100:
            windows.append(events[s:e])
    return windows


def main():
    print("=" * 80, flush=True)
    print("🔬 BTC/USDT V2 MULTI-STRATEGY OPTIMIZER — Spot Long-Only", flush=True)
    print("   Testing 8 different signal strategies × risk parameters", flush=True)
    print("=" * 80, flush=True)

    print(f"\n📡 Connecting to Binance...", flush=True)
    exchange = create_exchange()
    print(f"✅ Connected.\n", flush=True)

    print(f"📥 Fetching ~60 days of 5m data ({LIMIT_5M} candles)...", flush=True)
    df_5m_raw = fetch_data(exchange, SYMBOL, "5m", LIMIT_5M)
    print(f"✅ Fetched {len(df_5m_raw)} candles", flush=True)

    date_start = df_5m_raw.iloc[0]['timestamp'].strftime('%Y-%m-%d')
    date_end = df_5m_raw.iloc[-1]['timestamp'].strftime('%Y-%m-%d')
    price_start = df_5m_raw.iloc[0]['close']
    price_end = df_5m_raw.iloc[-1]['close']
    buy_hold = (price_end - price_start) / price_start * 100
    print(f"📅 Period: {date_start} → {date_end}", flush=True)
    print(f"💰 BTC: ${price_start:,.0f} → ${price_end:,.0f} (Buy&Hold: {buy_hold:+.2f}%)\n", flush=True)

    # Resample to 15m and add indicators
    print(f"📊 Resampling to 15m & computing indicators...", flush=True)
    df_5m_idx = df_5m_raw.set_index('timestamp')
    df_15m = df_5m_idx.resample('15min', origin='start_day').agg({
        'open': 'first', 'high': 'max', 'low': 'min', 'close': 'last', 'volume': 'sum'
    }).dropna().reset_index()

    df_15m = add_indicators(df_15m)
    print(f"✅ {len(df_15m)} 15m candles with indicators\n", flush=True)

    # Pre-compute signals
    print(f"🧠 Phase 1: Pre-computing signals for 8 strategies...", flush=True)
    t0 = time.time()
    signals = precompute_signals_v2(df_15m)
    print(f"✅ Pre-computed signals for {len(signals)} candles in {time.time()-t0:.1f}s\n", flush=True)

    # Count signals per strategy
    strat_names = {
        'A': 'Pullback in Trend',
        'B': 'MACD Momentum',
        'C': 'BB Bounce',
        'D': 'StochRSI Oversold',
        'E': 'Multi-Confirm (3/5)',
        'F': 'Aggressive Pullback',
        'G': 'Volume Breakout',
        'H': 'Trend + ADX',
    }
    print("📊 Signal counts (raw, before cooldown/position filter):", flush=True)
    for s in strat_names:
        count = sum(1 for v in signals.values() if v.get(s, False))
        print(f"  {s}: {strat_names[s]:25s} → {count:4d} signals", flush=True)

    # Build events
    events = build_events(df_5m_raw, signals)
    windows = split_events(events, 4)
    print(f"\n📋 Split into {len(windows)} test windows:", flush=True)
    for i, w in enumerate(windows):
        ps = w[0]['close']
        pe = w[-1]['close']
        bh = (pe - ps) / ps * 100
        print(f"  W{i+1}: {w[0]['ts'].strftime('%Y-%m-%d')} → {w[-1]['ts'].strftime('%Y-%m-%d')} | "
              f"${ps:,.0f}→${pe:,.0f} ({bh:+.1f}%) | {len(w)} events", flush=True)

    # ================================================================
    # GRID SEARCH
    # ================================================================
    strategies = list(strat_names.keys())
    sl_options = [0.8, 1.0, 1.5, 2.0, 2.5, 3.0]
    tp_options = [1.5, 2.0, 3.0, 4.0, 5.0, 6.0]
    be_options = [0.8, 1.2, 2.0, 999]  # 999 = disabled
    tr_options = [0.8, 1.2, 1.5, 999]  # 999 = disabled
    cooldown_options = [900]  # 15 min

    combos = [(s, sl, tp, be, tr) for s, sl, tp, be, tr
              in product(strategies, sl_options, tp_options, be_options, tr_options)
              if tp > sl]

    total_combos = len(combos)
    print(f"\n🔄 Phase 2: Grid Search — {total_combos} combos × {len(windows)} windows", flush=True)
    print(f"   ({len(strategies)} strategies × SL/TP/BE/TR grid)\n", flush=True)

    all_results = []
    t_start = time.time()

    for idx, (strat, sl, tp, be, tr) in enumerate(combos):
        w_returns = []
        w_trades = []
        w_wrs = []
        w_pfs = []
        w_dds = []

        for w_events in windows:
            r = backtest(w_events, strat, sl, tp, be, tr)
            w_returns.append(r['return'])
            w_trades.append(r['trades'])
            w_wrs.append(r['win_rate'])
            w_pfs.append(r['profit_factor'])
            w_dds.append(r['max_dd'])

        avg_ret = np.mean(w_returns)
        total_trades = sum(w_trades)
        avg_wr = np.mean(w_wrs)
        finite_pfs = [p for p in w_pfs if p < float('inf')]
        avg_pf = np.mean(finite_pfs) if finite_pfs else 0
        profitable_w = sum(1 for r in w_returns if r > 0)
        avg_dd = np.mean(w_dds)

        # Composite score: reward consistency + return, penalize few trades
        consistency = profitable_w / len(windows)
        trade_quality = 1.0
        if total_trades < 4:
            trade_quality = 0.3
        elif total_trades > 120:
            trade_quality = 0.5

        composite = (avg_ret * (0.3 + 0.7 * consistency) + (avg_wr - 50) * 0.1) * trade_quality

        all_results.append({
            'strat': strat, 'sl': sl, 'tp': tp, 'be': be, 'tr': tr,
            'avg_return': avg_ret, 'total_trades': total_trades,
            'avg_wr': avg_wr, 'avg_pf': avg_pf,
            'profitable_windows': profitable_w,
            'window_returns': w_returns, 'composite': composite,
            'avg_dd': avg_dd,
        })

        if (idx + 1) % 1000 == 0:
            best = max((r for r in all_results if r['total_trades'] >= 4),
                       key=lambda x: x['composite'], default=None)
            elapsed = time.time() - t_start
            if best:
                print(f"  [{idx+1:5d}/{total_combos}] ({elapsed:.0f}s) "
                      f"Best: {best['strat']}({strat_names[best['strat']][:15]}) "
                      f"SL={best['sl']},TP={best['tp']} → {best['avg_return']:+.2f}% "
                      f"(W+: {best['profitable_windows']}/{len(windows)}, "
                      f"Tr: {best['total_trades']})", flush=True)

    t_grid = time.time() - t_start
    print(f"\n⏱️  Grid search completed in {t_grid:.1f}s\n", flush=True)

    # ================================================================
    # RESULTS BY STRATEGY
    # ================================================================
    valid = [r for r in all_results if r['total_trades'] >= 4]
    valid.sort(key=lambda x: x['composite'], reverse=True)

    # Best per strategy
    print(f"{'='*120}", flush=True)
    print(f"🏆 BEST PARAMETERS PER STRATEGY", flush=True)
    print(f"{'='*120}", flush=True)

    for s in strategies:
        strat_results = [r for r in valid if r['strat'] == s]
        if not strat_results:
            print(f"\n  {s}: {strat_names[s]:25s} — No valid results (too few trades)", flush=True)
            continue

        best = max(strat_results, key=lambda x: x['composite'])
        wr_str = ", ".join(f"{ret:+.1f}%" for ret in best['window_returns'])
        be_str = "OFF" if best['be'] >= 900 else f"{best['be']}"
        tr_str = "OFF" if best['tr'] >= 900 else f"{best['tr']}"

        # Full 60-day
        full = backtest(events, s, best['sl'], best['tp'], best['be'], best['tr'])
        alpha = full['return'] - buy_hold
        status = "✅" if full['return'] > 0 else "❌"
        beat = "🏆" if alpha > 0 else ""

        print(f"\n  {s}: {strat_names[s]}", flush=True)
        print(f"     SL={best['sl']}, TP={best['tp']}, BE={be_str}, TR={tr_str}", flush=True)
        print(f"     Avg Return: {best['avg_return']:+.2f}% | WR: {best['avg_wr']:.0f}% | "
              f"PF: {best['avg_pf']:.2f} | Trades: {best['total_trades']} | "
              f"W+: {best['profitable_windows']}/{len(windows)}", flush=True)
        print(f"     Per window: {wr_str}", flush=True)
        print(f"     Full 60d: {full['return']:+.2f}% {status} | "
              f"Alpha: {alpha:+.2f}% {beat} | MaxDD: {best['avg_dd']:.1f}%", flush=True)

    # ================================================================
    # OVERALL TOP 30
    # ================================================================
    print(f"\n{'='*140}", flush=True)
    print(f"🏆 OVERALL TOP 30 (sorted by composite score)", flush=True)
    print(f"{'='*140}", flush=True)
    header = f"{'#':<4} {'Strat':<3} {'Name':<22} {'SL':>4} {'TP':>4} {'BE':>4} {'TR':>4} | {'AvgRet':>8} {'WR':>6} {'PF':>6} {'W+':>3}/{len(windows)} {'Tr':>5} {'DD':>5} | Per-window returns"
    print(header, flush=True)
    print("-" * 140, flush=True)

    for rank, r in enumerate(valid[:30], 1):
        wr_str = ", ".join(f"{ret:+.1f}%" for ret in r['window_returns'])
        be_str = "OFF" if r['be'] >= 900 else f"{r['be']:>3.1f}"
        tr_str = "OFF" if r['tr'] >= 900 else f"{r['tr']:>3.1f}"
        print(f"  {rank:<3} {r['strat']:<3} {strat_names[r['strat']][:20]:<22} "
              f"{r['sl']:>4.1f} {r['tp']:>4.1f} {be_str:>4} {tr_str:>4} | "
              f"{r['avg_return']:>+7.2f}% {r['avg_wr']:>5.1f}% {r['avg_pf']:>5.2f} "
              f"{r['profitable_windows']:>2}/{len(windows)} {r['total_trades']:>4} "
              f"{r['avg_dd']:>4.1f}% | {wr_str}", flush=True)

    # ================================================================
    # FULL VALIDATION WITH OVERALL BEST
    # ================================================================
    if valid:
        best = valid[0]
        print(f"\n{'='*80}", flush=True)
        print(f"🥇 OVERALL BEST — Strategy {best['strat']}: {strat_names[best['strat']]}", flush=True)
        print(f"{'='*80}", flush=True)

        be_str = "OFF (disabled)" if best['be'] >= 900 else str(best['be'])
        tr_str = "OFF (disabled)" if best['tr'] >= 900 else str(best['tr'])
        print(f"  STOP_LOSS_ATR_MULTIPLIER    = {best['sl']}", flush=True)
        print(f"  TAKE_PROFIT_ATR_MULTIPLIER   = {best['tp']}", flush=True)
        print(f"  BREAKEVEN_ATR_TRIGGER        = {be_str}", flush=True)
        print(f"  TRAILING_STOP_ATR_MULTIPLIER = {tr_str}", flush=True)

        for i, ret in enumerate(best['window_returns']):
            status = "✅" if ret > 0 else "❌"
            print(f"  Window {i+1}: {ret:+.2f}% {status}", flush=True)

        full = backtest(events, best['strat'], best['sl'], best['tp'], best['be'], best['tr'])
        alpha = full['return'] - buy_hold

        print(f"\n  📈 FULL 60-DAY BACKTEST:", flush=True)
        print(f"  Period           : {date_start} → {date_end}", flush=True)
        print(f"  Buy & Hold       : {buy_hold:+.2f}%", flush=True)
        print(f"  Strategy Return  : {full['return']:+.2f}%", flush=True)
        print(f"  Total Trades     : {full['trades']}", flush=True)
        print(f"  Win Rate         : {full['win_rate']:.1f}%", flush=True)
        print(f"  Profit Factor    : {full['profit_factor']:.2f}", flush=True)
        print(f"  Alpha vs B&H     : {alpha:+.2f}%", flush=True)

        if full['return'] > 0:
            print(f"\n  🎯 Strategy is PROFITABLE: {full['return']:+.2f}%!", flush=True)
        if alpha > 0:
            print(f"  🏆 Strategy BEATS Buy & Hold by {alpha:.2f}pp!", flush=True)
        elif alpha > -2:
            print(f"  ⚠️  Strategy slightly trails B&H but with lower risk", flush=True)
        else:
            print(f"  ❌ Strategy underperforms B&H by {abs(alpha):.2f}pp", flush=True)

        print(f"{'='*80}", flush=True)

    # ================================================================
    # CONSISTENT STRATEGIES (profitable in all windows)
    # ================================================================
    consistent = [r for r in valid if r['profitable_windows'] == len(windows)]
    if consistent:
        consistent.sort(key=lambda x: x['avg_return'], reverse=True)
        print(f"\n{'='*80}", flush=True)
        print(f"💎 STRATEGIES PROFITABLE IN ALL {len(windows)} WINDOWS", flush=True)
        print(f"{'='*80}", flush=True)
        for rank, r in enumerate(consistent[:10], 1):
            wr_str = ", ".join(f"{ret:+.1f}%" for ret in r['window_returns'])
            be_str = "OFF" if r['be'] >= 900 else f"{r['be']}"
            tr_str = "OFF" if r['tr'] >= 900 else f"{r['tr']}"
            full = backtest(events, r['strat'], r['sl'], r['tp'], r['be'], r['tr'])
            print(f"  {rank}. {r['strat']}({strat_names[r['strat']][:18]}) "
                  f"SL={r['sl']},TP={r['tp']},BE={be_str},TR={tr_str} → "
                  f"Avg: {r['avg_return']:+.2f}%, Full 60d: {full['return']:+.2f}%, "
                  f"WR: {r['avg_wr']:.0f}%, Tr: {r['total_trades']}", flush=True)
            print(f"     Windows: {wr_str}", flush=True)
    else:
        print(f"\n💎 No strategy was profitable across ALL {len(windows)} windows.", flush=True)


if __name__ == "__main__":
    main()
