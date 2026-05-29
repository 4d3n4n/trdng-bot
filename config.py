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
    SYMBOLS = ["BTC/USDT", "ETH/USDT", "SOL/USDT"]
    TIMEFRAME = "15m"
    TRADE_ALLOCATION_PCT = 0.90  # Invest 90% of available balance per trade (10% buffer for fees & safety)
    MAX_DAILY_DRAWDOWN_PCT = 0.20  # 20% max daily drawdown (widened for small accounts)
    SPOT_MODE = True             # Spot Achat/Revente only (prevents shorting & range whipsaws)

    # Specific parameters per symbol (optimized via Grid Search)
    SYMBOL_PARAMS = {
        "BTC/USDT": {
            "SL_ATR": 3.0,
            "TP_ATR": 5.0,
            "COOLDOWN_SEC": 60 * 10,  # 10 min
        },
        "ETH/USDT": {
            "SL_ATR": 3.0,
            "TP_ATR": 6.0,
            "COOLDOWN_SEC": 60 * 10,  # 10 min
        },
        "SOL/USDT": {
            "SL_ATR": 4.0,
            "TP_ATR": 6.0,
            "COOLDOWN_SEC": 60 * 10,  # 10 min
        }
    }

    # Risk Management Defaults (ATR Multipliers)
    ATR_PERIOD = 14
    STOP_LOSS_ATR_MULTIPLIER = 3.0       # Fallback SL
    TAKE_PROFIT_ATR_MULTIPLIER = 5.0     # Fallback TP
    SL_MULTIPLIER_RANGE = (0.5, 3.0)   # Clamp range for AI-suggested SL multiplier
    TP_MULTIPLIER_RANGE = (1.0, 8.0)   # Extend TP range clamp up to 8.0 for flexibility

    # Cooldown after Stop-Loss hit (seconds)
    COOLDOWN_AFTER_SL_SEC = 60 * 10  # Fallback cooldown

    # Sleep time in seconds for the main loop
    LOOP_INTERVAL_SEC = 60 * 5  # 5 minutes

    # Advanced Institutional Strategy Config
    TREND_TIMEFRAME = "1h"
    VP_LOOKBACK = 100                  # Number of candles to compute Volume Profile
    VP_BINS = 30                       # Price bins for Volume Profile
    OB_LOOKBACK = 120                  # Candles back to search for Order Blocks
    OB_SWING_PERIOD = 5                # Sensitivity for swing high/low detection
    BREAKEVEN_ATR_TRIGGER = 999.0      # V3 optimized: OFF — breakeven moves SL too early, kills winners
    TRAILING_STOP_ATR_MULTIPLIER = 999.0 # V3 optimized: OFF — trailing chops out winners during normal retracements
    MIN_SCORE_THRESHOLD = 50           # Minimum quantitative score to seek AI validation (lowered from 70 for granular scoring)

