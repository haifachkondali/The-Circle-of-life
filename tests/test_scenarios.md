#  STRATÉGIE DE TEST - 5 SCÉNARIOS 


##  LES 5 SCÉNARIOS SÉLECTIONNÉS

### DISCOVERY (Découverte)
```
🦊 2 predators | 🦌 12 preys | 🌱 7/tick | ⏱️ 1.0s
```

**Pourquoi ce scénario ?**
- Peu d'individus → facile à suivre visuellement
- Lent → on voit chaque action
- Grass abondant → pas de stress
- **Premier contact** avec le système

**Ce qu'on teste :**
- Mécanismes de base (manger, reproduire, mourir)
- États active/passive
- Comportement individuel
- Interface utilisateur

**Cas d'usage :**
- **Apprentissage** : Comprendre les règles
- **Debug** : Observer chaque individu
- **Validation** : Vérifier que les mécaniques fonctionnent

---

### EQUILIBRIUM (Équilibre)
```
🦊 5 predators | 🦌 20 preys | 🌱 4/tick | ⏱️ 0.5s
```

**Pourquoi ce scénario ?**
- Ratio réaliste prédateur/proie (1:4)
- Grass suffisant mais pas excessif
- **Cycles naturels** apparaissent
- Configuration par défaut (standard)

**Ce qu'on teste :**
- Oscillations prédateur-proie (Lotka-Volterra)
- Stabilité long terme (50+ ticks)
- Impact de la sécheresse (press 'd')
- Ajustement des paramètres H/R

**Cas d'usage :**
- **Éducation** : Montrer les cycles écologiques
- **Validation scientifique** : Comportement réaliste
- **Démo** : Scénario de référence pour présentation

**Résultat attendu :**
```
TICK   Predators   Preys
  0        5         20
 10        6         18    ← Predators mangent
 20        7         14
 30        5         16    ← Preys se reproduisent
 40        6         19
 50        7         17    ← Cycle recommence
```
---

### ABUNDANCE (Abondance)
```
🦊 3 predators | 🦌 25 preys | 🌱 10/tick | ⏱️ 0.4s
```

**Pourquoi ce scénario ?**
- Ressources illimitées
- Peu de predators → preys dominent
- **Test de croissance exponentielle**
- Edge case : saturation

**Ce qu'on teste :**
- Explosion démographique
- Gestion de beaucoup de naissances
- Épuisement des ressources (grass → 0)
- Comportement avec 50+ individus

**Cas d'usage :**
- **Test de charge** : Beaucoup d'individus
- **Observation** : Croissance vs limites
- **Expérimentation** : "Que se passe-t-il si...?"

**Scénario type :**
```
TICK 0-10  : Preys se reproduisent massivement (20→35→50)
TICK 10-20 : Grass épuisé (50→20→5→0)
TICK 20-30 : Preys meurent de faim (50→30→15)
TICK 30+   : Stabilisation ou extinction
```

**Expérience à faire :**
1. Laisser tourner 20 ticks
2. Ajouter 10 preys ('o' x10) quand grass=0
3. Observer le crash massif

---

### SURVIVAL (Survie)
```
🦊 10 predators | 🦌 18 preys | 🌱 2/tick | ⏱️ 0.6s
```

**Pourquoi ce scénario ?**
- Beaucoup de predators (ratio 1:1.8)
- Grass minimal → famine
- **Test de compétition intense**
- Edge case opposé à abundance

**Ce qu'on teste :**
- Morts par famine (energy < 0)
- Pression de chasse élevée
- Risque d'extinction
- Comptage correct des morts (bug fix)

**Cas d'usage :**
- **Validation** : Mécanismes de mort
- **Challenge** : Sauver l'écosystème
- **Étude** : Limites de viabilité

**Scénario type :**
```
TICK 0-5   : Grass insuffisant, preys affamés
TICK 5-10  : Predators chassent intensément
TICK 10-15 : Preys proches de l'extinction (18→8→3)
TICK 15+   : Predators meurent de faim (10→5→2)
```

**Expérience à faire :**
1. Observer jusqu'à prey < 5
2. Ajouter 10 preys manuellement ('o')
3. Vérifier que l'écosystème se stabilise


---

### CHAOS (Chaos)
```
🦊 20 predators | 🦌 50 preys | 🌱 3/tick | ⏱️ 0.2s
```

**Pourquoi ce scénario ?**
- **Stress test maximum**
- 70 individus simultanés
- Ultra-rapide (5 ticks/seconde)
- Test de robustesse

**Ce qu'on teste :**
- Performance avec beaucoup de processus
- Thread safety (race conditions)
- Gestion de la mémoire
- Arrêt propre (pas de zombies)
- UI responsive sous charge

**Cas d'usage :**
- **Test de robustesse** : Pas de crash
- **Performance** : Gère-t-on 70 processus ?
- **Debug** : Détection de deadlocks
- **Démonstration** : "Regardez, ça tient !"

**Checklist de validation :**
```bash
✓ Pas de crash pendant 30 secondes
✓ Stats s'affichent sans lag
✓ Commandes répondent (p, o, d, q)
✓ Arrêt propre (q) en < 3 secondes
✓ Pas de processus zombies : ps aux | grep python
✓ Pas de fuite mémoire : top -p $(pgrep env.py)
```

---

## PROTOCOLE DE TEST DÉTAILLÉ

### Test 1 : DISCOVERY (5 minutes)

**Objectif** : Valider les mécaniques individuelles

**Étapes :**
```bash
1. Lancer : python3 env.py && python3 display.py
2. Choisir : discovery
3. Observer pendant 10 ticks
4. Vérifier :
   ✓ Les preys deviennent "active" quand energy < H
   ✓ Les predators chassent les preys actifs
   ✓ Les individus se reproduisent quand energy > R
   ✓ Les morts sont comptées correctement
5. Tester commandes :
   - 'p' : Ajouter 1 predator
   - 'o' : Ajouter 1 prey
   - 'd' : Activer drought
   - 'h/j' : Ajuster H
6. Arrêter proprement : 'q'
```

**Critères de succès :**
- [ ] Pas de crash
- [ ] Comportement visible et compréhensible
- [ ] Commandes répondent
- [ ] Arrêt propre

---

### Test 2 : EQUILIBRIUM (5 minutes)

**Objectif** : Valider les cycles écologiques

**Étapes :**
```bash
1. Lancer et choisir : equilibrium
2. Laisser tourner 50 ticks (25 secondes)
3. Noter les populations toutes les 10 ticks
4. Vérifier oscillations :
   TICK  Pred  Prey
   0     5     20
   10    6     17   ← Pred mange
   20    7     14   ← Pred augmente
   30    5     18   ← Prey récupère
   40    6     20   ← Cycle
5. Activer drought ('d') au TICK 25
6. Observer nouvelle stabilisation
```

**Critères de succès :**
- [ ] Oscillations visibles
- [ ] Pas d'extinction sur 50 ticks
- [ ] Drought impacte l'équilibre
- [ ] Populations restent > 0

---

### Test 3 : ABUNDANCE (5 minutes)

**Objectif** : Tester la saturation

**Étapes :**
```bash
1. Lancer et choisir : abundance
2. Observer l'explosion démographique (20→40→60 preys)
3. Noter quand grass → 0
4. Vérifier le crash (60→30→10 preys)
5. Ajouter 10 preys quand grass=0 :
   Taper 'o' 10 fois rapidement
6. Observer le crash accéléré
```

**Critères de succès :**
- [ ] Boom puis bust visible
- [ ] Grass atteint 0
- [ ] Système ne crash pas avec 60+ individus
- [ ] Ajout manuel de preys fonctionne

---

### Test 4 : SURVIVAL (5 minutes)

**Objectif** : Valider la gestion de la mort

**Étapes :**
```bash
1. Lancer et choisir : survival
2. Observer la compétition intense
3. Noter deaths toutes les 5 secondes
4. **CRITIQUE** : Vérifier que deaths n'est PAS doublé :
   Si 3 preys meurent → deaths = 3 (pas 6)
5. Sauver l'écosystème :
   Quand preys < 5, ajouter 10 preys ('o' x10)
6. Vérifier la récupération
```

**Critères de succès :**
- [ ] Deaths comptées correctement (pas × 2)
- [ ] Extinction peut arriver
- [ ] Ajout manuel sauve l'écosystème
- [ ] Pas de valeurs négatives

---

### Test 5 : CHAOS (5 minutes)

**Objectif** : Stress test complet

**Étapes :**
```bash
1. Lancer et choisir : chaos
2. Laisser tourner 30 secondes
3. Pendant l'exécution :
   - Taper '+' plusieurs fois (accélérer)
   - Taper 'd' (drought)
   - Taper 'p' 5 fois (ajouter predators)
4. Arrêter avec 'q'
5. Vérifier pas de zombies :
   ps aux | grep python
   (ne devrait rien retourner)
```

**Critères de succès :**
- [ ] Pas de crash sur 30 secondes
- [ ] UI reste responsive
- [ ] Commandes répondent
- [ ] Arrêt propre en < 3 secondes
- [ ] Pas de processus zombies

---
