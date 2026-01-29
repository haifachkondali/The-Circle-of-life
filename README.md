# 🌍 The Circle of Life (PPC)

Simulation **multi-processus** d’un écosystème **prédateurs / proies**, réalisée en Python dans le cadre d’un projet de **Programmation Parallèle et Concurrente**.

Le projet met l’accent sur :
- les **IPC Unix**,
- la **synchronisation**,
- la **gestion correcte des processus indépendants**,
- la **robustesse face aux crashs**.

---

## 🧠 Architecture

### Processus
- **env.py** — *Processus central (autorité)*
  - Gère l’état global de l’écosystème
  - Compte populations, naissances et morts
  - Applique les règles (prédation, famine, reproduction)

- **predator.py / prey.py** — *Processus indépendants*
  - 1 individu = 1 processus Unix
  - Aucune relation parent/enfant
  - Décisions locales (manger, se reproduire, mourir)

- **display.py** — *Interface utilisateur*
  - Affichage temps réel
  - Sélection des scénarios
  - Envoi de commandes à `env` uniquement

---

## 🔗 Mécanismes IPC utilisés

- **Shared Memory SysV + Semaphore SysV**  
  → Lecture de l’état global (H, R, populations, herbe, vitesse)

- **Sockets TCP**  
  → Événements predator/prey → env (manger, mourir, se reproduire)

- **Message Queues SysV**  
  → Communication env ↔ display (état, commandes)

- **Signals Unix (SIGUSR1)**  
  → Activation/désactivation de la sécheresse

---
## ✅ Prérequis

- **Linux / WSL recommandé**
- **Python 3.10+**
- Dépendance : **sysv_ipc** (IPC SysV)

### Installation de `sysv_ipc`
```bash
python3 -m pip install --user sysv_ipc
# ou
pip install sysv_ipc

```
---

## ⚙️ Scénarios disponibles

Les scénarios sont définis dans `config.json`.

|    Scénario    |                  Objectif                      |
|----------------| -----------------------------------------------|
| **discovery**  | Découverte des mécaniques (lent, lisible)      |
| **equilibrium**| Cycles naturels prédateur/proie                |
| **abundance**  | Ressources abondantes, explosion démographique |
| **survival**   | Forte pression, famine, extinctions possibles  |
| **chaos**      | Stress test (performance et robustesse)        |

👉 Un scénario = un **comportement attendu**, pas une simple difficulté.

---

## 🔋 Énergie des individus

- L’énergie **initiale** est définie dans `predator.py` et `prey.py`
- Lors d’une **reproduction**, l’énergie du nouveau-né est transmise par le parent
- Le display **ne définit jamais l’énergie**

---

## 🧪 Tests

- **`test_strategy_5_scenarios.md`**  
  → stratégie de test détaillée pour les 5 scénarios


## ▶️ Lancement

```bash
python3 env.py
python3 display.py
```
