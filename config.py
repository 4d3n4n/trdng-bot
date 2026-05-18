import os
from dotenv import load_dotenv

load_dotenv()

class Config:
    # Exchange Configuration
    EXCHANGE_ID = os.getenv("EXCHANGE_ID", "binance")

    # Environment Check
    # Pour passer en réel, mets "prod" dans le .env
    BINANCE_ENV = os.getenv("BINANCE_ENV", "testnet").lower()
    TESTNET = True if BINANCE_ENV == "testnet" else False

    # Load the correct keys based on environment
    if TESTNET:
        API_KEY = os.getenv("BINANCE_TESTNET_API_KEY", "")
        API_SECRET = os.getenv("BINANCE_TESTNET_SECRET_KEY", "")
    else:
        API_KEY = os.getenv("BINANCE_PROD_API_KEY", "")
        API_SECRET = os.getenv("BINANCE_PROD_SECRET_KEY", "")

    # AI Configuration
    AI_API_KEY = os.getenv("AI_API_KEY", "")

    # Trading Configuration
    SYMBOL = "BTC/USDT"
    TIMEFRAME = "15m"
    TRADE_ALLOCATION_PCT = 0.99  # Invest 99% of available balance per trade (1% buffer for fees)
    MAX_DAILY_DRAWDOWN_PCT = 0.20  # 20% max daily drawdown (widened for small accounts)

    # Risk Management (ATR Multipliers)
    ATR_PERIOD = 14
    STOP_LOSS_ATR_MULTIPLIER = 1.5
    TAKE_PROFIT_ATR_MULTIPLIER = 3.0

    # Sleep time in seconds for the main loop
    LOOP_INTERVAL_SEC = 60 * 15 # 15 minutes
