<h1 align="center">Trading BNB Bot</h1>

<p align="center">Prototype Python qui combine données de marché Binance via CCXT, stratégie quantitative, analyses assistées par modèle et suivi dans Streamlit.</p>

<p align="center">
  <a href="README.md"><img alt="Français" src="https://img.shields.io/badge/Documentation-Fran%C3%A7ais-8d00d6?style=for-the-badge"></a>
  <a href="README.en.md"><img alt="English" src="https://img.shields.io/badge/Documentation-English-3f4652?style=for-the-badge"></a>
  <a href="#licence"><img alt="Licence open source Apache 2.0" src="https://img.shields.io/badge/Open%20source-Apache%202.0-2f6d54?style=for-the-badge"></a>
</p>

<p align="center">
  <a href="#architecture">Architecture</a> ·
  <a href="#installation-locale">Installation</a> ·
  <a href="#exécuter-dans-lenvironnement-de-test">Exécution</a>
</p>

## Architecture

| Fichier | Responsabilité |
| --- | --- |
| `main.py` | Boucle de suivi, état des positions et orchestration |
| `exchange_api.py` | Accès à l’échange via CCXT |
| `strategies.py`, `microstructure.py` | Indicateurs et critères quantitatifs |
| `ai_agent.py`, `llm_wrapper.py` | Analyses technique et fondamentale, gestion du risque et orchestration des avis |
| `dashboard.py` | Interface Streamlit de suivi |
| `config.py`, `.env.example` | Paramètres et variables d’environnement |

## Installation locale

```bash
git clone https://github.com/4d3n4n/trdng-bot.git
cd trdng-bot
python -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
cp .env.example .env
```

Sous PowerShell, activez l’environnement avec `.\.venv\Scripts\Activate.ps1` et créez le fichier local avec `Copy-Item .env.example .env`.

Dans `.env`, vérifiez la valeur exacte `BINANCE_ENV=testnet` avant tout lancement. Renseignez uniquement les variables `BINANCE_TESTNET_API_KEY` et `BINANCE_TESTNET_SECRET_KEY` avec des clés de test. Laissez les deux variables de production vides. `AI_API_KEY` configure le fournisseur de modèles. Gardez `.env` et les données de compte hors des commits.

## Exécuter dans l’environnement de test

Dans deux terminaux avec le même environnement virtuel et le fichier `.env` configuré pour le testnet, lancez respectivement la boucle et le tableau de bord.

```bash
python main.py
```

```bash
streamlit run dashboard.py
```

Le tableau de bord indique le mode actif. Le programme peut soumettre des ordres au testnet. L’état enregistré dans `trade_state.json` est une donnée d’exécution locale. Vérifiez le contenu de vos changements avant d’ajouter des fichiers à Git.

## Périmètre

Projet personnel d’expérimentation. Les retours de simulation et le fonctionnement du testnet ne démontrent ni rentabilité ni fiabilité sur des fonds réels.

## Licence

Ce projet est distribué sous la licence open source [Apache 2.0](LICENSE). Joignez une copie de la licence lors de toute redistribution. Si vous redistribuez une version dérivée, signalez les fichiers modifiés et conservez les mentions applicables, dont le crédit à **Adenan Khachnane (4d3n4n)** indiqué dans [NOTICE](NOTICE).
