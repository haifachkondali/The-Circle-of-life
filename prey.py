# prey.py
# Processus "prey" :
# - représente une proie individuelle (1 processus = 1 individu)
# - se connecte à l’environnement via socket TCP
# - lit les paramètres globaux via shared memory SysV
# - prend des décisions locales (manger, se reproduire, mourir)
# - notifie env des événements (énergie, état, naissance, mort)

import os, socket, time, random, threading, argparse, queue
from ipc_sysv import open_shared_memory, open_semaphore, wb_unpack

# Adresse de l’environnement
HOST, PORT = "127.0.0.1", 50000

# Valeurs par défaut (surclassées par la shared memory)
H_DEFAULT, R_DEFAULT = 5, 15

class Prey:
    def __init__(self, energy=10.0):
        # Énergie locale de l’individu
        self.energy = float(energy)

        # État actif/passif (utilisé pour la prédation)
        self.active = False

        # Seuils locaux (mis à jour dynamiquement via SHM)
        self.H, self.R = H_DEFAULT, R_DEFAULT

        # Socket TCP vers l’environnement
        self.conn = None

        # Flags de contrôle du cycle de vie
        self._stop = threading.Event()     # arrêt général
        self._killed = threading.Event()   # mort par prédation (KILL)

        # File pour synchroniser les réponses GRASS_OK / GRASS_FAIL
        self._grass_responses = queue.SimpleQueue()

        # IPC SysV : shared memory + semaphore
        self._shm = None
        self._sem = None

        # Délai entre ticks (fourni par env via SHM)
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
        - lancement du thread d’écoute env → prey
        """
        self.conn = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.conn.connect((HOST, PORT))
        self.send(f"TYPE prey PID {os.getpid()} ENERGY {self.energy}")

        self._shm = open_shared_memory(retries=None, delay=0.05)
        self._sem = open_semaphore(retries=None, delay=0.05)

        threading.Thread(target=self._listen_env, daemon=True).start()

    def _refresh_params(self):
        """
        Lecture des paramètres globaux depuis la shared memory :
        - seuils H et R
        - tick_delay
        Protégée par sémaphore SysV.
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
        - réponses à EAT_GRASS
        - arrêt global STOP
        - mort par prédation (KILL)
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

                    # Réponse à la tentative de manger de l’herbe
                    if cmd in ("GRASS_OK", "GRASS_FAIL"):
                        self._grass_responses.put(cmd)
                        continue

                    # Arrêt global demandé par env
                    if cmd == "STOP":
                        self.send("BYE")
                        self._stop.set()
                        return

                    # Mort par prédation :
                    # env compte la mort → la proie se termine sans envoyer DIE_PREY
                    if cmd == "KILL":
                        self._killed.set()
                        self._stop.set()
                        return
        except Exception:
            self._stop.set()

    def step(self) -> bool:
        """
        Exécute un tick de comportement.
        Retourne False si l’individu doit mourir.
        """
        self._refresh_params()

        # Si tué par prédation, sortie silencieuse
        if self._killed.is_set():
            return False

        # Métabolisme : perte d’énergie à chaque tick
        self.energy -= 1
        self.send("UPDATE_ENERGY_PREY -1")

        # Mort naturelle
        if self.energy < 0:
            self.send("DIE_PREY")
            return False

        prev = self.active

        # Décision active / passive + reproduction éventuelle
        if self.energy < self.H:
            self.active = True
        elif self.energy > self.R:
            if random.random() < 0.3:
                child = self.energy / 2
                self.energy /= 2
                self.send(f"BORN_PREY ENERGY {child}")
                self.send(f"UPDATE_ENERGY_PREY -{child}")
            self.active = False
        else:
            self.active = False

        # Notification du changement d’état à env
        if self.active != prev:
            self.send("STATE_PREY " + ("ACTIVE" if self.active else "PASSIVE"))

        # Tentative de manger de l’herbe si active
        if self.active:
            self.send("EAT_GRASS")
            try:
                resp = self._grass_responses.get(timeout=0.7)
            except Exception:
                resp = "GRASS_FAIL"

            if resp == "GRASS_OK":
                self.energy += 3
                self.send("UPDATE_ENERGY_PREY 3")

        return True

    def run(self):
        """
        Boucle de vie principale de la proie.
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
    Point d’entrée du processus prey.
    L’énergie initiale peut être passée en argument (--energy).
    """
    ap = argparse.ArgumentParser()
    ap.add_argument("--energy", type=float, default=10.0)
    Prey(energy=ap.parse_args().energy).run()

if __name__ == "__main__":
    main()
