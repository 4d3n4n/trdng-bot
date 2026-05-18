import ta
import pandas as pd
import numpy as np
from loguru import logger
from config import Config


def _supertrend_direction(df: pd.DataFrame, length: int = 7, multiplier: float = 3.0) -> pd.Series:
    atr = ta.volatility.AverageTrueRange(df['high'], df['low'], df['close'], window=length).average_true_range()
    hl2 = (df['high'] + df['low']) / 2.0

    basic_upper = hl2 + multiplier * atr
    basic_lower = hl2 - multiplier * atr

    final_upper = basic_upper.copy()
    final_lower = basic_lower.copy()
    direction = pd.Series(np.nan, index=df.index)

    close = df['close'].values
    fu = final_upper.values
    fl = final_lower.values
    bu = basic_upper.values
    bl = basic_lower.values

    for i in range(1, len(df)):
        fu[i] = bu[i] if bu[i] < fu[i - 1] or close[i - 1] > fu[i - 1] else fu[i - 1]
        fl[i] = bl[i] if bl[i] > fl[i - 1] or close[i - 1] < fl[i - 1] else fl[i - 1]

    direction_vals = direction.values
    for i in range(1, len(df)):
        if np.isnan(atr.values[i]):
            continue
        prev_dir = direction_vals[i - 1]
        if np.isnan(prev_dir):
            direction_vals[i] = 1.0 if close[i] > fu[i] else -1.0
        elif prev_dir == -1.0:
            direction_vals[i] = 1.0 if close[i] > fu[i] else -1.0
        else:
            direction_vals[i] = -1.0 if close[i] < fl[i] else 1.0

    return pd.Series(direction_vals, index=df.index)


class QuantitativeStrategy:
    @staticmethod
    def add_indicators(df: pd.DataFrame) -> pd.DataFrame:
        try:
            macd = ta.trend.MACD(df['close'], window_fast=12, window_slow=26, window_sign=9)
            df['MACD_12_26_9'] = macd.macd()
            df['MACDs_12_26_9'] = macd.macd_signal()

            df['RSI_14'] = ta.momentum.RSIIndicator(df['close'], window=14).rsi()

            bb = ta.volatility.BollingerBands(df['close'], window=20, window_dev=2)
            df['BBL_20_2.0'] = bb.bollinger_lband()
            df['BBU_20_2.0'] = bb.bollinger_hband()

            df['EMA_50'] = ta.trend.EMAIndicator(df['close'], window=50).ema_indicator()
            df['EMA_200'] = ta.trend.EMAIndicator(df['close'], window=200).ema_indicator()

            df['ADX_14'] = ta.trend.ADXIndicator(df['high'], df['low'], df['close'], window=14).adx()

            df['SUPERTd_7_3.0'] = _supertrend_direction(df, length=7, multiplier=3.0)

            stochrsi = ta.momentum.StochRSIIndicator(df['close'], window=14, smooth1=3, smooth2=3)
            df['STOCHRSIk_14_14_3_3'] = stochrsi.stochrsi_k()
            df['STOCHRSId_14_14_3_3'] = stochrsi.stochrsi_d()

            df[f'ATRr_{Config.ATR_PERIOD}'] = ta.volatility.AverageTrueRange(
                df['high'], df['low'], df['close'], window=Config.ATR_PERIOD
            ).average_true_range()

            df.dropna(inplace=True)
            return df
        except Exception as e:
            logger.error(f"Error adding technical indicators: {e}")
            return df

    @staticmethod
    def generate_signals(df: pd.DataFrame):
        if df is None or df.empty:
            return 'HOLD'
        if len(df) < 2:
            return 'HOLD'

        latest = df.iloc[-2]

        close_price = latest['close']
        rsi = latest['RSI_14']
        macd = latest['MACD_12_26_9']
        macd_signal = latest['MACDs_12_26_9']
        bb_lower = latest['BBL_20_2.0']
        bb_upper = latest['BBU_20_2.0']

        ema_50 = latest.get('EMA_50')
        ema_200 = latest.get('EMA_200')
        adx = latest.get('ADX_14')
        stochrsi_k = latest.get('STOCHRSIk_14_14_3_3')
        stochrsi_d = latest.get('STOCHRSId_14_14_3_3')
        supertrend_dir = latest.get('SUPERTd_7_3.0')

        signal = 'HOLD'

        if ema_200 is None or supertrend_dir is None:
            if rsi < 35 and close_price <= bb_lower and macd > macd_signal:
                signal = 'BUY'
            elif rsi > 65 and close_price >= bb_upper and macd < macd_signal:
                signal = 'SELL'
            return signal

        buy_trend_ok = close_price > ema_200 and supertrend_dir == 1 and adx > 20
        buy_momentum_ok = (stochrsi_k < 20 and stochrsi_k > stochrsi_d) or (rsi < 40 and macd > macd_signal)

        if buy_trend_ok and buy_momentum_ok and close_price <= bb_lower:
            signal = 'BUY'

        sell_trend_ok = close_price < ema_200 and supertrend_dir == -1 and adx > 20
        sell_momentum_ok = (stochrsi_k > 80 and stochrsi_k < stochrsi_d) or (rsi > 60 and macd < macd_signal)

        if sell_trend_ok and sell_momentum_ok and close_price >= bb_upper:
            signal = 'SELL'

        return signal

    @staticmethod
    def get_latest_atr(df: pd.DataFrame):
        if df is None or df.empty:
            return None
        latest = df.iloc[-1]
        atr_col = f"ATRr_{Config.ATR_PERIOD}"
        return latest.get(atr_col, None)
