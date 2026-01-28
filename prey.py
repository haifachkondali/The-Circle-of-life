# prey.py
import os
import socket
import time
import random
import threading
import argparse
import queue

from ipc_sysv import open_shared_memory, open_semaphore, wb_unpack

HOST = "127.0.0.1"
PORT = 50000

H_DEFAULT = 5
R_DEFAULT = 15


class Prey:
    def __init__(self, energy=10):
        self.energy = energy
        self.active = False
        self.conn = None
        self.H = H_DEFAULT
        self.R = R_DEFAULT

        self._stop = threading.Event()
        self._killed = threading.Event()

        # mailbox des réponses env pour EAT_GRASS
        self._grass_responses = queue.SimpleQueue()

        # SysV SHM + semaphore (paramètres partagés)
        self._shm = None
        self._sem = None
        self._tick_delay = 0.5  # fallback

    def connect_env(self):
        self.conn = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.conn.connect((HOST, PORT))
        msg = f"TYPE prey PID {os.getpid()} ENERGY {self.energy}\n"
        self.conn.sendall(msg.encode("utf-8"))

        # ouvrir SHM/SEM (attend indéfiniment: l'env doit exister)
        self._shm = open_shared_memory(retries=None, delay=0.05)
        self._sem = open_semaphore(retries=None, delay=0.05)

        t = threading.Thread(target=self._listen_env, daemon=True)
        t.start()

    def _refresh_params_from_shm(self):
        """Met à jour H/R/tick depuis la whiteboard SysV."""
        if self._shm is None or self._sem is None:
            return
        try:
            self._sem.acquire()
            try:
                raw = self._shm.read()
            finally:
                self._sem.release()

            wb = wb_unpack(raw)
            self.H = int(wb.H)
            self.R = int(wb.R)
            # tick_ms -> seconds (avec plancher pour éviter busy loop)
            self._tick_delay = max(0.05, int(wb.tick_ms) / 1000.0)
        except Exception:
            # si lecture échoue, on garde les valeurs actuelles
            pass

    def _listen_env(self):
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

                    # réponses à EAT_GRASS
                    if cmd in ("GRASS_OK", "GRASS_FAIL"):
                        self._grass_responses.put(cmd)
                        continue

                    if cmd == "STOP":
                        self._stop.set()
                        return
                    if cmd == "KILL":
                        self._killed.set()
                        self._stop.set()
                        return
        except Exception:
            self._stop.set()

    def send(self, msg: str):
        try:
            self.conn.sendall((msg + "\n").encode("utf-8"))
        except Exception:
            self._stop.set()

    def step(self):
        # ✅ lire H/R/tick_ms depuis la SHM
        self._refresh_params_from_shm()

        # if env killed us
        if self._killed.is_set():
            self.send("DIE_PREY")
            self.send("BYE")
            return False

        # 1) metabolism
        self.energy -= 1
        self.send("UPDATE_ENERGY_PREY -1")

        if self.energy < 0:
            self.send("DIE_PREY")
            self.send("BYE")
            return False

        prev_active = self.active

        # 2) state logic
        if self.energy < self.H:
            self.active = True
        elif self.energy > self.R:
            if random.random() < 0.3:
                child_energy = self.energy / 2
                self.energy /= 2
                self.send(f"BORN_PREY ENERGY {child_energy}")
                self.send(f"UPDATE_ENERGY_PREY -{child_energy}")
            self.active = False
        else:
            self.active = False

        # notify env on state change
        if self.active != prev_active:
            self.send("STATE_PREY " + ("ACTIVE" if self.active else "PASSIVE"))

        # 3) grazing (attendre GRASS_OK)
        if self.active:
            self.send("EAT_GRASS")

            try:
                resp = self._grass_responses.get(timeout=0.7)
            except Exception:
                resp = "GRASS_FAIL"

            if resp == "GRASS_OK":
                self.energy += 3
                self.send("UPDATE_ENERGY_PREY 3")
            # sinon: pas d'énergie gagnée

        return True

    def run(self):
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
    ap = argparse.ArgumentParser()
    ap.add_argument("--energy", type=float, default=10.0)
    args = ap.parse_args()
    Prey(energy=float(args.energy)).run()


if __name__ == "__main__":
    main()
