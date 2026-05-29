import pandas as pd
import numpy as np
from itertools import product

def load_data():
    df_scores = pd.read_csv("scratch/btc_scores_15m.csv")
    df_scores['timestamp'] = pd.to_datetime(df_scores['timestamp'])
    return df_scores

def main():
    df_scores = load_data()
    
    price_start = df_scores.iloc[0]['close']
    price_end = df_scores.iloc[-1]['close']
    buy_hold = (price_end - price_start) / price_start * 100
    print(f"💰 Buy & Hold Return (15m): {buy_hold:+.2f}%\n")
    
    thresholds = [50, 55, 60, 65, 70, 75, 80]
    sl_mults = [1.5, 2.0, 2.5]
    tp_mults = [3.0, 4.0, 5.0, 6.0]
    
    results = []
    
    ts_arr = df_scores['timestamp'].values
    close_arr = df_scores['close'].values
    atr_arr = df_scores['atr'].values
    regime_arr = df_scores['regime'].values
    score_arr = df_scores['score'].values
    guards_arr = df_scores['guards_passed'].values
    
    print("Running 15m grid search...", flush=True)
    
    for thresh, sl_mult, tp_mult in product(thresholds, sl_mults, tp_mults):
        balance = 1000.0
        position = 0.0
        entry_price = 0.0
        sl_price = 0.0
        tp_price = 0.0
        invested = 0.0
        wins = 0
        losses = 0
        
        for j in range(len(df_scores)):
            close = close_arr[j]
            atr = atr_arr[j]
            regime = regime_arr[j]
            score = score_arr[j]
            guards = guards_arr[j]
            
            if position > 0:
                # Approximate 15m exit:
                # If we exit, we exit on this candle's close if it crossed the target
                # Wait, in the 15m candle simulation, we monitor using close
                if close <= sl_price:
                    balance += position * sl_price * 0.999
                    losses += 1
                    position = 0.0
                elif close >= tp_price:
                    balance += position * tp_price * 0.999
                    wins += 1
                    position = 0.0
            else:
                if regime == 'UPTREND' and guards == 1 and score >= thresh:
                    entry_price = close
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
            'return': ret,
            'trades': total_trades,
            'win_rate': wr
        })
        
    df_res = pd.DataFrame(results)
    df_res = df_res.sort_values(by='return', ascending=False)
    
    print("\n🏆 TOP 20 SYSTEM CONFIGURATIONS (15m):")
    print("=" * 80)
    print(f"{'Rank':<5} | {'Thresh':<6} | {'SL':<4} | {'TP':<4} | {'Return':<10} | {'Trades':<6} | {'WR':<6}")
    print("-" * 80)
    for idx, (_, row) in enumerate(df_res.head(20).iterrows()):
        print(f"#{idx+1:<4} | {int(row['thresh']):<6} | {row['sl']:.1f}  | {row['tp']:.1f}  | {row['return']:+8.2f}% | {int(row['trades']):<6} | {row['win_rate']:.1f}%")
    print("=" * 80)

if __name__ == "__main__":
    main()
