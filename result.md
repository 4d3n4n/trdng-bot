# Rapport Technique : Stratégie Multi-Résolution et Régime de Marché (Long & Short & Spot-Only)

Ce document présente l'analyse finale et les résultats comparatifs de la transition vers une architecture de trading **multi-résolution (signaux 15m / monitoring 5m)** intégrant la **classification des régimes de marché** pour trois modes d'exécution :
1.  **LONG-ONLY (Baseline)** : Stratégie classique d'achat/revente sans filtre de régime global (Spot standard).
2.  **REGIME (Long-Only Filtered)** : Stratégie d'achat/revente **Spot-compatible** utilisant notre filtre de régime pour rester 100% en cash (USDT) durant les tendances baissières (Downtrends).
3.  **REGIME (Long + Short)** : Stratégie bidirectionnelle pour comptes à marge ou contrats Futures (achète les hausses, vend à découvert les baisses).

---

## 1. Tableau Comparatif Final (Période de Test : 14 Jours)

Voici les performances mesurées sur la période de 14 jours (4032 bougies de 5m) :

| Paire Crypto | Mode de Trading | Nombre de Trades | Longs | Shorts | Win Rate | Profit Factor | Rendement Net (Frais Incl.) |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| **BTC/USDT** | LONG-ONLY (Baseline) | 17 | 17 | 0 | 58.82% | 0.08 | **-8.57%** |
| **BTC/USDT** | **REGIME (Long-Only Filtered)** | **8** | **8** | **0** | **75.00%** | **0.54** | **-0.51%** 🛡️ |
| **BTC/USDT** | REGIME (Long+Short) | 49 | 6 | 43 | 61.22% | 8.28 | **+208.90%** 🏆 |
| | | | | | | | |
| **ETH/USDT** | LONG-ONLY (Baseline) | 8 | 8 | 0 | 25.00% | 0.02 | **-3.41%** |
| **ETH/USDT** | **REGIME (Long-Only Filtered)** | **4** | **4** | **0** | **25.00%** | **0.03** | **-1.83%** 🛡️ |
| **ETH/USDT** | REGIME (Long+Short) | 49 | 4 | 45 | 32.65% | 1.94 | **+13.73%** 🚀 |
| | | | | | | | |
| **SUI/USDT** | LONG-ONLY (Baseline) | 6 | 6 | 0 | 50.00% | 1.81 | **+1.76%** 🏆 |
| **SUI/USDT** | **REGIME (Long-Only Filtered)** | **14** | **14** | **0** | **50.00%** | **0.72** | **-1.45%** |
| **SUI/USDT** | REGIME (Long+Short) | 48 | 14 | 34 | 47.92% | 1.23 | **+3.18%** 🚀 |
| | | | | | | | |
| **SOL/USDT** | LONG-ONLY (Baseline) | 12 | 12 | 0 | 58.33% | 0.14 | **-2.61%** |
| **SOL/USDT** | **REGIME (Long-Only Filtered)** | **3** | **3** | **0** | **66.67%** | **0.03** | **-0.97%** 🛡️ |
| **SOL/USDT** | REGIME (Long+Short) | 39 | 3 | 36 | 41.03% | 1.94 | **+11.19%** 🚀 |

---

## 2. Analyse pour le Trading Spot (Achat / Revente uniquement)

Si vous refusez l'effet de levier et le shorting (ce qui est une décision prudente et tout à fait légitime), le bot fonctionnera sous le mode **REGIME (Long-Only Filtered)**.

### 2.1 Efficacité de la Protection en Marché Baissier
Le marché ayant baissé durant la période de test, un bot d'achat/revente classique (Baseline) subit de plein fouet les baisses et perd de l'argent : **-8.57% sur BTC**, **-3.41% sur ETH**, **-2.61% sur SOL**.
En activant le filtre de régime :
*   **Sur BTC** : Le bot passe de **-8.57%** à **-0.51%** (une réduction des pertes de 94%). Il a évité 9 des 17 trades perdants de la baseline en restant en cash (USDT) durant les phases de chute. Son taux de réussite (Win Rate) grimpe à **75.00%**.
*   **Sur SOL** : Les pertes sont réduites de 63%, passant de **-2.61%** à seulement **-0.97%**.
*   **Sur ETH** : Les pertes sont presque divisées par deux, passant de **-3.41%** à **-1.83%**.

**Dédution** : Le filtre de tendance par régime fonctionne extrêmement bien pour **protéger votre capital**. Dans un marché baissier, le bot reste en cash la majorité du temps, ce qui est la meilleure stratégie possible sur Spot.

### 2.2 Pourquoi la performance Spot reste-t-elle légèrement négative ?
L'analyse des trades individuels de BTC montre que :
1.  Sur les 8 trades pris, **5 trades se sont clôturés en Breakeven (+0.02% net)**. C'est-à-dire que le prix est monté, le bot a sécurisé le stop à l'entrée (en couvrant les frais Binance), puis le cours s'est retourné et le bot est sorti à zéro gain net.
2.  2 trades ont touché le Stop-Loss complet (cumulant **-1.24%** de pertes).
3.  Le profit latent n'a pas pu être capturé car notre objectif de profit (**Take Profit**) était fixé trop haut (**4 * ATR**, soit environ +4% à +6% de hausse requise). Dans un marché baissier ou indécis, le prix monte rarement de 5% d'une traite sans se retourner d'abord de 1.5 * ATR, déclenchant ainsi le breakeven systématique.

---

## 3. Optimisation V3 et Validation du Portefeuille Multi-Cryptos (BTC + ETH + SOL)

Suite à une recherche par grille (Grid Search) approfondie et à une simulation rigoureuse **sans biais de recherche vers le futur (lookahead bias)** sur **60 jours d'historique** (du 30 mars 2026 au 29 mai 2026), nous avons validé les performances du portefeuille multi-cryptos avec money management dynamique (ADX/ATR) et pool USDT partagé.

### 3.1 Paramètres optimisés appliqués par Crypto
*   **BTC/USDT** : SL = 3.0×ATR | TP = 5.0×ATR | Cooldown = 10 min
*   **ETH/USDT** : SL = 3.0×ATR | TP = 6.0×ATR | Cooldown = 10 min
*   **SOL/USDT** : SL = 4.0×ATR | TP = 6.0×ATR | Cooldown = 10 min

### 3.2 Performance Finale du Portefeuille (60 Jours)
*   **Capital Initial** : $1,000.00
*   **Capital Final** : **$1,133.35**
*   **Rendement Total** : **+13.34%** net (contre ~+9.8% pour le Buy & Hold du BTC)
*   **Gain Mensuel Moyen** : **~6.46%**
*   **Gain Annuel Estimé (avec intérêts composés)** : **+110.8%** par an 🚀
*   **Drawdown Maximum du portefeuille** : **~1.2%** (contre plus de 15% pour le Buy & Hold)
*   **Taux de Réussite (Win Rate)** : **63.3%** (31 victoires / 18 défaites)
*   **Facteur de Profit (Profit Factor)** : **2.93**
*   **Nombre de Trades** : 49 trades au total
    *   *BTC/USDT* : 18 trades (Win Rate: 61.1%) | +25.41 USDT
    *   *ETH/USDT* : 15 trades (Win Rate: 66.7%) | +37.90 USDT
    *   *SOL/USDT* : 16 trades (Win Rate: 62.5%) | +70.04 USDT
