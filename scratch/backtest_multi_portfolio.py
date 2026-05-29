"""
Backtest Multi-Crypto V3 Portfolio — Shared Capital & Dynamic Position Sizing.
Simulates a unified USDT capital pool rotating across BTC, ETH, and SOL.
Uses the production indicators and optimized V3 parameter sets.
"""
import sys, os, time
import pandas as pd
import numpy as np
import ccxt

sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

from config import Config
from strategies import QuantitativeStrategy

LIMIT_5M = 17280  # 60 days
FEE = 0.001

def create_exchange():
    ex = ccxt.binance({'enableRateLimit': True, 'options': {'defaultType': 'spot'}})
    ex.load_markets()
    return ex

def get_data(ex, symbol):
    cache_file = f"scratch/{symbol.replace('/', '_').lower()}_5m_cache.csv"
    if os.path.exists(cache_file):
        print(f"  📂 Loaded cache for {symbol}")
        df = pd.read_csv(cache_file)
        df['timestamp'] = pd.to_datetime(df['timestamp'])
        return df
    
    print(f"  📥 Fetching 60 days of 5m data for {symbol}...")
    tf_ms = 5*60*1000
    all_d = []
    since = ex.milliseconds() - (LIMIT_5M * tf_ms)
    while len(all_d) < LIMIT_5M:
        chunk = min(1000, LIMIT_5M - len(all_d))
        ohlcv = ex.fetch_ohlcv(symbol, "5m", since=since, limit=chunk)
        if not ohlcv: break
        all_d.extend(ohlcv)
        since = ohlcv[-1][0] + 1
        time.sleep(0.05)
    df = pd.DataFrame(all_d, columns=['timestamp','open','high','low','close','volume'])
    df['timestamp'] = pd.to_datetime(df['timestamp'], unit='ms')
    df = df.drop_duplicates(subset='timestamp').reset_index(drop=True)
    df.to_csv(cache_file, index=False)
    print(f"  💾 Cached data for {symbol}")
    return df

def main():
    print("=" * 95)
    print("🔬 SIMULATEUR DE PORTEFEUILLE MULTI-CRYPTOS V3 (BTC + ETH + SOL)")
    print("=" * 95)
    
    ex = create_exchange()
    symbols = Config.SYMBOLS
    
    # 1. Fetch raw 5m data for all symbols
    raw_5m = {}
    for sym in symbols:
        raw_5m[sym] = get_data(ex, sym)
        
    # 2. Add indicators on 15m/5m and precompute signals
    print("\n🧠 Computing indicators and precomputing signals...")
    signals = {sym: {} for sym in symbols}
    df_5m_processed = {}
    
    for sym in symbols:
        df_5m_raw = raw_5m[sym].copy()
        
        # Resample to 15m (on raw data)
        df_5m_indexed = df_5m_raw.set_index('timestamp')
        df_15m_raw = df_5m_indexed.resample('15Min', origin='start_day').agg({
            'open': 'first', 'high': 'max', 'low': 'min', 'close': 'last', 'volume': 'sum'
        }).dropna().reset_index()
        
        # Compute Indicators
        df_5m = QuantitativeStrategy.add_indicators(df_5m_raw, timeframe="5m")
        df_15m = QuantitativeStrategy.add_indicators(df_15m_raw, timeframe="15m")
        
        df_5m_processed[sym] = df_5m
        
        # Precompute signal MACD_RSI + ADX for dynamic sizing
        # MACD_RSI: MACD standard cross + close > EMA 50 + RSI < 55
        c_15m = df_15m['close'].values
        ema50_15m = df_15m['EMA_50'].values
        rsi_15m = df_15m['RSI_14'].values
        atr_15m = df_15m['ATRr_14'].values
        macd_15m = df_15m['MACD_12_26_9'].values
        macd_sig_15m = df_15m['MACDs_12_26_9'].values
        adx_15m = df_15m['ADX_14'].values
        ts_15m = df_15m['timestamp'].values
        
        for j in range(20, len(df_15m)):
            macd_cross = macd_15m[j] > macd_sig_15m[j] and macd_15m[j-1] <= macd_sig_15m[j-1]
            above_50 = c_15m[j] > ema50_15m[j]
            rsi_ok = rsi_15m[j] < 55
            
            signals[sym][pd.Timestamp(ts_15m[j])] = {
                'trigger': macd_cross and above_50 and rsi_ok,
                'atr': float(atr_15m[j]),
                'adx': float(adx_15m[j]) if not np.isnan(adx_15m[j]) else 20.0
            }
            
    # Align processed 5m timestamps across all symbols (since dropna removed different rows)
    common_ts = sorted(list(set.intersection(*[set(df_5m_processed[sym]['timestamp']) for sym in symbols])))
    print(f"\n✅ Aligned {len(common_ts)} processed 5m timestamps across all symbols.")
    
    # Filter each df_5m_processed to keep only aligned timestamps
    for sym in symbols:
        df_5m_processed[sym] = df_5m_processed[sym][df_5m_processed[sym]['timestamp'].isin(common_ts)].reset_index(drop=True)
            
    # 3. Simulation Loop
    print("\n📈 Simulating Unified Multi-Crypto Execution...")
    balance_usdt = 1000.0
    initial_balance = 1000.0
    
    # Position tracking by symbol
    active_positions = {sym: None for sym in symbols}
    last_exit_ts = {sym: None for sym in symbols}
    
    trades = []
    
    # Align data into chronological 5m ticks
    ticks = []
    prices_extracted = {sym: {
        'open': df_5m_processed[sym]['open'].values,
        'close': df_5m_processed[sym]['close'].values,
        'high': df_5m_processed[sym]['high'].values,
        'low': df_5m_processed[sym]['low'].values,
    } for sym in symbols}
    
    for i, ts in enumerate(common_ts):
        tick_data = {'ts': ts, 'prices': {}}
        for sym in symbols:
            tick_data['prices'][sym] = {
                'open': float(prices_extracted[sym]['open'][i]),
                'close': float(prices_extracted[sym]['close'][i]),
                'high': float(prices_extracted[sym]['high'][i]),
                'low': float(prices_extracted[sym]['low'][i]),
            }
        ticks.append(tick_data)
        
    for tick in ticks:
        ts = tick['ts']
        t_15m_start = ts.floor('15Min')
        t_completed_15m = t_15m_start - pd.Timedelta(minutes=15)
        
        # 1. Update and monitor active positions
        for sym in symbols:
            pos = active_positions[sym]
            if pos is not None:
                prices = tick['prices'][sym]
                hi, lo = prices['high'], prices['low']
                
                hit_sl = lo <= pos['sl']
                hit_tp = hi >= pos['tp']
                
                exit_price = None
                exit_type = None
                if hit_sl:
                    exit_price = pos['sl']
                    exit_type = "SL"
                elif hit_tp:
                    exit_price = pos['tp']
                    exit_type = "TP"
                    
                if exit_price is not None:
                    gross = pos['size'] * exit_price
                    net = gross * (1 - FEE)
                    balance_usdt += net
                    pnl = net - pos['invested']
                    pnl_pct = pnl / pos['invested'] * 100
                    
                    trades.append({
                        'symbol': sym,
                        'entry_time': pos['entry_time'],
                        'exit_time': ts,
                        'entry_price': pos['entry_price'],
                        'exit_price': exit_price,
                        'pnl': pnl,
                        'pnl_pct': pnl_pct,
                        'type': exit_type
                    })
                    
                    last_exit_ts[sym] = ts
                    active_positions[sym] = None
                    
        # 2. Check for new entries at the 15-minute mark
        if ts == t_15m_start:
            for sym in symbols:
                if active_positions[sym] is not None:
                    continue
                
                # Check cooldown
                cooldown_sec = Config.SYMBOL_PARAMS[sym]['COOLDOWN_SEC']
                if last_exit_ts[sym] is not None:
                    if (ts - last_exit_ts[sym]).total_seconds() < cooldown_sec:
                        continue
                        
                sig = signals[sym].get(t_completed_15m)
                if sig is not None and sig['trigger']:
                    # Double check if we have USDT
                    if balance_usdt < 10.0:
                        continue
                        
                    prices = tick['prices'][sym]
                    entry_px = prices['open'] # Enter at 5m open (exact)
                    
                    # --- DYNAMIC POSITION SIZING (ADX & Volatility) ---
                    adx = sig['adx']
                    if adx > 25:
                        allocation_pct = 0.90
                    elif adx < 20:
                        allocation_pct = 0.45
                    else:
                        # Linear scale between 0.45 and 0.90
                        allocation_pct = 0.45 + (adx - 20) * (0.90 - 0.45) / 5.0
                        
                    # Calculate USDT to invest (using current free balance)
                    invested = balance_usdt * allocation_pct
                    buy_fee = invested * FEE
                    size = (invested - buy_fee) / entry_px
                    
                    balance_usdt -= invested
                    
                    # Set custom SL/TP multipliers
                    sl_mult = Config.SYMBOL_PARAMS[sym]['SL_ATR']
                    tp_mult = Config.SYMBOL_PARAMS[sym]['TP_ATR']
                    
                    sl = entry_px - sig['atr'] * sl_mult
                    tp = entry_px + sig['atr'] * tp_mult
                    
                    active_positions[sym] = {
                        'entry_time': ts,
                        'entry_price': entry_px,
                        'size': size,
                        'invested': invested,
                        'sl': sl,
                        'tp': tp
                    }
                    
    # Force close any open positions at the end
    for sym in symbols:
        pos = active_positions[sym]
        if pos is not None:
            last_close = ticks[-1]['prices'][sym]['close']
            gross = pos['size'] * last_close
            net = gross * (1 - FEE)
            balance_usdt += net
            trades.append({
                'symbol': sym,
                'entry_time': pos['entry_time'],
                'exit_time': ticks[-1]['ts'],
                'entry_price': pos['entry_price'],
                'exit_price': last_close,
                'pnl': net - pos['invested'],
                'pnl_pct': (net - pos['invested']) / pos['invested'] * 100,
                'type': 'FORCE_CLOSE'
            })
            
    # Calculate statistics
    total_return = (balance_usdt - initial_balance) / initial_balance * 100
    wins = [t for t in trades if t['pnl'] > 0]
    losses = [t for t in trades if t['pnl'] <= 0]
    win_rate = len(wins) / len(trades) * 100 if trades else 0.0
    
    total_gains = sum(t['pnl'] for t in wins)
    total_losses = abs(sum(t['pnl'] for t in losses))
    profit_factor = total_gains / total_losses if total_losses > 0 else (float('inf') if total_gains > 0 else 0)
    
    print("\n" + "=" * 80)
    print("📈 RAPPORT DE PERFORMANCE FINALE : PORTEFEUILLE MULTI-CRYPTOS V3")
    print("=" * 80)
    print(f"  Capital Initial     : $1,000.00")
    print(f"  Capital Final       : ${balance_usdt:,.2f}")
    print(f"  Rendement Total     : {total_return:+.2f}%")
    print(f"  Nombre de Trades    : {len(trades)}")
    print(f"  Win Rate            : {win_rate:.1f}% ({len(wins)} W / {len(losses)} L)")
    print(f"  Profit Factor       : {profit_factor:.2f}")
    
    print("\n📊 Détail par Actif :")
    for sym in symbols:
        sym_trades = [t for t in trades if t['symbol'] == sym]
        sym_wins = [t for t in sym_trades if t['pnl'] > 0]
        sym_losses = [t for t in sym_trades if t['pnl'] <= 0]
        sym_wr = len(sym_wins) / len(sym_trades) * 100 if sym_trades else 0
        sym_pnl = sum(t['pnl'] for t in sym_trades)
        print(f"  {sym:<12} -> {len(sym_trades):3d} trades | Win Rate: {sym_wr:5.1f}% | Rendement cumulé: {sym_pnl:+.2f} USDT")
        
    print("\n📝 Historique des Trades du Portefeuille :")
    for idx, t in enumerate(trades, 1):
        status = "✅ WIN" if t['pnl'] > 0 else "❌ LOSS"
        print(f"  #{idx:<2d} | {t['symbol']:<9} | {t['type']:4s} | Entry: {t['entry_price']:.2f} -> Exit: {t['exit_price']:.2f} | PnL: {t['pnl_pct']:+.2f}% | {status}")
    print("=" * 80)

if __name__ == "__main__":
    main()
