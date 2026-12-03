<h1 align="center">Trading BNB Bot</h1>

<p align="center">Prototype Python qui combine données de marché Binance via CCXT, stratégie quantitative, analyses assistées par modèle et suivi dans Streamlit.</p>

<p align="center">
  <a href="README.md"><img alt="Français" src="https://img.shields.io/badge/Documentation-Fran%C3%A7ais-8d00d6?style=for-the-badge"></a>
  <a href="README.en.md"><img alt="English" src="https://img.shields.io/badge/Documentation-English-3f4652?style=for-the-badge"></a>
  <a href="#licence"><img alt="Licence open source Apache 2.0" src="https://img.shields.io/badge/Open%20source-Apache%202.0-2f6d54?style=for-the-badge"></a>
</p>

<p align="center">
  <a href="#le-bot-en-un-coup-dœil">Vue d’ensemble</a> ·
  <a href="#comment-le-signal-est-calculé">Algorithmes</a> ·
  <a href="#ce-que-les-agents-ia-décident">Agents IA</a> ·
  <a href="#suivre-une-position">Positions</a> ·
  <a href="#configurer-les-api">Configurer les API</a>
</p>

## Le bot en un coup d’œil

Le nom du projet est **Trading BNB Bot**. La configuration publiée suit **BTC/USDT, ETH/USDT et SOL/USDT** sur Binance Spot par défaut. Le connecteur passe par CCXT et peut être adapté à d’autres exchanges. L’analyse technique utilise des bougies de **15 min** et de **1 h**. La boucle attend **5 min** entre deux passages et n’évalue une nouvelle entrée qu’une fois par bougie d’exécution clôturée.

```mermaid
flowchart TD
    accTitle: Du marché à la décision
    accDescr: La boucle vérifie les fonds, suit les positions ouvertes et évalue les entrées sur les nouvelles bougies clôturées.
    Start["Boucle Python"] --> Equity{"Seuil de perte atteint ?"}
    Equity -->|Oui| Halt["Arrêt de la boucle"]
    Equity -->|Non| Feed["CCXT · Bougies 15 min et 1 h · Prix courant"]
    Feed --> Position{"Position déjà suivie ?"}
    Position -->|Oui| Exit["Surveiller stop et objectif"]
    Position -->|Non| Rule["Évaluer la nouvelle bougie clôturée"]
    Rule -->|HOLD| Wait["Attendre le prochain passage"]
    Rule -->|Signal| Filter["Vérifier délai et solde, puis avis IA"]
    Filter -->|Refus| Wait
    Filter -->|Accord| Order["Calculer la quantité · Tenter un ordre au marché"]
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

| Fichier | Ce qu’on y trouve |
| --- | --- |
| [`main.py`](main.py) | Boucle, exécution, calcul de taille et suivi des positions |
| [`exchange_api.py`](exchange_api.py) | Bougies, prix, soldes et ordres via CCXT |
| [`strategies.py`](strategies.py) | Indicateurs, régimes de marché et règles d’entrée |
| [`microstructure.py`](microstructure.py) | Profil de volume, zones de rupture et réactions du prix |
| [`ai_agent.py`](ai_agent.py) et [`llm_wrapper.py`](llm_wrapper.py) | Validation en trois étapes et appel au fournisseur IA |
| [`dashboard.py`](dashboard.py) | Tableau Streamlit pour les bougies, les soldes et les journaux |
| [`config.py`](config.py) | Paires, résolutions, seuils et paramètres par paire |

## Comment le signal est calculé

### La règle spot par défaut

Imaginez deux bougies clôturées. Le bot compare la ligne **MACD** à sa ligne de signal sur les deux bougies. Un croisement à la hausse peut déclencher `BUY_LONG` si le prix de clôture dépasse aussi l’**EMA 50** et que le **RSI** est strictement inférieur à 55. Sinon, le résultat est `HOLD`.

| Données fictives | Bougie précédente | Dernière bougie clôturée |
| --- | ---: | ---: |
| MACD | −0,40 | −0,20 |
| Ligne de signal | −0,30 | −0,25 |
| Prix de clôture / EMA 50 | — | 100 / 98 |
| RSI | — | 48 |

Ici, le MACD passe d’en dessous à au-dessus de sa ligne de signal, le prix dépasse l’EMA 50 et 48 est inférieur à 55. Le bot produit un **candidat** `BUY_LONG`. Avec un RSI de 55, la même situation donne `HOLD`. Un candidat passe encore par les contrôles de la boucle avant un éventuel ordre.

### Les branches hors spot

Le mode hors spot détermine d’abord le régime sur la dernière bougie 1 h clôturée. Il faut un ADX supérieur à 20 et au moins deux indices dans le même sens parmi le prix par rapport à l’EMA 200, le Supertrend et l’EMA 50 par rapport à l’EMA 200.

```mermaid
flowchart TD
    accTitle: Les branches de la stratégie hors spot
    accDescr: Le régime une heure sélectionne un score haussier, baissier ou un score de retour vers la moyenne.
    Regime{"Régime sur 1 h"}
    Regime -->|Hausse| Bull["Score haussier ≥ 50 et filtres de tendance"]
    Regime -->|Baisse| Bear["Score baissier ≥ 50 et filtres de tendance"]
    Regime -->|Range| Range["Retour vers la moyenne · Score gagnant ≥ 30"]
    Bull -->|Conditions remplies| Long["BUY_LONG"]
    Bear -->|Conditions remplies| Short["SELL_SHORT"]
    Range -->|Meilleur score long| Long
    Range -->|Meilleur score short| Short
    Bull -->|Conditions non remplies| Hold["HOLD"]
    Bear -->|Conditions non remplies| Hold
    Range -->|Égalité ou seuil manqué| Hold
    classDef rule fill:#f2e7fb,stroke:#9b63b9,color:#36174c
    classDef result fill:#e5f5ee,stroke:#388269,color:#143e32
    class Regime,Bull,Bear,Range rule
    class Long,Short result
```

Les scores de tendance combinent quatre familles. Le prix, les EMA, le Supertrend et l’ADX donnent jusqu’à **30 points** de tendance. Le contexte de prix examine le **POC**, la zone de valeur et les *order blocks*. Le volet **volume et réaction** repère par exemple une bougie de fort volume qui clôture près de son haut ou un passage sous un support suivi d’un retour à proximité. Le **momentum** utilise le StochRSI, le RSI, le MACD et le CMF. En tendance, le volet 1 h doit atteindre au moins **13 points**. Le code examine ensuite le prix par rapport à l’EMA 50 d’exécution et le sens de cette moyenne sur les trois bougies précédentes, quand les valeurs sont disponibles. En range, le calcul compare des scores distincts pour les deux sens en utilisant aussi les bandes de Bollinger.

### Lire un profil de volume

Le code découpe la plage de prix en tranches et affecte le volume de chaque bougie à celle de son **prix de clôture**. Le **POC** est le centre de la tranche la plus volumineuse. La **zone de valeur** s’étend depuis ce POC vers la tranche voisine la plus volumineuse, jusqu’à atteindre au moins **70 %** du volume.

```mermaid
xychart-beta
    title "Exemple fictif · volume par tranche de prix"
    x-axis "Centre de la tranche" [96, 98, 100, 102, 104]
    y-axis "Volume cumulé" 0 --> 50
    bar [8, 27, 45, 15, 5]
```

Dans l’exemple, le POC est **100**. La tranche voisine centrée sur **98** ajoute 27 unités aux 45 du POC. Les deux tranches cumulent ainsi **72 %** du volume. Les *order blocks* utilisent une autre heuristique. Après le franchissement d’un sommet ou d’un creux récent, le code cherche la précédente bougie de sens opposé et garde sa zone tant que son invalidation n’est pas observée.

## Ce que les agents IA décident

```mermaid
sequenceDiagram
    participant B as Boucle Python
    participant T as Agent technique
    participant N as Agent actualités
    participant R as Agent risque
    B->>T: Signal et indicateurs récents
    T-->>B: Accord ou refus
    alt Accord technique
        B->>N: Signal et titres RSS récents
        N-->>B: Accord ou refus
        alt Accord des actualités
            B->>R: ATR et évaluations des agents
            R-->>B: Multiplicateurs ATR proposés
            Note over B,R: La boucle calcule les seuils avec la configuration par paire
        end
    end
```

- **Technique.** Le modèle reçoit le signal, les indicateurs récents et le détail du score haussier, même si ce score ne déclenche pas l’entrée spot. Le prompt dit « 5m » alors que la boucle lui transmet la résolution configurée, **15 min** par défaut.
- **Actualités.** L’agent lit jusqu’à cinq titres RSS de Cointelegraph. Sans titre disponible, il renvoie un avis neutre qui laisse passer le signal. Avec une clé configurée, une réponse vide ou un JSON illisible entraîne un refus technique ou actualités.
- **Risque.** L’agent propose des multiplicateurs ATR bornés. Dans la boucle publiée, les valeurs utilisées pour l’ordre viennent de `SYMBOL_PARAMS` pour la paire.
- **Sans clé IA.** Les validations technique et actualités laissent passer le signal quantitatif. Le testnet peut donc tout de même recevoir des ordres.

## Suivre une position

Le programme calcule la quantité à partir du solde disponible, du prix courant et de la force de tendance (**ADX**). La fraction du solde engagée varie entre **45 % et 90 %** avec la configuration publiée. Entre un ADX de 20 et de 25, la fraction augmente linéairement. Le calcul vérifie la quantité minimale de l’exchange et arrondit à sa précision.

À l’entrée d’une position longue, la boucle fixe deux seuils à partir de l’**ATR**, une mesure de l’amplitude des prix. Avec un prix fictif de **100**, un ATR de **2** et les coefficients de BTC (**3** pour le stop, **5** pour l’objectif), le stop calculé vaut **94** et l’objectif **110**.

```mermaid
xychart-beta
    title "Parcours fictif · prix suivi et seuils"
    x-axis "Passages de la boucle" [T0, T1, T2, T3, T4]
    y-axis "Prix illustratif" 90 --> 114
    line [100, 102, 98, 105, 110]
    line [94, 94, 94, 94, 94]
    line [110, 110, 110, 110, 110]
```

La ligne qui varie représente les prix observés. Les deux lignes horizontales représentent le stop et l’objectif. À T4, atteindre l’objectif déclenche une **tentative de vente au marché**. Après un stop, la paire passe en pause pendant **10 min** par défaut.

Les niveaux sont suivis par la boucle locale. Le seuil de sortie ne garantit donc pas le prix d’exécution. Le stop suiveur et le déplacement au prix d’entrée sont implémentés, avec des seuils configurés à `999` pour les rendre inactifs dans les conditions ordinaires. L’arrêt d’urgence s’appuie sur une baisse de **20 %** par rapport au solde total estimé **au démarrage du processus**. Il interrompt la boucle, sans envoyer d’ordre de liquidation.

## Configurer les API

```bash
git clone https://github.com/4d3n4n/trdng-bot.git
cd trdng-bot
python -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
cp .env.example .env
```

Sous PowerShell, utilisez `.\.venv\Scripts\Activate.ps1` et `Copy-Item .env.example .env`.

Dans votre fichier local `.env`, renseignez les clés du **testnet** de l’exchange. Pour activer les agents, ajoutez aussi votre clé **NVIDIA API** dans `AI_API_KEY`. Le modèle configuré est DeepSeek R1. [Catalogue NVIDIA](https://build.nvidia.com/deepseek-ai/deepseek-r1)

```dotenv
EXCHANGE_ID=binance
BINANCE_ENV=testnet
BINANCE_TESTNET_API_KEY=
BINANCE_TESTNET_SECRET_KEY=
AI_API_KEY=
```

Les valeurs vides sont à compléter localement. `.env` est ignoré par Git. Laissez les clés de production vides pour les essais.

| Pour changer… | Où intervenir |
| --- | --- |
| **Exchange** | Réglez `EXCHANGE_ID` sur l’identifiant CCXT voulu. Vérifiez le support du sandbox, les paires et résolutions disponibles, ainsi que l’authentification. Le code lit encore les variables `BINANCE_*` et transmet une clé et un secret. La boucle suppose des paires cotées en USDT. Un exchange qui demande une passphrase ou un autre format nécessite d’adapter [`exchange_api.py`](exchange_api.py). |
| **Paires suivies** | Mettez à jour `SYMBOLS` et `SYMBOL_PARAMS` ensemble dans [`config.py`](config.py). |
| **Fournisseur IA** | Adaptez l’URL, le modèle et les options de requête dans [`llm_wrapper.py`](llm_wrapper.py). Le client emploie une interface compatible OpenAI. La clé doit correspondre au fournisseur sélectionné. |

[Identifiants et fonctionnement du sandbox dans CCXT](https://github.com/ccxt/ccxt/wiki/Manual#exchange-structure)

## Avant de lancer un fork

1. Vérifiez `BINANCE_ENV=testnet` et utilisez des identifiants de test. Vérifiez aussi l’état de `trade_state.json`, car le bot recharge ce fichier au démarrage.
2. Lancez `python main.py` pour la boucle. Elle peut envoyer de vrais ordres **dans l’environnement de test**.
3. Le tableau de bord se lance avec `streamlit run dashboard.py`. Dans le code publié, il référence encore `Config.SYMBOL` alors que la configuration expose `Config.SYMBOLS`. Cette référence est à adapter pour l’ouvrir.

Les données des graphiques ci-dessus sont fictives. Elles illustrent le calcul du prototype et la différence entre un signal, un ordre et une exécution.

## Licence

Ce projet est distribué sous la licence open source [Apache 2.0](LICENSE). Joignez une copie de la licence lors de toute redistribution. Si vous redistribuez une version dérivée, signalez les fichiers modifiés et conservez les mentions applicables, dont le crédit à **Adenan Khachnane (4d3n4n)** indiqué dans [NOTICE](NOTICE).
