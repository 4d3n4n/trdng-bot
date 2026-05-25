import asyncio
from loguru import logger
from config import Config
from exchange_api import ExchangeAPI
from strategies import QuantitativeStrategy
from ai_agent import MasterOrchestratorAgent

class CryptoBot:
    def __init__(self):
        logger.add("trading_bot.log", rotation="10 MB", retention="10 days", level="INFO")
        self.api = ExchangeAPI()
        self.orchestrator = MasterOrchestratorAgent()
        self.strategy = QuantitativeStrategy()

        # Risk Management State
        self.initial_balance = self.api.get_total_equity(Config.SYMBOL)
        self.current_balance = self.initial_balance
        logger.info(f"Bot Initialized. Starting Equity: {self.initial_balance} USDT")

        # Position State Tracking
        self.active_position_size = 0.0
        self.sl_price = None
        self.tp_price = None

    def check_kill_switch(self, current_equity):
        """Halt trading if max daily drawdown is reached."""
        if self.initial_balance <= 0:
            return False

        drawdown = (self.initial_balance - current_equity) / self.initial_balance
        if drawdown >= Config.MAX_DAILY_DRAWDOWN_PCT:
            logger.critical(f"KILL SWITCH ACTIVATED! Drawdown ({drawdown*100:.2f}%) exceeded {Config.MAX_DAILY_DRAWDOWN_PCT*100}%.")
            return True
        return False

    def calculate_position_size(self, current_price):
        """Calculate the amount to buy based on the configured account allocation."""
        if current_price <= 0:
            return 0

        # Amount in USDT to invest
        invest_amount = self.current_balance * Config.TRADE_ALLOCATION_PCT

        # Number of base asset units to buy
        position_size = invest_amount / current_price

        # Round to a safe precision (e.g., 5 decimal places)
        return round(position_size, 5)

    async def run(self):
        logger.info(f"Starting Trading Loop for {Config.SYMBOL} on {Config.TIMEFRAME} timeframe.")

        while True:
            try:
                # 1. Update Equity & Check Kill Switch
                current_equity = self.api.get_total_equity(Config.SYMBOL)
                self.current_balance = self.api.get_balance() # Keep track of free USDT
                logger.info(f"Current Total Equity: {current_equity} USDT")

                if self.check_kill_switch(current_equity):
                    break # Stop the bot

                # 2. Fetch Market Data
                # Limit must be > 200 to accommodate EMA_200. Using 500.
                df = self.api.get_ohlcv(Config.SYMBOL, Config.TIMEFRAME, limit=500)
                if df is None or df.empty:
                    logger.warning("No data fetched. Skipping iteration.")
                    await asyncio.sleep(Config.LOOP_INTERVAL_SEC)
                    continue

                current_price = self.api.get_current_price(Config.SYMBOL)

                # 3. Enforce Stop-Loss and Take-Profit
                base_asset = Config.SYMBOL.split('/')[0]
                base_balance = self.api.get_balance(base_asset)

                if base_balance > 0 and self.sl_price and self.tp_price:
                    # We hold a position, check SL/TP
                    if current_price <= self.sl_price:
                        logger.warning(f"🛑 STOP LOSS HIT at {current_price}! Selling position.")
                        self.api.create_market_order(Config.SYMBOL, 'sell', base_balance)
                        self.sl_price = None
                        self.tp_price = None
                        continue
                    elif current_price >= self.tp_price:
                        logger.success(f"✅ TAKE PROFIT HIT at {current_price}! Selling position.")
                        self.api.create_market_order(Config.SYMBOL, 'sell', base_balance)
                        self.sl_price = None
                        self.tp_price = None
                        continue

                # 4. Apply Quantitative Strategy
                df_with_indicators = self.strategy.add_indicators(df)
                quant_signal = self.strategy.generate_signals(df_with_indicators)
                logger.info(f"Quantitative Signal: {quant_signal}")

                # 5. Process Signal
                if quant_signal in ['BUY', 'SELL']:
                    atr = self.strategy.get_latest_atr(df_with_indicators)
                    
                    if not current_price or not atr:
                        logger.error("Could not fetch current price or ATR. Trade aborted.")
                        await asyncio.sleep(Config.LOOP_INTERVAL_SEC)
                        continue

                    # 6. Multi-Agent Swarm Validation
                    decision = self.orchestrator.get_final_decision(Config.SYMBOL, quant_signal, df_with_indicators, atr)

                    if decision.get("execute", False):
                        logger.info("Trade Validated by the Multi-Agent Swarm! Proceeding to execution.")

                        # Determine Trade Type
                        side = 'buy' if quant_signal == 'BUY' else 'sell'

                        # Base asset validation for Spot Market (e.g., BTC balance)
                        base_asset = Config.SYMBOL.split('/')[0]
                        base_balance = self.api.get_balance(base_asset)

                        if side == 'sell' and base_balance <= 0:
                            logger.warning(f"Strategy signaled SELL but no {base_asset} available. Skipping trade on Spot market.")
                            continue

                        # 7. Dynamic Risk Management & Position Sizing
                        # Use dynamic multipliers from the Risk Manager
                        sl_multiplier = decision.get("sl_multiplier", Config.STOP_LOSS_ATR_MULTIPLIER)
                        tp_multiplier = decision.get("tp_multiplier", Config.TAKE_PROFIT_ATR_MULTIPLIER)
                        
                        stop_loss_distance = atr * sl_multiplier
                        tp_distance = atr * tp_multiplier

                        if side == 'buy':
                            position_size = self.calculate_position_size(current_price)
                        else:
                            # For a sell, we sell our whole position (or could implement fractional selling)
                            position_size = base_balance

                        if position_size > 0:
                            # Execute Trade
                            order = self.api.create_market_order(Config.SYMBOL, side, position_size)

                            if order:
                                logger.success(f"Successfully executed {side} order for {position_size} {Config.SYMBOL} at ~{current_price}")

                                if side == 'buy':
                                    # Set Stop Loss & Take Profit dynamically
                                    self.sl_price = current_price - stop_loss_distance
                                    self.tp_price = current_price + tp_distance
                                    logger.info(f"Virtual Stop Loss set at: {self.sl_price} (ATR Mul: {sl_multiplier})")
                                    logger.info(f"Virtual Take Profit set at: {self.tp_price} (ATR Mul: {tp_multiplier})")
                                else:
                                    # Reset state after selling
                                    self.sl_price = None
                                    self.tp_price = None
                        else:
                            logger.warning("Calculated position size is 0. Trade aborted.")
                    else:
                        logger.info("Trade Rejected by Multi-Agent Swarm.")
                else:
                    logger.debug("No trade signal. Holding.")

            except Exception as e:
                logger.error(f"Error in main loop: {e}")

            # Sleep until next interval
            await asyncio.sleep(Config.LOOP_INTERVAL_SEC)

if __name__ == "__main__":
    bot = CryptoBot()
    asyncio.run(bot.run())
