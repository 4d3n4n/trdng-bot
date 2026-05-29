import pandas as pd
import numpy as np
from loguru import logger
from config import Config

# Caches for fast backtesting / optimization
_vp_cache = {}
_ob_cache = {}
_fvg_cache = {}
_vsa_cache = {}
_sweep_cache = {}

class MicrostructureAnalyzer:
    @staticmethod
    def calculate_volume_profile(df: pd.DataFrame, lookback: int = None, num_bins: int = None):
        """
        Calculate the Volume Profile over the last 'lookback' candles.
        Returns:
            poc_price: Point of Control (price level with max volume)
            vah_price: Value Area High (upper bound of 70% volume)
            val_price: Value Area Low (lower bound of 70% volume)
        """
        try:
            lookback = lookback or Config.VP_LOOKBACK
            num_bins = num_bins or Config.VP_BINS

            if len(df) < 10:
                return None, None, None

            # Cache lookup
            last_ts = df.iloc[-1]['timestamp']
            cache_key = (last_ts, lookback, num_bins)
            if cache_key in _vp_cache:
                return _vp_cache[cache_key]

            # Get recent data
            recent_df = df.tail(lookback)

            # Determine price range
            min_price = recent_df['low'].min()
            max_price = recent_df['high'].max()

            if min_price == max_price:
                return min_price, min_price, min_price

            # Create price bins
            bins = np.linspace(min_price, max_price, num_bins + 1)
            bin_centers = (bins[:-1] + bins[1:]) / 2

            # Accumulate volume per bin (numpy-vectorized version)
            close_vals = recent_df['close'].values
            volume_vals = recent_df['volume'].values
            bin_indices = np.digitize(close_vals, bins) - 1
            bin_indices = np.clip(bin_indices, 0, num_bins - 1)
            volumes = np.bincount(bin_indices, weights=volume_vals, minlength=num_bins)

            # POC is the center of the bin with max volume
            poc_idx = np.argmax(volumes)
            poc_price = float(bin_centers[poc_idx])

            # Value Area (VA) - 70% of total volume centered around POC
            total_volume = np.sum(volumes)
            target_volume = total_volume * 0.70

            # Expand from POC to find VAH and VAL
            left_idx = poc_idx
            right_idx = poc_idx
            current_volume = volumes[poc_idx]

            while current_volume < target_volume:
                # Compare volume on left and right, add the larger one
                has_left = left_idx > 0
                has_right = right_idx < num_bins - 1

                if not has_left and not has_right:
                    break

                if has_left and has_right:
                    if volumes[left_idx - 1] >= volumes[right_idx + 1]:
                        left_idx -= 1
                        current_volume += volumes[left_idx]
                    else:
                        right_idx += 1
                        current_volume += volumes[right_idx]
                elif has_left:
                    left_idx -= 1
                    current_volume += volumes[left_idx]
                elif has_right:
                    right_idx += 1
                    current_volume += volumes[right_idx]

            val_price = float(bins[left_idx])
            vah_price = float(bins[right_idx + 1])

            res = (poc_price, val_price, vah_price)
            _vp_cache[cache_key] = res
            return res

        except Exception as e:
            logger.error(f"Error calculating Volume Profile: {e}")
            return None, None, None

    @staticmethod
    def detect_order_blocks(df: pd.DataFrame, lookback: int = None, swing_period: int = None):
        """
        Detect unmitigated Bullish and Bearish Order Blocks.
        Returns:
            list of dicts containing active (unmitigated) order blocks:
            [{"type": "BULLISH"|"BEARISH", "top": float, "bottom": float, "index": int, "volume": float}]
        """
        try:
            lookback = lookback or Config.OB_LOOKBACK
            swing_period = swing_period or Config.OB_SWING_PERIOD

            if len(df) < (swing_period * 2 + 1):
                return []

            # Cache lookup
            last_ts = df.iloc[-1]['timestamp']
            cache_key = (last_ts, lookback, swing_period)
            if cache_key in _ob_cache:
                return _ob_cache[cache_key]

            # Use available history up to lookback limit
            actual_lookback = min(len(df), lookback)
            sub_df = df.tail(actual_lookback)
            n = len(sub_df)

            # Convert to numpy arrays for speed
            close_arr = sub_df['close'].values
            open_arr = sub_df['open'].values
            high_arr = sub_df['high'].values
            low_arr = sub_df['low'].values
            volume_arr = sub_df['volume'].values
            ts_arr = sub_df['timestamp'].values if 'timestamp' in sub_df.columns else None

            # 1. Detect Swing Highs and Swing Lows
            swing_highs = []
            swing_lows = []

            for i in range(swing_period, n - swing_period):
                val = close_arr[i]
                is_high = True
                for j in range(1, swing_period + 1):
                    if val < close_arr[i - j] or val < close_arr[i + j]:
                        is_high = False
                        break
                if is_high:
                    swing_highs.append((i, val))

                is_low = True
                for j in range(1, swing_period + 1):
                    if val > close_arr[i - j] or val > close_arr[i + j]:
                        is_low = False
                        break
                if is_low:
                    swing_lows.append((i, val))

            order_blocks = []

            # 2. Find Breaks of Structure (BOS)
            for i in range(1, n):
                close = close_arr[i]
                prev_close = close_arr[i - 1]

                # Bullish BOS
                recent_highs = [sh for sh in swing_highs if sh[0] < i]
                if recent_highs:
                    last_swing_high_idx, last_swing_high_val = recent_highs[-1]
                    if close > last_swing_high_val and prev_close <= last_swing_high_val:
                        ob_idx = None
                        for k in range(i - 1, max(0, last_swing_high_idx - 5), -1):
                            if close_arr[k] < open_arr[k]:
                                ob_idx = k
                                break
                        if ob_idx is not None:
                            order_blocks.append({
                                "type": "BULLISH",
                                "top": float(high_arr[ob_idx]),
                                "bottom": float(low_arr[ob_idx]),
                                "index": ob_idx,
                                "time": ts_arr[ob_idx] if ts_arr is not None else None,
                                "volume": float(volume_arr[ob_idx]),
                                "mitigated": False
                            })

                # Bearish BOS
                recent_lows = [sl for sl in swing_lows if sl[0] < i]
                if recent_lows:
                    last_swing_low_idx, last_swing_low_val = recent_lows[-1]
                    if close < last_swing_low_val and prev_close >= last_swing_low_val:
                        ob_idx = None
                        for k in range(i - 1, max(0, last_swing_low_idx - 5), -1):
                            if close_arr[k] > open_arr[k]:
                                ob_idx = k
                                break
                        if ob_idx is not None:
                            order_blocks.append({
                                "type": "BEARISH",
                                "top": float(high_arr[ob_idx]),
                                "bottom": float(low_arr[ob_idx]),
                                "index": ob_idx,
                                "time": ts_arr[ob_idx] if ts_arr is not None else None,
                                "volume": float(volume_arr[ob_idx]),
                                "mitigated": False
                            })

            # 3. Check Mitigation
            for ob in order_blocks:
                ob_idx = ob["index"]
                ob_type = ob["type"]
                bottom = ob["bottom"]
                top = ob["top"]

                for i in range(ob_idx + 1, n):
                    low = low_arr[i]
                    high = high_arr[i]

                    if ob_type == "BULLISH" and low < bottom:
                        ob["mitigated"] = True
                        break
                    elif ob_type == "BEARISH" and high > top:
                        ob["mitigated"] = True
                        break

            active_obs = [ob for ob in order_blocks if not ob["mitigated"]]
            _ob_cache[cache_key] = active_obs
            return active_obs

        except Exception as e:
            logger.error(f"Error detecting order blocks: {e}")
            return []

    @staticmethod
    def detect_fvgs(df: pd.DataFrame, lookback: int = 50):
        """
        Detect Fair Value Gaps (FVG) / Imbalances.
        A Bullish FVG occurs when the Low of candle 3 is greater than the High of candle 1.
        A Bearish FVG occurs when the High of candle 3 is less than the Low of candle 1.
        
        Returns:
            list of dicts containing active FVG:
            [{"type": "BULLISH"|"BEARISH", "top": float, "bottom": float, "index": int}]
        """
        try:
            if len(df) < 3:
                return []

            # Cache lookup
            last_ts = df.iloc[-1]['timestamp']
            cache_key = (last_ts, lookback)
            if cache_key in _fvg_cache:
                return _fvg_cache[cache_key]

            actual_lookback = min(len(df), lookback)
            sub_df = df.tail(actual_lookback).copy().reset_index(drop=True)
            n = len(sub_df)

            fvgs = []

            for i in range(2, n):
                high_1 = sub_df.loc[i - 2, 'high']
                low_1 = sub_df.loc[i - 2, 'low']
                
                high_3 = sub_df.loc[i, 'high']
                low_3 = sub_df.loc[i, 'low']

                # Bullish FVG (buying imbalance)
                # Candle 2 is large bullish. Gap between High of Candle 1 and Low of Candle 3.
                if low_3 > high_1:
                    fvgs.append({
                        "type": "BULLISH",
                        "top": float(low_3),
                        "bottom": float(high_1),
                        "index": i - 1,
                        "time": sub_df.loc[i-1, 'timestamp'] if 'timestamp' in sub_df.columns else None,
                        "mitigated": False
                    })

                # Bearish FVG (selling imbalance)
                # Candle 2 is large bearish. Gap between Low of Candle 1 and High of Candle 3.
                elif high_3 < low_1:
                    fvgs.append({
                        "type": "BEARISH",
                        "top": float(low_1),
                        "bottom": float(high_3),
                        "index": i - 1,
                        "time": sub_df.loc[i-1, 'timestamp'] if 'timestamp' in sub_df.columns else None,
                        "mitigated": False
                    })

            # Check if FVGs have been mitigated/filled by subsequent prices
            for fvg in fvgs:
                fvg_idx = fvg["index"]
                fvg_type = fvg["type"]
                top = fvg["top"]
                bottom = fvg["bottom"]

                for i in range(fvg_idx + 2, n):
                    low = sub_df.loc[i, 'low']
                    high = sub_df.loc[i, 'high']

                    if fvg_type == "BULLISH" and low <= bottom:
                        # Price came down and filled the gap
                        fvg["mitigated"] = True
                        break
                    elif fvg_type == "BEARISH" and high >= top:
                        # Price came up and filled the gap
                        fvg["mitigated"] = True
                        break

            res = [f for f in fvgs if not f.get("mitigated", False)]
            _fvg_cache[cache_key] = res
            return res

        except Exception as e:
            logger.error(f"Error detecting FVGs: {e}")
            return []

    @staticmethod
    def calculate_vsa_features(df: pd.DataFrame):
        """
        Analyze volume spread (effort vs result).
        Returns:
            dict containing:
                "no_supply" (bool): True if down candle with below-average volume.
                "absorption" (bool): True if heavy buying volume absorbing selling.
        """
        try:
            if len(df) < 21:
                return {"no_supply": False, "absorption": False}

            # Cache lookup
            last_ts = df.iloc[-1]['timestamp']
            cache_key = (last_ts,)
            if cache_key in _vsa_cache:
                return _vsa_cache[cache_key]
            
            # Last closed candle
            latest = df.iloc[-2]
            
            # Average volume of the past 20 closed candles
            volume_ma = df['volume'].tail(21).iloc[:-1].mean()
            
            vol = latest['volume']
            close = latest['close']
            open_val = latest['open']
            high = latest['high']
            low = latest['low']
            
            spread = high - low
            if spread == 0:
                return {"no_supply": False, "absorption": False}
                
            close_position = (close - low) / spread
            
            # No Supply: Down bar with below-average volume (seller exhaustion)
            no_supply = (close < open_val) and (vol < volume_ma)
            
            # Absorption: Above-average volume closing in the upper third (buying strength)
            absorption = (vol > 1.5 * volume_ma) and (close_position >= 0.66)
            
            res = {"no_supply": no_supply, "absorption": absorption}
            _vsa_cache[cache_key] = res
            return res
        except Exception as e:
            logger.error(f"Error calculating VSA features: {e}")
            return {"no_supply": False, "absorption": False}

    @staticmethod
    def detect_liquidity_sweeps(df_5m: pd.DataFrame, df_1h: pd.DataFrame):
        """
        Detect if the 5m price swept (stop hunted) any major 1H swing low/support 
        before closing back above it.
        """
        try:
            if len(df_5m) < 2 or len(df_1h) < 15:
                return False

            # Cache lookup
            last_ts_5m = df_5m.iloc[-1]['timestamp']
            last_ts_1h = df_1h.iloc[-1]['timestamp']
            cache_key = (last_ts_5m, last_ts_1h)
            if cache_key in _sweep_cache:
                return _sweep_cache[cache_key]
                
            # Detect swing lows on 1h (represented by bottoms of BULLISH Order Blocks)
            active_obs_or_swings = MicrostructureAnalyzer.detect_order_blocks(df_1h)
            swing_lows_1h = [ob["bottom"] for ob in active_obs_or_swings if ob["type"] == "BULLISH"]
            
            # Fallback: calculate manual swing lows on df_1h if no order blocks are present
            if not swing_lows_1h:
                swing_lows_1h = []
                for i in range(2, len(df_1h) - 2):
                    low_val = df_1h.loc[i, 'low']
                    if low_val < df_1h.loc[i-1, 'low'] and low_val < df_1h.loc[i-2, 'low'] and \
                       low_val < df_1h.loc[i+1, 'low'] and low_val < df_1h.loc[i+2, 'low']:
                        swing_lows_1h.append(low_val)
                        
            if not swing_lows_1h:
                return False
                
            latest_5m = df_5m.iloc[-2]  # Avoid repainting
            close_5m = latest_5m['close']
            low_5m = latest_5m['low']
            
            # Check if low_5m went below a 1h support but closed above it (with a tiny 0.05% buffer)
            for sl in swing_lows_1h:
                if low_5m < sl and close_5m >= sl * 0.9995:
                    _sweep_cache[cache_key] = True
                    return True
                    
            _sweep_cache[cache_key] = False
            return False
        except Exception as e:
            logger.error(f"Error detecting liquidity sweeps: {e}")
            return False

