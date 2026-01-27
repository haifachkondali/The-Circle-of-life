# prey.py
import os
import socket
import time
import random
import threading
import queue

from ipc_sysv import open_shared_memory, open_semaphore, wb_unpack, WHITEBOARD_SIZE

HOST = "127.0.0.1"
PORT = 50000


class Prey:
    def __init__(self, energy=8.0):
        self.energy = float(energy)

        self.conn = None
        self.f = None
        self.shm = None
        self.sem = None

        self.H = 5
        self.R = 15

        self.is_active = False
        self.killed = False
        self._lock = threading.Lock()

        self.ack_q = queue.Queue()
        self.last_tick_s = 0.5  # fallback

    def connect_whiteboard(self):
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
        self.conn.settimeout(1.0)
        self.f = self.conn.makefile("r", encoding="utf-8", newline="\n")
        self.send(f"TYPE prey PID {os.getpid()} ENERGY {self.energy}")

    def send(self, msg: str):
        self.conn.sendall((msg + "\n").encode("utf-8"))

    def listen_env(self):
        while True:
            try:
                line = self.f.readline()
            except Exception:
                break
            if not line:
                break

            msg = line.strip()
            if msg == "KILL":
                with self._lock:
                    self.killed = True
                break

            self.ack_q.put(msg)

    def wait_ack(self, timeout=0.3):
        try:
            return self.ack_q.get(timeout=timeout)
        except queue.Empty:
            return None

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

        # ✅ tick sync
        self.last_tick_s = max(0.01, float(wb.tick_ms) / 1000.0)

        # ===================== S2: METABOLISM CLAMP =====================
        # Au lieu de faire energy -= 1 puis mourir en négatif,
        # on consomme au max ce qui reste pour atteindre 0.
        before = self.energy
        after = before - 1.0
        if after <= 0.0:
            # on ne retire que "before"
            delta = -before
            self.energy = 0.0
            if delta != 0.0:
                self.send(f"UPDATE_ENERGY_PREY {delta}")
            return self.die_clean()
        else:
            self.energy = after
            self.send("UPDATE_ENERGY_PREY -1")
        # ================================================================

        now_active = (self.energy < self.H)
        if now_active != self.is_active:
            self.is_active = now_active
            self.send(f"SET_ACTIVE_PREY {1 if self.is_active else 0}")

        # Grazing (avec ACK)
        if self.energy < self.H and wb.grass > 0:
            self.send("EAT_GRASS")
            ack = self.wait_ack(timeout=min(0.3, self.last_tick_s))
            if ack == "GRASS_OK":
                self.energy += 3.0
                self.send("UPDATE_ENERGY_PREY 3")

        # Repro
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
                time.sleep(self.last_tick_s)  # ✅ sync avec env
        except (BrokenPipeError, ConnectionResetError, KeyboardInterrupt):
            pass
        finally:
            try:
                if self.f:
                    self.f.close()
            except Exception:
                pass
            try:
                if self.conn:
                    self.conn.close()
            except Exception:
                pass


if __name__ == "__main__":
    Prey(energy=8.0).run()
