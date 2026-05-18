import streamlit as st
import pandas as pd
import plotly.graph_objects as go
import os
import time
from config import Config
from exchange_api import ExchangeAPI

# Configure Page
st.set_page_config(page_title="Crypto Bot Dashboard", layout="wide")
st.title("🤖 Crypto Trading Bot Dashboard")

# Initialize API (Using a smaller scope for the dashboard)
@st.cache_resource
def get_api():
    return ExchangeAPI()

api = get_api()

st.sidebar.header("Configuration")
st.sidebar.write(f"**Exchange:** {Config.EXCHANGE_ID.upper()}")
st.sidebar.write(f"**Mode:** {'Testnet/Sandbox' if Config.TESTNET else 'LIVE'}")
st.sidebar.write(f"**Pair:** {Config.SYMBOL}")
st.sidebar.write(f"**Timeframe:** {Config.TIMEFRAME}")

# ---- Metrics Section ----
st.header("📊 Portfolio Metrics")
col1, col2, col3, col4 = st.columns(4)

base_asset = Config.SYMBOL.split('/')[0]
quote_asset = Config.SYMBOL.split('/')[1]

try:
    total_equity = api.get_total_equity(Config.SYMBOL)
    quote_balance = api.get_balance(quote_asset)
    base_balance = api.get_balance(base_asset)
    current_price = api.get_current_price(Config.SYMBOL)

    col1.metric("Total Equity", f"{total_equity:.2f} {quote_asset}")
    col2.metric("Available Liquidity", f"{quote_balance:.2f} {quote_asset}")
    col3.metric(f"Holdings ({base_asset})", f"{base_balance:.4f} {base_asset}")
    col4.metric(f"Current Price", f"{current_price:.2f} {quote_asset}")
except Exception as e:
    st.error(f"Failed to load metrics: {e}")

st.markdown("---")

# ---- Chart Section ----
st.header(f"📈 Market Data ({Config.SYMBOL})")
df = api.get_ohlcv(Config.SYMBOL, Config.TIMEFRAME, limit=100)

if df is not None and not df.empty:
    fig = go.Figure(data=[go.Candlestick(x=df['timestamp'],
                    open=df['open'],
                    high=df['high'],
                    low=df['low'],
                    close=df['close'])])

    fig.update_layout(
        title=f'{Config.SYMBOL} - {Config.TIMEFRAME}',
        yaxis_title=f'Price in {quote_asset}',
        xaxis_title='Time',
        template='plotly_dark'
    )
    st.plotly_chart(fig, use_container_width=True)
else:
    st.warning("Could not fetch market data from the exchange.")

st.markdown("---")

# ---- Logs Section ----
st.header("📝 Recent Bot Activities")

log_file_path = "trading_bot.log"
if os.path.exists(log_file_path):
    with open(log_file_path, "r") as f:
        # Read the last 20 lines
        lines = f.readlines()
        recent_logs = lines[-20:]
        recent_logs.reverse()  # Newest first

        log_text = "".join(recent_logs)
        st.code(log_text, language="log")
else:
    st.info("Log file not found. Ensure the bot is running (`python main.py`).")

# Auto-refresh
st_autorefresh = st.sidebar.checkbox("Auto-refresh (30s)", value=True)
if st_autorefresh:
    time.sleep(30)
    st.rerun()
