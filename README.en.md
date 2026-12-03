<h1 align="center">Trading BNB Bot</h1>

<p align="center">A Python prototype combining Binance market data via CCXT, quantitative strategy rules, model-assisted analysis, and a Streamlit monitoring dashboard.</p>

<p align="center">
  <a href="README.md"><img alt="Français" src="https://img.shields.io/badge/Documentation-Fran%C3%A7ais-3f4652?style=for-the-badge"></a>
  <a href="README.en.md"><img alt="English" src="https://img.shields.io/badge/Documentation-English-8d00d6?style=for-the-badge"></a>
  <a href="#license"><img alt="Apache 2.0 open-source license" src="https://img.shields.io/badge/Open%20source-Apache%202.0-2f6d54?style=for-the-badge"></a>
</p>

<p align="center">
  <a href="#architecture">Architecture</a> ·
  <a href="#local-setup">Setup</a> ·
  <a href="#run-in-the-test-environment">Run on testnet</a>
</p>

## Architecture

| File | Responsibility |
| --- | --- |
| `main.py` | Monitoring loop, position state, and orchestration |
| `exchange_api.py` | Exchange access via CCXT |
| `strategies.py`, `microstructure.py` | Indicators and quantitative criteria |
| `ai_agent.py`, `llm_wrapper.py` | Technical and fundamental analysis, risk assessment, and opinion orchestration |
| `dashboard.py` | Streamlit monitoring interface |
| `config.py`, `.env.example` | Settings and environment variables |

## Local setup

```bash
git clone https://github.com/4d3n4n/trdng-bot.git
cd trdng-bot
python -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
cp .env.example .env
```

On PowerShell, activate the environment using `.\.venv\Scripts\Activate.ps1` and create the local file using `Copy-Item .env.example .env`.

Before running the application, verify the exact value `BINANCE_ENV=testnet` in `.env`. Use test credentials for `BINANCE_TESTNET_API_KEY` and `BINANCE_TESTNET_SECRET_KEY`. Leave both production credential variables empty. `AI_API_KEY` configures the model provider. Keep `.env` and account data out of commits.

## Run in the test environment

Use two terminals with the same virtual environment and a testnet configuration. Start the monitoring loop and dashboard separately.

```bash
python main.py
```

```bash
streamlit run dashboard.py
```

The dashboard displays the active mode. The application may submit orders to the testnet. Treat `trade_state.json` as local runtime state. Review the files you intend to add to Git.

## Scope

This is a personal engineering prototype. Simulation results and testnet behavior do not establish profitability or reliability with real funds.

## License

This project is distributed under the open-source [Apache 2.0 license](LICENSE). Include a copy of the license when redistributing it. When distributing a derivative work, mark modified files and retain the applicable notices, including the credit to **Adenan Khachnane (4d3n4n)** recorded in [NOTICE](NOTICE).
