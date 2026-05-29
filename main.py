import asyncio
import json
import os
import time
from loguru import logger
from config import Config
from exchange_api import ExchangeAPI
from strategies import QuantitativeStrategy
from ai_agent import MasterOrchestratorAgent

STATE_FILE = "trade_state.json"

class CryptoBot:
    def __init__(self):
        logger.add("trading_bot.log", rotation="10 MB", retention="10 days", level="INFO")
        self.api = ExchangeAPI()
        self.orchestrator = MasterOrchestratorAgent()
        self.strategy = QuantitativeStrategy()

        # Risk Management State
        self.initial_balance = self.get_portfolio_equity()
        self.current_balance = self.api.get_balance()  # Free USDT balance
        logger.info(f"Bot Initialized. Starting Total Portfolio Equity: {self.initial_balance:.2f} USDT")

        # Position State Tracking per Symbol
        self.positions = {sym: {
            "active_position_size": 0.0,
            "entry_price": None,
            "sl_price": None,
            "tp_price": None,
            "highest_price_reached": 0.0,
            "lowest_price_reached": 999999999.0,
            "breakeven_active": False,
            "last_sl_hit_ts": None,
            "last_signal_timestamp": None,
            "position_dir": None
        } for sym in Config.SYMBOLS}

        # Restore persisted state (survives restarts)
        self._load_state()

    # ──────────────────────────────────────────────
    # State Persistence (survives bot restarts)
    # ──────────────────────────────────────────────

    def _save_state(self):
        """Persist positions state to disk."""
        try:
            with open(STATE_FILE, 'w') as f:
                json.dump(self.positions, f, indent=2)
        except Exception as e:
            logger.error(f"Failed to save trade state: {e}")

    def _load_state(self):
        """Restore trade state from disk."""
        try:
            if os.path.exists(STATE_FILE):
                with open(STATE_FILE, 'r') as f:
                    state = json.load(f)
                # Merge into self.positions
                for sym in Config.SYMBOLS:
                    if sym in state:
                        self.positions[sym] = state[sym]
                        pos = self.positions[sym]
                        if pos.get("sl_price") and pos.get("tp_price"):
                            logger.info(f"♻️ Restored position state for {sym} — Entry: {pos['entry_price']}, SL: {pos['sl_price']}, TP: {pos['tp_price']}, Dir: {pos['position_dir']}")
                        if pos.get("last_sl_hit_ts"):
                            logger.info(f"♻️ Restored cooldown state for {sym} — Last SL hit: {pos['last_sl_hit_ts']}")
                        if pos.get("last_signal_timestamp"):
                            logger.info(f"♻️ Restored last signal timestamp for {sym} — {pos['last_signal_timestamp']}")
        except Exception as e:
            logger.error(f"Failed to load trade state: {e}")

    def _clear_position(self, symbol):
        """Clear position tracking for a specific symbol and persist."""
        self.positions[symbol] = {
            "active_position_size": 0.0,
            "entry_price": None,
            "sl_price": None,
            "tp_price": None,
            "highest_price_reached": 0.0,
            "lowest_price_reached": 999999999.0,
            "breakeven_active": False,
            "last_sl_hit_ts": self.positions[symbol].get("last_sl_hit_ts"),
            "last_signal_timestamp": self.positions[symbol].get("last_signal_timestamp"),
            "position_dir": None
        }
        self._save_state()

    # ──────────────────────────────────────────────
    # Risk Management & Portfolio Logic
    # ──────────────────────────────────────────────

    def _is_in_cooldown(self, symbol):
        """Check if the bot is in cooldown for a symbol after a stop-loss hit."""
        last_sl_hit = self.positions[symbol].get("last_sl_hit_ts")
        if last_sl_hit is None:
            return False
        elapsed = time.time() - last_sl_hit
        cooldown_sec = Config.SYMBOL_PARAMS[symbol]["COOLDOWN_SEC"]
        if elapsed < cooldown_sec:
            remaining = int(cooldown_sec - elapsed)
            logger.info(f"⏳ Cooldown active for {symbol} — {remaining}s remaining after SL hit.")
            return True
        return False

    def check_kill_switch(self, current_equity):
        """Halt trading if max daily drawdown is reached."""
        if self.initial_balance <= 0:
            return False

        drawdown = (self.initial_balance - current_equity) / self.initial_balance
        if drawdown >= Config.MAX_DAILY_DRAWDOWN_PCT:
            logger.critical(f"KILL SWITCH ACTIVATED! Drawdown ({drawdown*100:.2f}%) exceeded {Config.MAX_DAILY_DRAWDOWN_PCT*100}%.")
            return True
        return False

    def get_portfolio_equity(self):
        """Compute the total equity of the account across all traded symbols plus cash."""
        try:
            total_equity = self.api.get_balance("USDT")
            for sym in Config.SYMBOLS:
                base_asset = sym.split('/')[0]
                base_balance = self.api.get_balance(base_asset)
                if base_balance > 0:
                    current_price = self.api.get_current_price(sym)
                    if current_price:
                        total_equity += base_balance * current_price
            return total_equity
        except Exception as e:
            logger.error(f"Error calculating total portfolio equity: {e}")
            return self.api.get_balance("USDT")

    def calculate_position_size(self, symbol, current_price, adx_15m):
        """Calculate dynamic position size based on free balance and ADX trend strength."""
        if current_price <= 0:
            return 0

        # Dynamic Sizing based on ADX (Trend Strength)
        if adx_15m > 25:
            allocation_pct = Config.TRADE_ALLOCATION_PCT
        elif adx_15m < 20:
            allocation_pct = Config.TRADE_ALLOCATION_PCT * 0.50
        else:
            # Linear scaling between 0.50 and 1.00 of standard allocation
            allocation_pct = Config.TRADE_ALLOCATION_PCT * (0.50 + (adx_15m - 20) * 0.50 / 5.0)

        # Amount in USDT to invest
        invest_amount = self.current_balance * allocation_pct

        # Number of base asset units to buy
        position_size = invest_amount / current_price

        # Validate against exchange minimum order amount
        min_amount = self.api.get_min_order_amount(symbol)
        if position_size < min_amount:
            logger.warning(f"Position size {position_size} is below exchange minimum {min_amount} for {symbol}. Trade aborted.")
            return 0

        # Round to the exchange's precision
        precision = self.api.get_amount_precision(symbol)
        return round(position_size, precision)

    # ──────────────────────────────────────────────
    # Main Trading Loop
    # ──────────────────────────────────────────────

    async def run(self):
        logger.info("Starting Advanced Multi-Crypto V3 Trading Loop...")
        logger.info(f"Symbols tracked: {Config.SYMBOLS}")
        logger.info(f"Execution timeframe: {Config.TIMEFRAME} | Trend timeframe: {Config.TREND_TIMEFRAME}")

        while True:
            try:
                # 1. Update Equity & Check Kill Switch
                current_equity = self.get_portfolio_equity()
                self.current_balance = self.api.get_balance()  # Free USDT balance
                logger.info(f"Current Total Portfolio Equity: {current_equity:.2f} USDT | Free Balance: {self.current_balance:.2f} USDT")

                if self.check_kill_switch(current_equity):
                    break  # Stop the bot

                # 2. Iterate through each configured symbol
                for sym in Config.SYMBOLS:
                    pos = self.positions[sym]
                    
                    df_exec = self.api.get_ohlcv(sym, Config.TIMEFRAME, limit=300)
                    df_1h = self.api.get_ohlcv(sym, Config.TREND_TIMEFRAME, limit=250)

                    if df_exec is None or df_exec.empty or df_1h is None or df_1h.empty:
                        logger.warning(f"Failed to fetch market data for {sym}. Skipping symbol.")
                        continue

                    current_price = self.api.get_current_price(sym)
                    if not current_price:
                        logger.warning(f"Failed to fetch current ticker price for {sym}. Skipping symbol.")
                        continue

                    # Add Technical Indicators
                    df_exec_with_indicators = self.strategy.add_indicators(df_exec, timeframe=Config.TIMEFRAME)
                    df_1h_with_indicators = self.strategy.add_indicators(df_1h, timeframe="1h")

                    atr = self.strategy.get_latest_atr(df_exec_with_indicators)
                    if not atr:
                        logger.warning(f"Could not calculate ATR for {sym}. Skipping symbol.")
                        continue

                    # 3. Handle Active Position Monitoring (Trailing Stop & Breakeven)
                    if pos["position_dir"] is not None and pos["sl_price"] is not None:
                        if pos["entry_price"] is None:
                            pos["entry_price"] = current_price
                            pos["highest_price_reached"] = current_price
                            pos["lowest_price_reached"] = current_price
                            self._save_state()

                        if pos["position_dir"] == 'LONG':
                            pos["highest_price_reached"] = max(pos["highest_price_reached"], current_price)

                            # A. Check Breakeven Trigger
                            if not pos["breakeven_active"]:
                                breakeven_trigger_price = pos["entry_price"] + (Config.BREAKEVEN_ATR_TRIGGER * atr)
                                if current_price >= breakeven_trigger_price:
                                    pos["breakeven_active"] = True
                                    pos["sl_price"] = pos["entry_price"] * 1.0022  # Move SL to entry + cover fees
                                    self._save_state()
                                    logger.info(f"🛡️ {sym} Breakeven activated! Stop Loss moved to Entry+fees: {pos['sl_price']}")

                            # B. Check Trailing Stop
                            if pos["breakeven_active"]:
                                calculated_trailing_sl = pos["highest_price_reached"] - (Config.TRAILING_STOP_ATR_MULTIPLIER * atr)
                                if calculated_trailing_sl > pos["sl_price"]:
                                    pos["sl_price"] = calculated_trailing_sl
                                    self._save_state()
                                    logger.info(f"📈 {sym} Trailing Stop updated: {pos['sl_price']:.2f} (Peak: {pos['highest_price_reached']:.2f})")

                            # C. Check Exit Conditions
                            logger.info(f"📊 {sym} LONG Position Active — Price: {current_price:.2f} | SL: {pos['sl_price']:.2f} | TP: {pos['tp_price']:.2f} | Peak: {pos['highest_price_reached']:.2f}")

                            if current_price <= pos["sl_price"]:
                                logger.warning(f"🛑 STOP LOSS HIT for {sym} at {current_price}! Selling position.")
                                self.api.create_market_order(sym, 'sell', pos["active_position_size"])
                                pos["last_sl_hit_ts"] = time.time()
                                self._clear_position(sym)
                                continue
                            elif pos["tp_price"] and current_price >= pos["tp_price"]:
                                logger.success(f"✅ TAKE PROFIT HIT for {sym} at {current_price}! Selling position.")
                                self.api.create_market_order(sym, 'sell', pos["active_position_size"])
                                self._clear_position(sym)
                                continue

                        elif pos["position_dir"] == 'SHORT':
                            pos["lowest_price_reached"] = min(pos["lowest_price_reached"], current_price)

                            # A. Check Breakeven Trigger
                            if not pos["breakeven_active"]:
                                breakeven_trigger_price = pos["entry_price"] - (Config.BREAKEVEN_ATR_TRIGGER * atr)
                                if current_price <= breakeven_trigger_price:
                                    pos["breakeven_active"] = True
                                    pos["sl_price"] = pos["entry_price"] * 1.0022  # SL above entry
                                    self._save_state()
                                    logger.info(f"🛡️ {sym} Breakeven activated! Stop Loss moved to Entry+fees: {pos['sl_price']}")

                            # B. Check Trailing Stop
                            if pos["breakeven_active"]:
                                calculated_trailing_sl = pos["lowest_price_reached"] + (Config.TRAILING_STOP_ATR_MULTIPLIER * atr)
                                if calculated_trailing_sl < pos["sl_price"]:
                                    pos["sl_price"] = calculated_trailing_sl
                                    self._save_state()
                                    logger.info(f"📈 {sym} Trailing Stop updated: {pos['sl_price']:.2f} (Trough: {pos['lowest_price_reached']:.2f})")

                            # C. Check Exit Conditions
                            logger.info(f"📊 {sym} SHORT Position Active — Price: {current_price:.2f} | SL: {pos['sl_price']:.2f} | TP: {pos['tp_price']:.2f} | Trough: {pos['lowest_price_reached']:.2f}")

                            if current_price >= pos["sl_price"]:
                                logger.warning(f"🛑 STOP LOSS HIT for {sym} at {current_price}! Closing short.")
                                self.api.create_market_order(sym, 'buy', pos["active_position_size"])
                                pos["last_sl_hit_ts"] = time.time()
                                self._clear_position(sym)
                                continue
                            elif pos["tp_price"] and current_price <= pos["tp_price"]:
                                logger.success(f"✅ TAKE PROFIT HIT for {sym} at {current_price}! Closing short.")
                                self.api.create_market_order(sym, 'buy', pos["active_position_size"])
                                self._clear_position(sym)
                                continue

                    # 4. Apply Quantitative Strategy (if no position is held)
                    else:
                        latest_closed_candle = df_exec_with_indicators.iloc[-2]
                        latest_closed_ts_str = str(latest_closed_candle['timestamp'])

                        if pos["last_signal_timestamp"] != latest_closed_ts_str:
                            logger.info(f"🔍 [{sym}] Evaluating signal for new closed candle: {latest_closed_ts_str}")
                            quant_signal = self.strategy.generate_signals(df_exec_with_indicators, df_1h_with_indicators, regime_mode=True, spot_mode=Config.SPOT_MODE)
                            logger.info(f"[{sym}] Quantitative Signal: {quant_signal}")

                            # 5. Process Signal
                            if quant_signal in ('BUY_LONG', 'SELL_SHORT'):
                                if self._is_in_cooldown(sym):
                                    logger.info(f"[{sym}] Trade signal ignored due to post-SL cooldown.")
                                else:
                                    # Ensure we have free balance in USDT before placing order
                                    self.current_balance = self.api.get_balance()
                                    if self.current_balance < 10.0:
                                        logger.warning(f"[{sym}] Insufficient USDT balance ({self.current_balance:.2f} USDT). Skipping.")
                                        pos["last_signal_timestamp"] = latest_closed_ts_str
                                        self._save_state()
                                        continue

                                    swarm_signal = 'BUY' if quant_signal == 'BUY_LONG' else 'SELL'
                                    
                                    # 6. Multi-Agent Swarm Validation
                                    decision = self.orchestrator.get_final_decision(
                                        sym, 
                                        swarm_signal, 
                                        df_exec_with_indicators, 
                                        df_1h_with_indicators, 
                                        atr
                                    )

                                    if decision.get("execute", False):
                                        logger.info(f"Trade {quant_signal} for {sym} Validated by the Swarm!")

                                        # Get ADX for dynamic sizing
                                        adx_val = latest_closed_candle.get('ADX_14', 20.0)
                                        if np.isnan(adx_val):
                                            adx_val = 20.0

                                        # Calculate Dynamic Position Sizing
                                        position_size = self.calculate_position_size(sym, current_price, adx_val)

                                        if position_size > 0:
                                            if quant_signal == 'BUY_LONG':
                                                order = self.api.create_market_order(sym, 'buy', position_size)
                                                if order:
                                                    logger.success(f"Executed BUY order for {sym} : {position_size}")
                                                    
                                                    pos["entry_price"] = current_price
                                                    pos["highest_price_reached"] = current_price
                                                    pos["breakeven_active"] = False
                                                    pos["position_dir"] = 'LONG'
                                                    pos["active_position_size"] = position_size

                                                    # Load custom parameter overrides
                                                    sl_mult = Config.SYMBOL_PARAMS[sym]["SL_ATR"]
                                                    tp_mult = Config.SYMBOL_PARAMS[sym]["TP_ATR"]

                                                    pos["sl_price"] = current_price - (atr * sl_mult)
                                                    pos["tp_price"] = current_price + (atr * tp_mult)
                                                    self._save_state()

                                                    logger.info(f"[{sym}] Stop-Loss: {pos['sl_price']:.2f} | Take-Profit: {pos['tp_price']:.2f}")
                                            
                                            elif quant_signal == 'SELL_SHORT':
                                                # Check market type
                                                try:
                                                    market = self.api.exchange.market(sym)
                                                    market_type = market.get('type', 'spot')
                                                except Exception:
                                                    market_type = 'spot'

                                                if market_type == 'spot' and Config.EXCHANGE_ID == 'binance':
                                                    logger.warning(f"⚠️ SHORT signal for {sym}, but exchange is in SPOT mode. Skipping.")
                                                else:
                                                    order = self.api.create_market_order(sym, 'sell', position_size)
                                                    if order:
                                                        logger.success(f"Executed SHORT order for {sym} : {position_size}")
                                                        
                                                        pos["entry_price"] = current_price
                                                        pos["lowest_price_reached"] = current_price
                                                        pos["breakeven_active"] = False
                                                        pos["position_dir"] = 'SHORT'
                                                        pos["active_position_size"] = position_size

                                                        # Load custom parameter overrides
                                                        sl_mult = Config.SYMBOL_PARAMS[sym]["SL_ATR"]
                                                        tp_mult = Config.SYMBOL_PARAMS[sym]["TP_ATR"]

                                                        pos["sl_price"] = current_price + (atr * sl_mult)
                                                        pos["tp_price"] = current_price - (atr * tp_mult)
                                                        self._save_state()

                                                        logger.info(f"[{sym}] Stop-Loss: {pos['sl_price']:.2f} | Take-Profit: {pos['tp_price']:.2f}")
                                        else:
                                            logger.warning(f"[{sym}] Calculated size is 0. Aborted.")
                                    else:
                                        logger.info(f"[{sym}] Rejected by Swarm.")

                            pos["last_signal_timestamp"] = latest_closed_ts_str
                            self._save_state()

            except Exception as e:
                logger.error(f"Error in main loop: {e}")

            # Sleep until next interval
            await asyncio.sleep(Config.LOOP_INTERVAL_SEC)

if __name__ == "__main__":
    bot = CryptoBot()
    asyncio.run(bot.run())
