# The Circle of Life (PPC)

Simulation multi-processus d’un écosystème prédateurs / proies, réalisée en Python dans le cadre d’un projet du **Programmation Parallèle et Concurrente**.

Le projet met l’accent sur :
- les **IPC Unix**,
- la **synchronisation**,
- la **gestion correcte des processus indépendants**,
- la **robustesse face aux crashs**.

---

## Architecture

### Fichiers principaux
- **env.py**  
  Cœur de la simulation. Gère l’état global (populations, herbe, climat), le temps (ticks)
  et l’arbitrage des interactions.

- **predator.py / prey.py**  
  Chaque exécution correspond à **un individu** représenté par un processus Unix autonome.
  Les individus prennent leurs décisions localement et communiquent avec `env`.

- **display.py**  
  Interface utilisateur en ligne de commande permettant de :
  - choisir un scénario,
  - observer l’état global,
  - interagir dynamiquement avec la simulation.

- **config.json**  
  Contient les paramètres globaux et les scénarios prédéfinis.

- **spawn_detached.py**  
  Utilitaire permettant de créer de nouveaux processus individus **sans relation parent–enfant**.

- **tests/test_strategy_5_scenarios.md**  
  Décrit en détail la logique, les objectifs et le comportement attendu des scénarios.


---
## Prérequis

- **Linux / WSL recommandé**
- **Python 3.10+**
- Dépendance : **sysv_ipc** (IPC SysV)

### Installation de `sysv_ipc`
```bash
python3 -m pip install --user sysv_ipc
# ou
pip install sysv_ipc

```

## Lancement et utilisation

```bash
python3 env.py
python3 display.py
```

La simulation s’exécute à l’aide de deux terminaux distincts positionnés dans le
répertoire du projet.

Terminal 1 — Environnement
python3 env.py


Le processus env initialise les ressources IPC (mémoire partagée, sémaphores, files de messages)
et attend les connexions.

Terminal 2 — Interface utilisateur
python3 display.py


L’interface attend que l’environnement soit prêt, puis propose la sélection d’un scénario.

## Scénarios disponibles

Au démarrage, l’utilisateur peut choisir un scénario prédéfini :

Les scénarios disponibles sont :

- discovery
- equilibrium
- abundance
- survival
- chaos

Chaque scénario correspond à une configuration différente (populations initiales, croissance de
l’herbe, vitesse, pression écologique).

La description détaillée des scénarios et de leurs objectifs est disponible dans : tests/test_scenarios.md

## Commandes utilisateur (en cours d’exécution)

Pendant la simulation, l’utilisateur peut interagir dynamiquement via le clavier :

- p : ajouter un prédateur

- o : ajouter une proie

- d : activer / désactiver la sécheresse

- + / - : accélérer / ralentir la simulation

- h / j : augmenter / diminuer le seuil de faim H

- r / f : augmenter / diminuer le seuil de reproduction R

- q : arrêter proprement la simulation

L’arrêt termine les processus individus et libère correctement les ressources IPC.