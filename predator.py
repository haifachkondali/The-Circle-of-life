# predator.py
# Processus "predator" :
# - représente un prédateur individuel (1 processus = 1 individu)
# - se connecte à l’environnement via socket TCP
# - lit les paramètres globaux via shared memory SysV
# - décide localement de chasser, se reproduire ou mourir
# - notifie env des événements (énergie, état, naissance, mort)

import os, socket, time, random, threading, argparse, queue
from ipc_sysv import open_shared_memory, open_semaphore, wb_unpack

# Adresse de l’environnement
HOST, PORT = "127.0.0.1", 50000

# Valeurs par défaut (surclassées dynamiquement via SHM)
H_DEFAULT, R_DEFAULT = 5, 15

class Predator:
    def __init__(self, energy=10.0):
        # Énergie locale du prédateur
        self.energy = float(energy)

        # État actif/passif (conditionne la chasse)
        self.active = False

        # Seuils locaux (mis à jour via la shared memory)
        self.H, self.R = H_DEFAULT, R_DEFAULT

        # Socket TCP vers l’environnement
        self.conn = None

        # Flag d’arrêt du cycle de vie
        self._stop = threading.Event()

        # File de synchronisation pour les réponses EAT_OK / EAT_FAIL
        self._eat_responses = queue.SimpleQueue()

        # IPC SysV : shared memory + semaphore
        self._shm = None
        self._sem = None

        # Délai entre ticks (fourni par env)
        self._tick_delay = 0.5

    def send(self, msg: str):
        # Envoi d’un message texte vers env (best-effort)
        try:
            self.conn.sendall((msg + "\n").encode("utf-8"))
        except Exception:
            # En cas d’erreur réseau, on force l’arrêt
            self._stop.set()

    def connect_env(self):
        """
        Connexion à l’environnement :
        - ouverture de la socket TCP
        - envoi du handshake TYPE (PID + énergie)
        - ouverture des IPC SysV
        - lancement du thread d’écoute env → predator
        """
        self.conn = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.conn.connect((HOST, PORT))
        self.send(f"TYPE predator PID {os.getpid()} ENERGY {self.energy}")

        self._shm = open_shared_memory(retries=None, delay=0.05)
        self._sem = open_semaphore(retries=None, delay=0.05)

        threading.Thread(target=self._listen_env, daemon=True).start()

    def _refresh_params(self):
        """
        Lecture des paramètres globaux depuis la shared memory :
        - seuils H et R
        - tick_delay
        Accès protégé par sémaphore SysV.
        """
        if not self._shm or not self._sem:
            return
        try:
            self._sem.acquire()
            try:
                wb = wb_unpack(self._shm.read())
            finally:
                self._sem.release()

            self.H, self.R = int(wb.H), int(wb.R)
            self._tick_delay = max(0.05, int(wb.tick_ms) / 1000.0)
        except Exception:
            pass

    def _listen_env(self):
        """
        Thread d’écoute des messages envoyés par env.
        Gère :
        - réponses à la prédation (EAT_OK / EAT_FAIL)
        - arrêt global STOP
        - KILL éventuel (cas défensif)
        """
        buf = b""
        try:
            self.conn.settimeout(0.5)
            while not self._stop.is_set():
                try:
                    data = self.conn.recv(1024)
                    if not data:
                        self._stop.set()
                        break
                    buf += data
                except socket.timeout:
                    continue
                except OSError:
                    self._stop.set()
                    break

                while b"\n" in buf:
                    line, buf = buf.split(b"\n", 1)
                    cmd = line.decode("utf-8", "replace").strip().upper()

                    # Réponse à une tentative de chasse
                    if cmd in ("EAT_OK", "EAT_FAIL"):
                        self._eat_responses.put(cmd)
                        continue

                    # Arrêt global demandé par env
                    if cmd == "STOP":
                        self.send("BYE")
                        self._stop.set()
                        return

                    # Cas défensif : un predator ne devrait pas être KILL
                    if cmd == "KILL":
                        self._stop.set()
                        return
        except Exception:
            self._stop.set()

    def step(self) -> bool:
        """
        Exécute un tick de comportement.
        Retourne False si le prédateur doit mourir.
        """
        self._refresh_params()

        # Métabolisme : perte d’énergie à chaque tick
        self.energy -= 1
        self.send("UPDATE_ENERGY_PREDATOR -1")

        # Mort naturelle
        if self.energy < 0:
            self.send("DIE_PREDATOR")
            return False

        prev = self.active

        # Décision active / passive + reproduction éventuelle
        if self.energy < self.H:
            self.active = True
        elif self.energy > self.R:
            if random.random() < 0.2:
                child = self.energy / 2
                self.energy /= 2
                self.send(f"BORN_PREDATOR ENERGY {child}")
                self.send(f"UPDATE_ENERGY_PREDATOR -{child}")
            self.active = False
        else:
            self.active = False

        # Notification du changement d’état
        if self.active != prev:
            self.send("STATE_PREDATOR " + ("ACTIVE" if self.active else "PASSIVE"))

        # Tentative de prédation
        if self.active and random.random() < 0.5:
            self.send("EAT_PREY")
            try:
                resp = self._eat_responses.get(timeout=0.7)
            except Exception:
                resp = "EAT_FAIL"

            if resp == "EAT_OK":
                self.energy += 5
                self.send("UPDATE_ENERGY_PREDATOR 5")

        return True

    def run(self):
        """
        Boucle de vie principale du prédateur.
        """
        self.connect_env()
        try:
            while not self._stop.is_set():
                if not self.step():
                    break
                time.sleep(self._tick_delay)
        finally:
            try:
                self.conn.close()
            except Exception:
                pass

def main():
    """
    Point d’entrée du processus predator.
    L’énergie initiale peut être passée en argument (--energy).
    """
    ap = argparse.ArgumentParser()
    ap.add_argument("--energy", type=float, default=10.0)
    Predator(energy=ap.parse_args().energy).run()

if __name__ == "__main__":
    main()
