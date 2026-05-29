import pandas_ta_classic as ta
import pandas as pd
from loguru import logger
from config import Config
from microstructure import MicrostructureAnalyzer

class QuantitativeStrategy:
    @staticmethod
    def add_indicators(df: pd.DataFrame, timeframe: str = "5m") -> pd.DataFrame:
        """Add technical indicators to the dataframe using pandas-ta."""
        try:
            if df is None or df.empty:
                return df
                
            # Ensure timestamp is the index for time-based indicators like VWAP
            if 'timestamp' in df.columns and df.index.name != 'timestamp':
                df.set_index('timestamp', inplace=True)

            # Common indicators
            df.ta.ema(length=50, append=True)
            df.ta.ema(length=200, append=True)
            df.ta.atr(length=Config.ATR_PERIOD, append=True)

            if timeframe in ["5m", "15m"]:
                # Momentum & Mean Reversion for Execution timeframe
                df.ta.macd(fast=12, slow=26, signal=9, append=True)
                df.ta.rsi(length=14, append=True)
                df.ta.bbands(length=20, std=2, append=True)
                df.ta.stochrsi(length=14, append=True)
                df.ta.cmf(length=20, append=True)
                df.ta.adx(length=14, append=True)
                df.ta.vwap(append=True)
            else:
                # Higher Timeframe Trend indicators
                df.ta.supertrend(length=7, multiplier=3, append=True)
                df.ta.adx(length=14, append=True)

            # Clean up NaNs in critical columns to avoid errors
            critical_cols = ['EMA_200', 'EMA_50']
            if timeframe in ["5m", "15m"]:
                critical_cols.extend(['RSI_14', 'MACD_12_26_9'])
            else:
                critical_cols.append('SUPERTd_7_3.0')
                
            actual_cols = [c for c in critical_cols if c in df.columns]
            if actual_cols:
                df.dropna(subset=actual_cols, inplace=True)
            
            # Reset index back to integer and keep timestamp as a column
            df.reset_index(inplace=True)
            return df
        except Exception as e:
            logger.error(f"Error adding technical indicators for {timeframe}: {e}")
            if df.index.name == 'timestamp':
                df.reset_index(inplace=True)
            return df

    # ================================================================
    # MARKET REGIME DETECTION
    # ================================================================
    @staticmethod
    def detect_market_regime(df_1h: pd.DataFrame) -> str:
        """
        Classify the current market into one of 3 regimes based on 1H data:
        - 'UPTREND':   ADX > 20 AND price above EMA_200 AND Supertrend bullish
        - 'DOWNTREND': ADX > 20 AND price below EMA_200 AND Supertrend bearish
        - 'RANGE':     Otherwise (ADX < 20, or conflicting signals)
        """
        if df_1h is None or len(df_1h) < 2:
            return 'RANGE'

        latest = df_1h.iloc[-2]  # Last closed candle
        close = latest['close']
        ema_200 = latest.get('EMA_200')
        ema_50 = latest.get('EMA_50')
        adx = latest.get('ADX_14')
        supertrend_dir = latest.get('SUPERTd_7_3.0')

        if not ema_200 or not adx:
            return 'RANGE'

        is_trending = adx > 20

        if is_trending:
            # Count bullish vs bearish signals
            bullish_signals = 0
            bearish_signals = 0

            if close > ema_200:
                bullish_signals += 1
            else:
                bearish_signals += 1

            if supertrend_dir == 1:
                bullish_signals += 1
            elif supertrend_dir == -1:
                bearish_signals += 1

            if ema_50 and ema_50 > ema_200:
                bullish_signals += 1
            elif ema_50 and ema_50 < ema_200:
                bearish_signals += 1

            if bullish_signals >= 2:
                return 'UPTREND'
            elif bearish_signals >= 2:
                return 'DOWNTREND'

        return 'RANGE'

    # ================================================================
    # BULLISH QUANTITATIVE SCORE (for LONG entries)
    # ================================================================
    @staticmethod
    def calculate_quantitative_score(df_exec: pd.DataFrame, df_1h: pd.DataFrame) -> tuple:
        """
        Calculate a composite score (0-100) reflecting institutional alignment and momentum.
        Uses granular, multi-tier scoring for each component to avoid binary all-or-nothing signals.
        Returns:
            score (int): Composite score.
            details (dict): Underlying details for the AI Swarm.
        """
        try:
            if len(df_exec) < 2 or len(df_1h) < 2:
                return 0, {}

            latest_exec = df_exec.iloc[-2]  # Avoid repainting
            latest_1h = df_1h.iloc[-2]

            close_exec = latest_exec['close']
            close_1h = latest_1h['close']

            # ================================================================
            # 1. Trend Filter on 1h (Max 30 pts) — GRANULAR
            # ================================================================
            trend_score = 0
            ema_200_1h = latest_1h.get('EMA_200')
            ema_50_1h = latest_1h.get('EMA_50')
            supertrend_dir_1h = latest_1h.get('SUPERTd_7_3.0')
            adx_1h = latest_1h.get('ADX_14')

            # a) Price above EMA_200 (major trend) — 10 pts
            if ema_200_1h and close_1h > ema_200_1h:
                trend_score += 10

            # b) Supertrend bullish — 8 pts
            if supertrend_dir_1h == 1:
                trend_score += 8

            # c) Price above EMA_50 (intermediate trend) — 5 pts
            if ema_50_1h and close_1h > ema_50_1h:
                trend_score += 5

            # d) EMA_50 above EMA_200 (golden cross structure) — 4 pts
            if ema_50_1h and ema_200_1h and ema_50_1h > ema_200_1h:
                trend_score += 4

            # e) ADX showing trending market (>20) — 3 pts
            if adx_1h and adx_1h > 20:
                trend_score += 3

            trend_score = min(trend_score, 30)

            # ================================================================
            # 2. Institutional Support on 1h (Max 30 pts) — WIDER PROXIMITY
            # ================================================================
            support_score = 0
            poc, val, vah = MicrostructureAnalyzer.calculate_volume_profile(df_1h)
            active_obs = MicrostructureAnalyzer.detect_order_blocks(df_1h)

            # a) POC proximity — tiered scoring
            dist_to_poc = abs(close_exec - poc) / poc if poc else 999
            if dist_to_poc <= 0.006:       # Within 0.6%
                support_score += 12
            elif dist_to_poc <= 0.015:     # Within 1.5%
                support_score += 7
            elif dist_to_poc <= 0.025:     # Within 2.5%
                support_score += 3

            # b) Price within Value Area (between VAL and VAH) — 3 pts
            if val and vah and val <= close_exec <= vah:
                support_score += 3

            # c) Bullish Order Block proximity — tiered scoring
            in_bullish_ob = False
            nearest_ob_dist = 999
            for ob in active_obs:
                if ob["type"] == "BULLISH":
                    if ob["bottom"] * 0.997 <= close_exec <= ob["top"] * 1.005:
                        in_bullish_ob = True
                    dist = abs(close_exec - ob["top"]) / ob["top"]
                    if dist < nearest_ob_dist:
                        nearest_ob_dist = dist

            if in_bullish_ob:
                support_score += 12
            elif nearest_ob_dist <= 0.015:   # Within 1.5%
                support_score += 7
            elif nearest_ob_dist <= 0.03:    # Within 3%
                support_score += 3

            support_score = min(support_score, 30)

            # ================================================================
            # 3. VSA & Liquidity Sweeps (Max 20 pts) — Keep as-is
            # ================================================================
            vsa_sweep_score = 0

            is_liquidity_swept = MicrostructureAnalyzer.detect_liquidity_sweeps(df_exec, df_1h)
            if is_liquidity_swept:
                vsa_sweep_score += 10

            vsa_features = MicrostructureAnalyzer.calculate_vsa_features(df_exec)
            if vsa_features["absorption"]:
                vsa_sweep_score += 10
            elif vsa_features["no_supply"]:
                vsa_sweep_score += 7

            # ================================================================
            # 4. Momentum & Flows on execution timeframe (Max 20 pts) — GRANULAR
            # ================================================================
            momentum_score = 0
            stochrsi_k = latest_exec.get('STOCHRSIk_14_14_3_3')
            stochrsi_d = latest_exec.get('STOCHRSId_14_14_3_3')
            rsi = latest_exec.get('RSI_14', 50)
            macd = latest_exec.get('MACD_12_26_9', 0)
            macd_signal = latest_exec.get('MACDs_12_26_9', 0)
            cmf = latest_exec.get('CMF_20', 0)

            # a) Stoch RSI signals
            if stochrsi_k is not None and stochrsi_d is not None:
                if stochrsi_k < 25 and stochrsi_k > stochrsi_d:
                    momentum_score += 8        # Strong oversold cross-up
                elif stochrsi_k < 35:
                    momentum_score += 3        # In oversold zone (NEW)
                elif stochrsi_k > 75 and stochrsi_k < stochrsi_d:
                    momentum_score -= 8        # Overbought cross-down penalty

            # b) RSI sweet spot (35-50 = dip-buy zone)
            if 30 <= rsi <= 45:
                momentum_score += 3            # RSI in accumulation zone (NEW)
            elif rsi > 70:
                momentum_score -= 3            # Overbought penalty

            # c) MACD Bullish
            if macd > macd_signal:
                momentum_score += 4

            # d) CMF showing accumulation
            if cmf > 0.05:
                momentum_score += 5            # Strong accumulation
            elif cmf > 0.01:
                momentum_score += 3            # Mild accumulation (NEW)
            elif cmf < -0.05:
                momentum_score -= 5

            momentum_score = max(0, min(momentum_score, 20))

            # ================================================================
            # TOTAL SCORE
            # ================================================================
            total_score = trend_score + support_score + vsa_sweep_score + momentum_score

            details = {
                "close_price": float(close_exec),
                "trend_score": trend_score,
                "support_score": support_score,
                "vsa_sweep_score": vsa_sweep_score,
                "momentum_score": momentum_score,
                "total_score": total_score,
                "poc_price": float(poc) if poc else None,
                "distance_to_poc_pct": float(dist_to_poc * 100) if poc else None,
                "in_bullish_ob": in_bullish_ob,
                "nearest_ob_distance_pct": float(nearest_ob_dist * 100),
                "is_liquidity_swept": is_liquidity_swept,
                "vsa_no_supply": vsa_features["no_supply"],
                "vsa_absorption": vsa_features["absorption"],
                "stoch_rsi_k": float(stochrsi_k) if stochrsi_k is not None else None,
                "stoch_rsi_d": float(stochrsi_d) if stochrsi_d is not None else None,
                "rsi": float(rsi),
                "cmf": float(cmf),
                "adx_1h": float(adx_1h) if adx_1h else None,
                "active_obs_count": len(active_obs)
            }

            return total_score, details

        except Exception as e:
            logger.error(f"Error calculating quantitative score: {e}")
            return 0, {}

    # ================================================================
    # BEARISH QUANTITATIVE SCORE (for SHORT entries)
    # ================================================================
    @staticmethod
    def calculate_bearish_score(df_exec: pd.DataFrame, df_1h: pd.DataFrame) -> tuple:
        """
        Calculate a composite bearish score (0-100) for SHORT entry signals.
        Mirror of the bullish score with inverted conditions.
        Returns:
            score (int): Composite bearish score.
            details (dict): Underlying component details.
        """
        try:
            if len(df_exec) < 2 or len(df_1h) < 2:
                return 0, {}

            latest_exec = df_exec.iloc[-2]
            latest_1h = df_1h.iloc[-2]

            close_exec = latest_exec['close']
            close_1h = latest_1h['close']

            # ================================================================
            # 1. Bearish Trend Filter on 1h (Max 30 pts)
            # ================================================================
            trend_score = 0
            ema_200_1h = latest_1h.get('EMA_200')
            ema_50_1h = latest_1h.get('EMA_50')
            supertrend_dir_1h = latest_1h.get('SUPERTd_7_3.0')
            adx_1h = latest_1h.get('ADX_14')

            # a) Price BELOW EMA_200 (bearish major trend) — 10 pts
            if ema_200_1h and close_1h < ema_200_1h:
                trend_score += 10

            # b) Supertrend bearish — 8 pts
            if supertrend_dir_1h == -1:
                trend_score += 8

            # c) Price BELOW EMA_50 — 5 pts
            if ema_50_1h and close_1h < ema_50_1h:
                trend_score += 5

            # d) Death Cross: EMA_50 below EMA_200 — 4 pts
            if ema_50_1h and ema_200_1h and ema_50_1h < ema_200_1h:
                trend_score += 4

            # e) ADX trending (>20) — 3 pts
            if adx_1h and adx_1h > 20:
                trend_score += 3

            trend_score = min(trend_score, 30)

            # ================================================================
            # 2. Institutional Resistance on 1h (Max 30 pts)
            # ================================================================
            resistance_score = 0
            poc, val, vah = MicrostructureAnalyzer.calculate_volume_profile(df_1h)
            active_obs = MicrostructureAnalyzer.detect_order_blocks(df_1h)

            # a) POC proximity (resistance at fair value) — tiered scoring
            dist_to_poc = abs(close_exec - poc) / poc if poc else 999
            if dist_to_poc <= 0.006:
                resistance_score += 12
            elif dist_to_poc <= 0.015:
                resistance_score += 7
            elif dist_to_poc <= 0.025:
                resistance_score += 3

            # b) Price near or above VAH (overextended above value area) — 5 pts
            if val and vah:
                if close_exec >= vah:
                    resistance_score += 5
                elif val <= close_exec <= vah:
                    resistance_score += 3

            # c) Bearish Order Block proximity — tiered scoring
            in_bearish_ob = False
            nearest_bear_ob_dist = 999
            for ob in active_obs:
                if ob["type"] == "BEARISH":
                    if ob["bottom"] * 0.995 <= close_exec <= ob["top"] * 1.003:
                        in_bearish_ob = True
                    dist = abs(close_exec - ob["bottom"]) / ob["bottom"]
                    if dist < nearest_bear_ob_dist:
                        nearest_bear_ob_dist = dist

            if in_bearish_ob:
                resistance_score += 12
            elif nearest_bear_ob_dist <= 0.015:
                resistance_score += 7
            elif nearest_bear_ob_dist <= 0.03:
                resistance_score += 3

            resistance_score = min(resistance_score, 30)

            # ================================================================
            # 3. VSA Bearish (Max 20 pts)
            # ================================================================
            vsa_score = 0
            vsa_features = MicrostructureAnalyzer.calculate_vsa_features(df_exec)

            # "No Demand" — up bar with shrinking volume (buyers exhausted)
            if len(df_exec) >= 21:
                latest = df_exec.iloc[-2]
                volume_ma = df_exec['volume'].tail(21).iloc[:-1].mean()
                vol = latest['volume']
                close_v = latest['close']
                open_v = latest['open']
                # No Demand: bullish candle with weak volume
                if close_v > open_v and vol < volume_ma:
                    vsa_score += 7
                # Distribution: heavy volume with close in lower third (selling pressure)
                spread = latest['high'] - latest['low']
                if spread > 0:
                    close_position = (close_v - latest['low']) / spread
                    if vol > 1.5 * volume_ma and close_position <= 0.33:
                        vsa_score += 10

            vsa_score = min(vsa_score, 20)

            # ================================================================
            # 4. Bearish Momentum (Max 20 pts)
            # ================================================================
            momentum_score = 0
            stochrsi_k = latest_exec.get('STOCHRSIk_14_14_3_3')
            stochrsi_d = latest_exec.get('STOCHRSId_14_14_3_3')
            rsi = latest_exec.get('RSI_14', 50)
            macd = latest_exec.get('MACD_12_26_9', 0)
            macd_signal = latest_exec.get('MACDs_12_26_9', 0)
            cmf = latest_exec.get('CMF_20', 0)

            # a) StochRSI overbought cross-down
            if stochrsi_k is not None and stochrsi_d is not None:
                if stochrsi_k > 75 and stochrsi_k < stochrsi_d:
                    momentum_score += 8
                elif stochrsi_k > 65:
                    momentum_score += 3

            # b) RSI distribution zone (55-70)
            if 55 <= rsi <= 70:
                momentum_score += 3
            elif rsi < 30:
                momentum_score -= 3  # Already oversold — don't short

            # c) MACD Bearish
            if macd < macd_signal:
                momentum_score += 4

            # d) CMF showing distribution
            if cmf < -0.05:
                momentum_score += 5
            elif cmf < -0.01:
                momentum_score += 3
            elif cmf > 0.05:
                momentum_score -= 5  # Strong accumulation — don't short

            momentum_score = max(0, min(momentum_score, 20))

            # ================================================================
            # TOTAL BEARISH SCORE
            # ================================================================
            total_score = trend_score + resistance_score + vsa_score + momentum_score

            details = {
                "close_price": float(close_exec),
                "direction": "SHORT",
                "trend_score": trend_score,
                "resistance_score": resistance_score,
                "vsa_score": vsa_score,
                "momentum_score": momentum_score,
                "total_score": total_score,
                "in_bearish_ob": in_bearish_ob,
                "rsi": float(rsi),
                "cmf": float(cmf),
                "adx_1h": float(adx_1h) if adx_1h else None,
            }

            return total_score, details

        except Exception as e:
            logger.error(f"Error calculating bearish score: {e}")
            return 0, {}

    # ================================================================
    # RANGE SCORE (for LONG/SHORT mean reversion entries)
    # ================================================================
    @staticmethod
    def calculate_range_score(df_exec: pd.DataFrame, df_1h: pd.DataFrame) -> tuple:
        """
        Calculate a mean-reversion score for Range markets.
        Returns:
            direction ('LONG' or 'SHORT'), score (int), details (dict)
        """
        try:
            if len(df_exec) < 2 or len(df_1h) < 2:
                return 'HOLD', 0, {}

            latest_exec = df_exec.iloc[-2]
            close_exec = latest_exec['close']
            rsi = latest_exec.get('RSI_14', 50)
            stochrsi_k = latest_exec.get('STOCHRSIk_14_14_3_3')
            stochrsi_d = latest_exec.get('STOCHRSId_14_14_3_3')
            bb_lower = latest_exec.get('BBL_20_2.0', latest_exec.get('BBL_20_2.0_2.0'))
            bb_upper = latest_exec.get('BBU_20_2.0', latest_exec.get('BBU_20_2.0_2.0'))
            bb_mid = latest_exec.get('BBM_20_2.0', latest_exec.get('BBM_20_2.0_2.0'))
            cmf = latest_exec.get('CMF_20', 0)

            poc, val, vah = MicrostructureAnalyzer.calculate_volume_profile(df_1h)

            long_score = 0
            short_score = 0

            # ---- BBands: price at lower band = long opportunity, upper = short ----
            if bb_lower and close_exec <= bb_lower:
                long_score += 15
            elif bb_upper and close_exec >= bb_upper:
                short_score += 15

            # ---- RSI mean reversion ----
            if rsi <= 35:
                long_score += 10
            elif rsi >= 65:
                short_score += 10
            elif rsi <= 45:
                long_score += 5
            elif rsi >= 55:
                short_score += 5

            # ---- StochRSI ----
            if stochrsi_k is not None and stochrsi_d is not None:
                if stochrsi_k < 20 and stochrsi_k > stochrsi_d:
                    long_score += 10
                elif stochrsi_k > 80 and stochrsi_k < stochrsi_d:
                    short_score += 10

            # ---- POC / Value Area ----
            if poc:
                dist = (close_exec - poc) / poc
                if dist < -0.01:  # Below POC
                    long_score += 8
                elif dist > 0.01:  # Above POC
                    short_score += 8

            # ---- CMF ----
            if cmf > 0.03:
                long_score += 7
            elif cmf < -0.03:
                short_score += 7

            details = {
                "close_price": float(close_exec),
                "rsi": float(rsi),
                "cmf": float(cmf),
                "long_score": long_score,
                "short_score": short_score,
            }

            if long_score >= 30 and long_score > short_score:
                return 'LONG', long_score, details
            elif short_score >= 30 and short_score > long_score:
                return 'SHORT', short_score, details
            else:
                return 'HOLD', 0, details

        except Exception as e:
            logger.error(f"Error calculating range score: {e}")
            return 'HOLD', 0, {}

    # ================================================================
    # UNIFIED SIGNAL GENERATOR (Regime-Aware)
    # ================================================================
    @staticmethod
    def generate_signals(df_exec: pd.DataFrame, df_1h: pd.DataFrame = None, regime_mode: bool = False, spot_mode: bool = False):
        """
        Evaluate quantitative signals.
        If regime_mode=True, returns regime-aware signals: 'BUY_LONG', 'SELL_SHORT', or 'HOLD'.
        If regime_mode=False (default), returns legacy 'BUY', 'SELL', 'HOLD' for backward compatibility.
        """
        if df_exec is None or df_exec.empty:
            return 'HOLD'

        if len(df_exec) < 2:
            return 'HOLD'

        # If 1h data is not available, run legacy fallback logic
        if df_1h is None or df_1h.empty or len(df_1h) < 2:
            latest = df_exec.iloc[-2]
            close_price = latest['close']
            rsi = latest.get('RSI_14', 50)
            macd = latest.get('MACD_12_26_9', 0)
            macd_signal = latest.get('MACDs_12_26_9', 0)
            bb_lower = latest.get('BBL_20_2.0_2.0', latest.get('BBL_20_2.0'))
            bb_upper = latest.get('BBU_20_2.0_2.0', latest.get('BBU_20_2.0'))

            if rsi < 35 and bb_lower and close_price <= bb_lower and macd > macd_signal:
                return 'BUY'
            elif rsi > 65 and bb_upper and close_price >= bb_upper and macd < macd_signal:
                return 'SELL'
            return 'HOLD'

        # ====== REGIME-AWARE MODE ======
        if regime_mode:
            regime = QuantitativeStrategy.detect_market_regime(df_1h)
            latest_exec = df_exec.iloc[-2]
            ema_50_exec = latest_exec.get('EMA_50')
            close_exec = latest_exec['close']

            if spot_mode:
                # Highly optimized Spot Long-Only strategy (MACD_RSI):
                # Entry: MACD(12,26) crosses above signal(9) + price > EMA50 + RSI < 55
                if len(df_exec) >= 3:
                    prev_exec = df_exec.iloc[-3]
                    macd_latest = latest_exec.get('MACD_12_26_9')
                    macd_sig_latest = latest_exec.get('MACDs_12_26_9')
                    macd_prev = prev_exec.get('MACD_12_26_9')
                    macd_sig_prev = prev_exec.get('MACDs_12_26_9')
                    
                    if (macd_latest is not None and macd_sig_latest is not None and
                        macd_prev is not None and macd_sig_prev is not None):
                        
                        macd_cross = macd_latest > macd_sig_latest and macd_prev <= macd_sig_prev
                        rsi = latest_exec.get('RSI_14', 50)
                        
                        if macd_cross and ema_50_exec and close_exec > ema_50_exec and rsi < 55:
                            return 'BUY_LONG'
                return 'HOLD'

            if regime == 'UPTREND':
                # LONG only — use existing bullish scoring with guards
                score, details = QuantitativeStrategy.calculate_quantitative_score(df_exec, df_1h)
                trend_score = details.get('trend_score', 0)
                if trend_score < 13:
                    return 'HOLD'
                if ema_50_exec and close_exec < ema_50_exec:
                    return 'HOLD'
                if len(df_exec) > 5:
                    ema_50_prev = df_exec.iloc[-5].get('EMA_50')
                    if ema_50_exec and ema_50_prev and ema_50_exec < ema_50_prev:
                        return 'HOLD'
                if score >= Config.MIN_SCORE_THRESHOLD:
                    return 'BUY_LONG'

            elif regime == 'DOWNTREND':
                # SHORT only — use bearish scoring with inverted guards
                score, details = QuantitativeStrategy.calculate_bearish_score(df_exec, df_1h)
                trend_score = details.get('trend_score', 0)
                if trend_score < 13:
                    return 'HOLD'
                # Guard: price must be BELOW EMA_50 on exec timeframe
                if ema_50_exec and close_exec > ema_50_exec:
                    return 'HOLD'
                # Guard: EMA_50 must be falling
                if len(df_exec) > 5:
                    ema_50_prev = df_exec.iloc[-5].get('EMA_50')
                    if ema_50_exec and ema_50_prev and ema_50_exec > ema_50_prev:
                        return 'HOLD'
                if score >= Config.MIN_SCORE_THRESHOLD:
                    return 'SELL_SHORT'

            elif regime == 'RANGE':
                # Mean reversion — can go LONG or SHORT
                direction, score, details = QuantitativeStrategy.calculate_range_score(df_exec, df_1h)
                if direction == 'LONG':
                    return 'BUY_LONG'
                elif direction == 'SHORT':
                    return 'SELL_SHORT'

            return 'HOLD'

        # ====== LEGACY MODE (Long-only, backward compatible with main.py) ======
        score, details = QuantitativeStrategy.calculate_quantitative_score(df_exec, df_1h)
        logger.info(f"📊 Quantitative Score: {score}/100 (Threshold: {Config.MIN_SCORE_THRESHOLD})")
        logger.debug(f"Score details: {details}")

        # ---- GUARD 1: Mandatory trend filter on 1H ----
        trend_score = details.get('trend_score', 0)
        if trend_score < 13:
            return 'HOLD'

        # ---- GUARD 2: Execution-timeframe trend direction (15m) ----
        latest_exec = df_exec.iloc[-2]
        ema_50_exec = latest_exec.get('EMA_50')
        close_exec = latest_exec['close']
        if ema_50_exec and close_exec < ema_50_exec:
            logger.debug(f"⛔ Exec-TF trend filter: price {close_exec:.2f} < EMA50 {ema_50_exec:.2f}")
            return 'HOLD'

        # ---- GUARD 3: EMA_50 must be rising (current > 3 candles ago) ----
        if len(df_exec) > 5:
            ema_50_prev = df_exec.iloc[-5].get('EMA_50')
            if ema_50_exec and ema_50_prev and ema_50_exec < ema_50_prev:
                logger.debug(f"⛔ EMA50 declining: {ema_50_exec:.2f} < {ema_50_prev:.2f} (3 candles ago)")
                return 'HOLD'

        if score >= Config.MIN_SCORE_THRESHOLD:
            return 'BUY'
        
        # Simple Sell Signal if momentum flips heavily bearish and we want to exit early
        # Note: Position tracking in main.py will handle Trailing Stop & SL/TP,
        # but a quantitative SELL signal can act as an emergency structured exit.
        latest_exec = df_exec.iloc[-2]
        stochrsi_k = latest_exec.get('STOCHRSIk_14_14_3_3')
        stochrsi_d = latest_exec.get('STOCHRSId_14_14_3_3')
        rsi = latest_exec.get('RSI_14', 50)

        # Sell if overbought with bearish cross-down
        if rsi > 70 and stochrsi_k is not None and stochrsi_d is not None:
            if stochrsi_k > 80 and stochrsi_k < stochrsi_d:
                return 'SELL'

        return 'HOLD'

    @staticmethod
    def get_latest_atr(df: pd.DataFrame):
        """Return the latest ATR value."""
        if df is None or df.empty:
            return None
        latest = df.iloc[-1]
        atr_col = f"ATRr_{Config.ATR_PERIOD}"
        return latest.get(atr_col, None)

