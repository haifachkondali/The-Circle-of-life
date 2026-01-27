# prey.py
import os
import socket
import time
import random
import threading

from ipc_sysv import open_shared_memory, open_semaphore, wb_unpack, WHITEBOARD_SIZE

HOST = "127.0.0.1"
PORT = 50000


class Prey:
    def __init__(self, energy=8.0):
        self.energy = float(energy)

        self.conn = None
        self.shm = None
        self.sem = None

        self.H = 5
        self.R = 15

        self.is_active = False
        self.killed = False
        self._lock = threading.Lock()

    def connect_whiteboard(self):
        # ✅ retries=None supporté => attend indéfiniment SHM/SEM
        self.shm = open_shared_memory(retries=None, delay=0.05)
        self.sem = open_semaphore(retries=None, delay=0.05)

    def read_whiteboard(self):
        self.sem.acquire()
        try:
            raw = self.shm.read(WHITEBOARD_SIZE, offset=0)
        finally:
            self.sem.release()
        return wb_unpack(raw)

    def connect_env(self):
        self.conn = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.conn.connect((HOST, PORT))
        self.send(f"TYPE prey PID {os.getpid()} ENERGY {self.energy}")

    def send(self, msg: str):
        self.conn.sendall((msg + "\n").encode("utf-8"))

    def listen_env(self):
        f = self.conn.makefile("r", encoding="utf-8", newline="\n")
        while True:
            line = f.readline()
            if not line:
                break
            if line.strip() == "KILL":
                with self._lock:
                    self.killed = True
                break

    def die_clean(self):
        if self.is_active:
            self.is_active = False
            try:
                self.send("SET_ACTIVE_PREY 0")
            except Exception:
                pass

        try:
            self.send(f"DIE_PREY ENERGY {self.energy}")
        except Exception:
            pass

        try:
            self.send("BYE")
        except Exception:
            pass

        return False

    def step(self):
        with self._lock:
            if self.killed:
                return self.die_clean()

        wb = self.read_whiteboard()
        self.H = wb.H
        self.R = wb.R

        self.energy -= 1.0
        self.send("UPDATE_ENERGY_PREY -1")

        now_active = (self.energy < self.H)
        if now_active != self.is_active:
            self.is_active = now_active
            self.send(f"SET_ACTIVE_PREY {1 if self.is_active else 0}")

        if self.energy < 0:
            return self.die_clean()

        if self.energy < self.H:
            if wb.grass > 0:
                self.send("EAT_GRASS")
                self.energy += 3.0
                self.send("UPDATE_ENERGY_PREY 3")

        elif self.energy > self.R:
            if random.random() < 0.3:
                child_e = self.energy / 2.0
                self.energy *= 0.5
                self.send(f"BORN_PREY ENERGY {child_e}")
                self.send(f"UPDATE_ENERGY_PREY -{child_e}")

        return True

    def run(self):
        self.connect_whiteboard()
        self.connect_env()

        t = threading.Thread(target=self.listen_env, daemon=True)
        t.start()

        try:
            while self.step():
                time.sleep(0.5)
        except (BrokenPipeError, ConnectionResetError, KeyboardInterrupt):
            pass
        finally:
            try:
                self.conn.close()
            except Exception:
                pass


if __name__ == "__main__":
    Prey(energy=8.0).run()
