# Crypto Trading Bot — Dual AI & Quantitative

Ce projet est un bot de trading crypto **Long-Only** entièrement automatisé.

Il est conçu pour faire croître un portefeuille de manière agressive via l’effet cumulé, ou **Compound Interest**, tout en étant sécurisé par une double validation basée sur l’Intelligence Artificielle.

---

## 🚀 Fonctionnalités principales

### 1. Stratégie quantitative — 5 minutes

Le bot scanne le marché toutes les 5 minutes.

Il utilise plusieurs indicateurs techniques pour générer des signaux d’achat :

- **MACD** : détection du momentum.
- **RSI** : détection des zones de surachat ou de survente.
- **Bandes de Bollinger** : stratégie de mean reversion.
- **ATR** : mesure de la volatilité pour ajuster les niveaux de risque.

---

### 2. Double validation par Intelligence Artificielle — DeepSeek

Le bot utilise deux agents IA pour valider les opportunités avant d’acheter.

#### Agent technique

Cet agent vérifie que le signal mathématique est solide en tenant compte du contexte de marché :

- Volume.
- Volatilité.
- Tendance générale.
- Cohérence du signal technique.

#### Agent fondamental — News

Cet agent scrape les gros titres d’actualité crypto via le flux RSS de CoinTelegraph.

S’il détecte une nouvelle potentiellement catastrophique, comme :

- Hack majeur.
- Régulation défavorable.
- Crash de marché.
- Faille de sécurité.
- FUD massif.

Alors il annule l’achat afin de protéger les fonds.

---

### 3. Gestion des risques — Effet cumulé sécurisé

Le bot applique une gestion du risque automatisée.

#### Allocation

Le bot investit **99 % du solde disponible** à chaque trade afin de maximiser l’effet boule de neige.

#### Stop-Loss dynamique

Le stop-loss est défini virtuellement au moment de l’achat en fonction de la volatilité mesurée par l’ATR.

Si ce niveau est atteint, le bot vend immédiatement à perte afin de limiter les dégâts.

#### Take-Profit dynamique

Le take-profit est également calculé à partir de l’ATR afin d’adapter l’objectif de gain à la volatilité du marché.

#### Kill Switch

Si la valeur totale du compte, c’est-à-dire :

- les fonds disponibles,
- plus la crypto détenue,

chute de **20 %**, le bot se met automatiquement à l’arrêt d’urgence.

---

### 4. Tableau de bord en temps réel

Une interface web construite avec **Streamlit** permet de visualiser :

- le capital total,
- les balances disponibles,
- les cryptos détenues,
- le graphique des prix en direct,
- les logs du bot,
- l’état actuel du système.

---

## 🛠 Architecture du projet

```text
trbnb-bot/
├── config.py
├── exchange_api.py
├── strategies.py
├── llm_wrapper.py
├── ai_agent.py
├── main.py
├── dashboard.py
├── requirements.txt
├── .env.example
└── README.md
```

### Description des fichiers

| Fichier | Description |
|---|---|
| `config.py` | Gestion de la configuration : environnement Testnet ou Production, paramètres de risque, paires de trading. |
| `exchange_api.py` | Interface avec Binance via CCXT. |
| `strategies.py` | Implémentation des stratégies quantitatives : RSI, MACD, Bandes de Bollinger, ATR via `pandas-ta`. |
| `llm_wrapper.py` | Connecteur à l’API LLM, notamment DeepSeek via Nvidia. |
| `ai_agent.py` | Gestion des requêtes IA pour les validations technique et fondamentale. |
| `main.py` | Boucle principale du bot, aussi appelée le cerveau. |
| `dashboard.py` | Interface web Streamlit pour surveiller le bot. |

---

## 💻 Installation

### 1. Cloner le repository

```bash
git clone https://github.com/4d3n4n/trbnb-bot.git
cd trbnb-bot
```

### 2. Créer un environnement virtuel

Un environnement virtuel permet d’installer les dépendances du bot sans modifier l’environnement Python global de ton ordinateur.

```bash
python -m venv venv
```

Active ensuite l’environnement virtuel.

#### Sur Windows

```bash
venv\Scripts\activate
```

#### Sur macOS / Linux

```bash
source venv/bin/activate
```

Tu sauras que l’environnement est activé si tu vois apparaître `(venv)` au début de ta ligne de commande.

---

### 3. Installer les dépendances

```bash
pip install -r requirements.txt
```

---

### 4. Configurer les clés API

Copie le fichier `.env.example` puis renomme-le en `.env`.

```bash
cp .env.example .env
```

Remplis ensuite le fichier `.env` avec tes clés API :

- API Binance Testnet.
- API Binance Production, si tu veux utiliser le mode réel.
- API DeepSeek / Nvidia.

Pour les premiers tests, vérifie que la ligne suivante est bien présente :

```env
BINANCE_ENV=testnet
```

---

## 🟢 Utilisation

Le bot est configuré pour démarrer en mode **Testnet** par défaut.

Ce mode utilise de l’argent fictif Binance. Il est recommandé pour tester le bon fonctionnement du bot avant toute utilisation en production.

---

### Lancer le cerveau du bot

Dans un terminal, à la racine du projet, lance :

```bash
python main.py
```

Ce terminal affichera les logs d’activité du bot :

- connexion à l’exchange,
- analyse des prix,
- détection des signaux,
- validation IA,
- exécution ou annulation des trades.

> Ne ferme pas ce terminal.
> Si tu le fermes, le bot s’arrête.

---

### Lancer le tableau de bord Streamlit

Ouvre une deuxième fenêtre de terminal, puis retourne dans le dossier du projet.

```bash
cd chemin/vers/ton/dossier/trbnb-bot
```

Active à nouveau l’environnement virtuel.

#### Sur Windows

```bash
venv\Scripts\activate
```

#### Sur macOS / Linux

```bash
source venv/bin/activate
```

Lance ensuite le dashboard :

```bash
streamlit run dashboard.py
```

Le tableau de bord sera accessible dans ton navigateur à l’adresse suivante :

```text
http://localhost:8501
```

Si la page ne s’ouvre pas automatiquement, clique sur le lien affiché dans le terminal.

---

## 🔴 Passer en mode réel — Production

Lorsque tu es prêt à utiliser de vrais fonds :

1. Ouvre le fichier `.env`.
2. Remplace la ligne suivante :

```env
BINANCE_ENV=testnet
```

par :

```env
BINANCE_ENV=prod
```

3. Ajoute tes vraies clés API Binance dans les champs Production.
4. Relance le bot :

```bash
python main.py
```

---

## ⚠️ Avertissement important

Ce bot utilise une stratégie agressive avec une allocation de **99 % du solde disponible** à chaque trade.

Même avec un stop-loss, un take-profit, une double validation IA et un kill switch, le trading crypto comporte des risques élevés.

Utilise toujours le mode **Testnet** avant de passer en Production.

Ne trade jamais avec de l’argent que tu ne peux pas te permettre de perdre.

---

## 🧪 Guide de démarrage rapide en local

### Étape 1 — Vérifier Python

Assure-toi d’avoir Python installé sur ton ordinateur, idéalement en version **3.9 ou plus récente**.

Dans ton terminal, tape :

```bash
python --version
```

---

### Étape 2 — Aller dans le dossier du projet

```bash
cd chemin/vers/ton/dossier/trbnb-bot
```

---

### Étape 3 — Créer un environnement virtuel

```bash
python -m venv venv
```

---

### Étape 4 — Activer l’environnement virtuel

#### Sur Windows

```bash
venv\Scripts\activate
```

#### Sur macOS / Linux

```bash
source venv/bin/activate
```

---

### Étape 5 — Installer les dépendances

```bash
pip install -r requirements.txt
```

---

### Étape 6 — Configurer `.env`

Assure-toi d’avoir créé le fichier `.env` à la racine du projet, à côté de `main.py`.

Vérifie notamment :

```env
BINANCE_ENV=testnet
```

Puis ajoute tes clés :

```env
BINANCE_TESTNET_API_KEY=...
BINANCE_TESTNET_API_SECRET=...

NVIDIA_API_KEY=...
```

---

### Étape 7 — Lancer le bot

```bash
python main.py
```

Garde ce terminal ouvert pendant toute la durée d’exécution du bot.

---

### Étape 8 — Lancer le dashboard

Ouvre un nouveau terminal, puis tape :

```bash
cd chemin/vers/ton/dossier/trbnb-bot
```

Active l’environnement virtuel :

#### Sur Windows

```bash
venv\Scripts\activate
```

#### Sur macOS / Linux

```bash
source venv/bin/activate
```

Lance Streamlit :

```bash
streamlit run dashboard.py
```

Puis ouvre :

```text
http://localhost:8501
```

---

## 📌 Résumé des commandes utiles

```bash
# Cloner le projet
git clone https://github.com/4d3n4n/trbnb-bot.git

# Entrer dans le dossier
cd trbnb-bot

# Créer l'environnement virtuel
python -m venv venv

# Activer l'environnement virtuel sur Windows
venv\Scripts\activate

# Activer l'environnement virtuel sur macOS / Linux
source venv/bin/activate

# Installer les dépendances
pip install -r requirements.txt

# Copier le fichier d'environnement
cp .env.example .env

# Lancer le bot
python main.py

# Lancer le dashboard
streamlit run dashboard.py
```

---

## 📄 Licence

À compléter.

---

## Auteur

Projet développé par [4d3n4n](https://github.com/4d3n4n).
