# The Circle of Life (PPC)

Simulation multi-processus (Environment / Predators / Preys / Display) utilisant :
- **Shared Memory SysV + Semaphore SysV** : whiteboard (H, R, populations, grass, drought)
- **Sockets TCP** : événements predator/prey → env
- **Message Queues SysV** : env ↔ display (commandes + état)
- **Signals Unix (SIGUSR1)** : toggle sécheresse

## Prérequis
- Linux/WSL (recommandé)
- Python 3
- Module `sysv_ipc`

### Installation de sysv_ipc
Via pip :
```bash
pip install sysv_ipc
