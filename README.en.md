<h1 align="center">Trading BNB Bot</h1>

<p align="center">A Python prototype combining Binance market data via CCXT, quantitative strategy rules, model-assisted analysis, and a Streamlit monitoring dashboard.</p>

<p align="center">
  <a href="README.md"><img alt="Français" src="https://img.shields.io/badge/Documentation-Fran%C3%A7ais-3f4652?style=for-the-badge"></a>
  <a href="README.en.md"><img alt="English" src="https://img.shields.io/badge/Documentation-English-8d00d6?style=for-the-badge"></a>
  <a href="#license"><img alt="Apache 2.0 open-source license" src="https://img.shields.io/badge/Open%20source-Apache%202.0-2f6d54?style=for-the-badge"></a>
</p>

<p align="center">
  <a href="#how-the-bot-works">Overview</a> ·
  <a href="#how-a-signal-is-calculated">Algorithms</a> ·
  <a href="#what-the-ai-agents-decide">AI agents</a> ·
  <a href="#tracking-a-position">Positions</a> ·
  <a href="#configuring-apis">Configure APIs</a>
</p>

## How the bot works

The project is called **Trading BNB Bot**. The published configuration follows **BTC/USDT, ETH/USDT, and SOL/USDT** on Binance Spot by default. It connects through CCXT, so the exchange adapter can be adapted to other exchanges. Technical analysis uses **15-minute** and **one-hour** candles. The loop waits **five minutes** between passes and evaluates an entry once per newly closed execution candle.

```mermaid
flowchart TD
    accTitle: From market data to a decision
    accDescr: The loop checks equity, monitors open positions, and evaluates entries on newly closed candles.
    Start["Python loop"] --> Equity{"Loss threshold reached?"}
    Equity -->|Yes| Halt["Stop the loop"]
    Equity -->|No| Feed["CCXT · 15 min and 1 h candles · Last price"]
    Feed --> Position{"Position already tracked?"}
    Position -->|Yes| Exit["Monitor the stop and target"]
    Position -->|No| Rule["Evaluate the newly closed candle"]
    Rule -->|HOLD| Wait["Wait for the next pass"]
    Rule -->|Signal| Filter["Check cooldown and balance, then AI review"]
    Filter -->|Rejected| Wait
    Filter -->|Accepted| Order["Size the trade · Attempt a market order"]
    Exit --> Wait
    Order --> Wait
    classDef data fill:#e7f0ff,stroke:#5482c7,color:#152b51
    classDef logic fill:#f2e7fb,stroke:#9b63b9,color:#36174c
    classDef action fill:#e5f5ee,stroke:#388269,color:#143e32
    classDef stop fill:#ffebe7,stroke:#bb6457,color:#601f17
    class Feed data
    class Equity,Position,Rule,Filter logic
    class Exit,Order action
    class Halt stop
```

| File | What it contains |
| --- | --- |
| [`main.py`](main.py) | Trading loop, order execution, position sizing, and monitoring |
| [`exchange_api.py`](exchange_api.py) | Candles, prices, balances, and orders through CCXT |
| [`strategies.py`](strategies.py) | Indicators, market regimes, and entry rules |
| [`microstructure.py`](microstructure.py) | Volume profile, break-of-structure zones, and price reactions |
| [`ai_agent.py`](ai_agent.py) and [`llm_wrapper.py`](llm_wrapper.py) | Three-stage review and the model provider adapter |
| [`dashboard.py`](dashboard.py) | Streamlit dashboard for candles, balances, and logs |
| [`config.py`](config.py) | Symbols, timeframes, thresholds, and per-pair settings |

## How a signal is calculated

### The default spot rule

Picture two closed candles. The bot compares the **MACD** to its signal line on both candles. An upward crossover can trigger `BUY_LONG` when the close is also above the **50-period EMA** and the **RSI** is strictly below 55. Otherwise, the result is `HOLD`.

| Fictional inputs | Previous candle | Last closed candle |
| --- | ---: | ---: |
| MACD | −0.40 | −0.20 |
| Signal line | −0.30 | −0.25 |
| Close / EMA 50 | — | 100 / 98 |
| RSI | — | 48 |

The MACD moves from below to above the signal line, the close is above its EMA, and 48 is below 55. The bot produces a `BUY_LONG` **candidate**. With an RSI of 55, the same setup produces `HOLD`. A candidate still passes through the loop’s checks before any order attempt.

### The non-spot branches

Outside spot mode, the bot first classifies the regime from the last closed one-hour candle. A trend requires ADX above 20 and at least two indicators pointing in the same direction among the price relative to the 200-period EMA, Supertrend, and the 50-period EMA relative to the 200-period EMA.

```mermaid
flowchart TD
    accTitle: Non-spot strategy branches
    accDescr: The one-hour regime selects a bullish, bearish, or mean-reversion score.
    Regime{"One-hour regime"}
    Regime -->|Uptrend| Bull["Bullish score ≥ 50 and trend filters"]
    Regime -->|Downtrend| Bear["Bearish score ≥ 50 and trend filters"]
    Regime -->|Range| Range["Mean reversion · Winning score ≥ 30"]
    Bull -->|Conditions pass| Long["BUY_LONG"]
    Bear -->|Conditions pass| Short["SELL_SHORT"]
    Range -->|Long score wins| Long
    Range -->|Short score wins| Short
    Bull -->|Conditions fail| Hold["HOLD"]
    Bear -->|Conditions fail| Hold
    Range -->|Tie or missed threshold| Hold
    classDef rule fill:#f2e7fb,stroke:#9b63b9,color:#36174c
    classDef result fill:#e5f5ee,stroke:#388269,color:#143e32
    class Regime,Bull,Bear,Range rule
    class Long,Short result
```

The trending scores combine four groups. Price, EMAs, Supertrend, and ADX contribute up to **30 trend points**. Price context looks at the **POC**, value area, and *order blocks*. **Volume and price reactions** include high-volume candles that close near their high or a move below support followed by a close back near it. **Momentum** uses StochRSI, RSI, MACD, and CMF. In trending markets, the one-hour trend component must reach at least **13 points**. When the data is available, the code checks the price against the execution timeframe’s 50-period EMA and the direction of that average over three candles. The range branch compares two scores for the two directions and also uses Bollinger Bands.

### Reading a volume profile

The code divides the price range into bins and assigns each candle’s volume to the bin containing its **closing price**. The **POC** is the center of the highest-volume bin. The **value area** expands from that bin toward whichever adjacent bin has more volume, until it covers at least **70%** of total volume.

```mermaid
xychart-beta
    title "Fictional example · volume by price bin"
    x-axis "Bin center" [96, 98, 100, 102, 104]
    y-axis "Accumulated volume" 0 --> 50
    bar [8, 27, 45, 15, 5]
```

In this example, the POC is **100**. The neighboring bin centered on **98** contributes another 27 units alongside the 45 at the POC. Together they account for **72%** of total volume. *Order blocks* use a different heuristic. Once price crosses a recent high or low, the code looks back for an opposite-direction candle and keeps its price range until the block is invalidated.

## What the AI agents decide

```mermaid
sequenceDiagram
    participant B as Python loop
    participant T as Technical agent
    participant N as News agent
    participant R as Risk agent
    B->>T: Signal and recent indicators
    T-->>B: Accept or reject
    alt Technical approval
        B->>N: Signal and recent RSS headlines
        N-->>B: Accept or reject
        alt News approval
            B->>R: ATR and agent assessments
            R-->>B: Proposed ATR multipliers
            Note over B,R: The loop sets thresholds using per-pair settings
        end
    end
```

- **Technical.** The model receives the signal, recent indicators, and the bullish score breakdown, even though that score does not trigger a spot entry. The prompt says “5m” while the loop sends the configured execution timeframe, **15 min** by default.
- **News.** The agent reads up to five Cointelegraph RSS headlines. With no available headlines, it returns a neutral approval. With a configured API key, an empty reply or unreadable JSON produces a technical or news rejection.
- **Risk.** The agent proposes bounded ATR multipliers. The published trading loop uses the values in `SYMBOL_PARAMS` for the relevant pair when setting order thresholds.
- **With no AI API key.** The technical and news gates approve the quantitative signal. The bot can still submit testnet orders.

## Tracking a position

The program calculates order quantity from the free balance, current price, and trend strength (**ADX**). With the published settings, the fraction of free balance allocated ranges from **45% to 90%**. The fraction scales linearly between an ADX of 20 and 25. The code checks the exchange’s minimum order amount and rounds to its precision.

On entry to a long position, the loop uses **ATR**, a measure of price range, to set two thresholds. With a fictional entry price of **100**, an ATR of **2**, and the BTC coefficients (**3** for the stop and **5** for the target), the stop is **94** and the target is **110**.

```mermaid
xychart-beta
    title "Fictional example · observed price and thresholds"
    x-axis "Loop passes" [T0, T1, T2, T3, T4]
    y-axis "Illustrative price" 90 --> 114
    line [100, 102, 98, 105, 110]
    line [94, 94, 94, 94, 94]
    line [110, 110, 110, 110, 110]
```

The changing line is the observed price. The two horizontal lines are the stop and the target. At T4, reaching the target triggers a **market sell attempt**. After a stop, the pair enters a **10-minute** cooldown by default.

The local loop monitors these levels, so they do not guarantee a fill at the threshold. Breakeven and trailing logic are present, with thresholds set to `999` to keep them inactive under ordinary conditions. The kill switch compares a **20%** drop with the estimated total equity **at process startup**. It stops the loop without sending liquidation orders.

## Configuring APIs

```bash
git clone https://github.com/4d3n4n/trdng-bot.git
cd trdng-bot
python -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
cp .env.example .env
```

On PowerShell, use `.\.venv\Scripts\Activate.ps1` and `Copy-Item .env.example .env`.

Fill in your exchange **testnet** credentials in your local `.env`. To enable the agents, also put your **NVIDIA API** key in `AI_API_KEY`. The configured model is DeepSeek R1. [NVIDIA model catalog](https://build.nvidia.com/deepseek-ai/deepseek-r1)

```dotenv
EXCHANGE_ID=binance
BINANCE_ENV=testnet
BINANCE_TESTNET_API_KEY=
BINANCE_TESTNET_SECRET_KEY=
AI_API_KEY=
```

Fill in the blank values locally. Git ignores `.env`. Leave production credentials blank during testing.

| To change… | Where to make the change |
| --- | --- |
| **Exchange** | Set `EXCHANGE_ID` to the desired CCXT exchange ID. Verify sandbox support, available pairs and timeframes, and the authentication requirements. The code still reads `BINANCE_*` environment variables and passes an API key and secret. The loop assumes USDT-quoted pairs. Exchanges requiring a passphrase or a different format need changes to [`exchange_api.py`](exchange_api.py). |
| **Trading pairs** | Update `SYMBOLS` and `SYMBOL_PARAMS` together in [`config.py`](config.py). |
| **AI provider** | Change the endpoint, model, and request options in [`llm_wrapper.py`](llm_wrapper.py). The client uses an OpenAI-compatible interface. Use a key issued by the selected provider. |

[Exchange IDs and sandbox behavior in CCXT](https://github.com/ccxt/ccxt/wiki/Manual#exchange-structure)

## Before running a fork

1. Verify `BINANCE_ENV=testnet` and use test credentials. Review your local `trade_state.json` before starting because the bot restores state from this file.
2. Run `python main.py` to start the loop. It can submit orders in the **test environment**.
3. The dashboard command is `streamlit run dashboard.py`. The published code still references `Config.SYMBOL` while the configuration exposes `Config.SYMBOLS`. Adapt this reference to open the dashboard.

The data in the charts above is fictional. It illustrates the prototype’s calculations and the difference between generating a signal, submitting an order, and getting a fill.

## License

This project is distributed under the open-source [Apache 2.0 license](LICENSE). Include a copy of the license when redistributing it. When distributing a derivative work, mark modified files and retain the applicable notices, including the credit to **Adenan Khachnane (4d3n4n)** recorded in [NOTICE](NOTICE).
