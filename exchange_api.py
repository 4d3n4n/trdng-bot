import ccxt
import pandas as pd
from loguru import logger
from config import Config

class ExchangeAPI:
    def __init__(self):
        exchange_class = getattr(ccxt, Config.EXCHANGE_ID)
        self.exchange = exchange_class({
            'apiKey': Config.API_KEY,
            'secret': Config.API_SECRET,
            'enableRateLimit': True,
        })

        # Enable Testnet
        if Config.TESTNET:
            self.exchange.set_sandbox_mode(True)
            logger.info(f"Connected to {Config.EXCHANGE_ID} in TESTNET mode.")
        else:
            logger.warning(f"Connected to {Config.EXCHANGE_ID} in LIVE mode. Real funds at risk!")

        self.exchange.load_markets()

    def get_ohlcv(self, symbol, timeframe, limit=100):
        """Fetch OHLCV data and return as pandas DataFrame."""
        try:
            # Custom handler for 10m timeframe (not natively supported by Binance)
            is_custom_10m = False
            if timeframe == "10m":
                timeframe = "5m"
                limit = limit * 2
                is_custom_10m = True

            ohlcv = self.exchange.fetch_ohlcv(symbol, timeframe, limit=limit)
            df = pd.DataFrame(ohlcv, columns=['timestamp', 'open', 'high', 'low', 'close', 'volume'])
            df['timestamp'] = pd.to_datetime(df['timestamp'], unit='ms')

            if is_custom_10m and not df.empty:
                # Resample 5m data into 10m data
                df.set_index('timestamp', inplace=True)
                df = df.resample('10min').agg({
                    'open': 'first',
                    'high': 'max',
                    'low': 'min',
                    'close': 'last',
                    'volume': 'sum'
                }).dropna()
                df.reset_index(inplace=True)

            return df
        except Exception as e:
            logger.error(f"Error fetching OHLCV data: {e}")
            return None

    def get_balance(self, asset="USDT"):
        """Get the free balance for a specific asset."""
        try:
            balance = self.exchange.fetch_balance()
            return balance.get(asset, {}).get('free', 0.0)
        except Exception as e:
            logger.error(f"Error fetching balance: {e}")
            return 0.0

    def get_total_equity(self, symbol="BTC/USDT"):
        """Calculate total equity in quote currency (e.g. USDT) based on free quote asset + (free base asset * current price)."""
        try:
            base_asset = symbol.split('/')[0]
            quote_asset = symbol.split('/')[1]

            quote_balance = self.get_balance(quote_asset)
            base_balance = self.get_balance(base_asset)

            if base_balance > 0:
                current_price = self.get_current_price(symbol)
                return quote_balance + (base_balance * current_price)
            else:
                return quote_balance

        except Exception as e:
            logger.error(f"Error calculating total equity: {e}")
            return self.get_balance(symbol.split('/')[1])

    def get_current_price(self, symbol):
        """Get the current ticker price."""
        try:
            ticker = self.exchange.fetch_ticker(symbol)
            return ticker['last']
        except Exception as e:
            logger.error(f"Error fetching ticker price for {symbol}: {e}")
            return None

    def create_market_order(self, symbol, side, amount):
        """Execute a market order."""
        try:
            logger.info(f"Executing MARKET {side} order for {amount} of {symbol}")
            order = self.exchange.create_market_order(symbol, side, amount)
            return order
        except Exception as e:
            logger.error(f"Failed to execute market order: {e}")
            return None

    def create_stop_loss_order(self, symbol, side, amount, stop_price):
        """Execute a stop loss order. Note: CCXT params format depends on the exchange."""
        try:
            logger.info(f"Placing STOP_LOSS {side} order for {amount} of {symbol} at {stop_price}")
            params = {'stopPrice': stop_price}
            # For simplicity, using create_order directly with type='stop_market' or similar based on exchange support
            order = self.exchange.create_order(symbol, 'stop_market', side, amount, params=params)
            return order
        except Exception as e:
            logger.error(f"Failed to execute stop loss order: {e}")
            return None

    def get_min_order_amount(self, symbol):
        """Get the minimum order amount for a symbol from exchange market filters."""
        try:
            market = self.exchange.market(symbol)
            return market.get('limits', {}).get('amount', {}).get('min', 0) or 0
        except Exception as e:
            logger.error(f"Error getting min order amount for {symbol}: {e}")
            return 0

    def get_amount_precision(self, symbol):
        """Get the amount precision (number of decimal places) for a symbol."""
        try:
            market = self.exchange.market(symbol)
            return market.get('precision', {}).get('amount', 5) or 5
        except Exception as e:
            logger.error(f"Error getting amount precision for {symbol}: {e}")
            return 5

