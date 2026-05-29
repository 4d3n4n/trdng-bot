import pandas as pd
import numpy as np
from itertools import product

def load_data():
    df_scores = pd.read_csv("scratch/btc_scores_15m.csv")
    df_5m = pd.read_csv("scratch/btc_5m.csv")
    df_scores['timestamp'] = pd.to_datetime(df_scores['timestamp'])
    df_5m['timestamp'] = pd.to_datetime(df_5m['timestamp'])
    return df_scores, df_5m

def main():
    df_scores, df_5m = load_data()
    
    price_start = df_5m.iloc[0]['close']
    price_end = df_5m.iloc[-1]['close']
    buy_hold = (price_end - price_start) / price_start * 100
    print(f"💰 Buy & Hold Return: {buy_hold:+.2f}%\n")
    
    thresholds = [50, 55, 60, 65, 70, 75, 80]
    sl_mults = [1.5, 2.0, 2.5]
    tp_mults = [3.0, 4.0, 5.0, 6.0]
    entry_types = ['15m_close', '5m_open', '5m_close']
    
    # Precompute mapped timestamps as integers (nanoseconds) for fast comparison
    t_15m_starts_series = df_5m['timestamp'].dt.floor('15Min')
    t_15m_starts_int = t_15m_starts_series.astype('int64').values
    t_completed_15ms_int = (t_15m_starts_series - pd.Timedelta(minutes=15)).astype('int64').values
    
    ts_int = df_5m['timestamp'].astype('int64').values
    open_arr = df_5m['open'].values
    close_arr = df_5m['close'].values
    high_arr = df_5m['high'].values
    low_arr = df_5m['low'].values
    
    # Convert atr_dict to use integer keys
    atr_dict = dict(zip(df_scores['timestamp'].astype('int64').values, df_scores['atr']))
    
    results = []
    print("Running optimized grid search...", flush=True)
    
    for thresh in thresholds:
        # Pre-compute signals for this threshold using integer keys
        sigs_dict = {}
        for idx, row in df_scores.iterrows():
            if row['regime'] == 'UPTREND' and row['guards_passed'] == 1 and row['score'] >= thresh:
                sigs_dict[int(row['timestamp'].value)] = True
                
        for sl_mult, tp_mult, entry_type in product(sl_mults, tp_mults, entry_types):
            balance = 1000.0
            position = 0.0
            entry_price = 0.0
            sl_price = 0.0
            tp_price = 0.0
            invested = 0.0
            wins = 0
            losses = 0
            
            for i in range(50, len(df_5m)):
                t_15m_start_val = t_15m_starts_int[i]
                t_completed_15m_val = t_completed_15ms_int[i]
                
                atr = atr_dict.get(t_completed_15m_val)
                if atr is None or np.isnan(atr):
                    continue
                    
                if position > 0:
                    low_p = low_arr[i]
                    high_p = high_arr[i]
                    if low_p <= sl_price:
                        balance += position * sl_price * 0.999
                        losses += 1
                        position = 0.0
                    elif high_p >= tp_price:
                        balance += position * tp_price * 0.999
                        wins += 1
                        position = 0.0
                else:
                    ts_val = ts_int[i]
                    if ts_val == t_15m_start_val and sigs_dict.get(t_15m_start_val):
                        if entry_type == '5m_open':
                            entry_price = open_arr[i]
                        elif entry_type == '5m_close':
                            entry_price = close_arr[i]
                        elif entry_type == '15m_close':
                            entry_price = open_arr[i]
                            
                        invested = balance * 0.90
                        buy_fee = invested * 0.001
                        position = (invested - buy_fee) / entry_price
                        balance -= invested
                        sl_price = entry_price - atr * sl_mult
                        tp_price = entry_price + atr * tp_mult
                        
            if position > 0:
                balance += position * close_arr[-1] * 0.999
                
            ret = (balance - 1000.0) / 1000.0 * 100
            total_trades = wins + losses
            wr = wins / total_trades * 100 if total_trades > 0 else 0
            
            results.append({
                'thresh': thresh,
                'sl': sl_mult,
                'tp': tp_mult,
                'entry': entry_type,
                'return': ret,
                'trades': total_trades,
                'win_rate': wr
            })
            
    df_res = pd.DataFrame(results)
    df_res = df_res.sort_values(by='return', ascending=False)
    
    print("\n🏆 TOP 20 SYSTEM CONFIGURATIONS:")
    print("=" * 80)
    print(f"{'Rank':<5} | {'Thresh':<6} | {'SL':<4} | {'TP':<4} | {'Entry Type':<12} | {'Return':<10} | {'Trades':<6} | {'WR':<6}")
    print("-" * 80)
    for idx, (_, row) in enumerate(df_res.head(20).iterrows()):
        print(f"#{idx+1:<4} | {int(row['thresh']):<6} | {row['sl']:.1f}  | {row['tp']:.1f}  | {row['entry']:<12} | {row['return']:+8.2f}% | {int(row['trades']):<6} | {row['win_rate']:.1f}%")
    print("=" * 80)

if __name__ == "__main__":
    main()
