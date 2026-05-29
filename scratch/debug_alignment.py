import pandas as pd

df_5m = pd.read_csv("scratch/btc_5m.csv")
df_1h = pd.read_csv("scratch/btc_1h.csv")

print(f"5m raw: len={len(df_5m)} | start={df_5m.iloc[0]['timestamp']} | end={df_5m.iloc[-1]['timestamp']}")
print(f"1h raw: len={len(df_1h)} | start={df_1h.iloc[0]['timestamp']} | end={df_1h.iloc[-1]['timestamp']}")
