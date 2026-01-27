# predator.py
import os
import socket
import time
import random
import threading
import queue

from ipc_sysv import open_shared_memory, open_semaphore, wb_unpack, WHITEBOARD_SIZE

HOST = "127.0.0.1"
PORT = 50000


class Predator:
    def __init__(self, energy=10.0):
        self.energy = float(energy)
        self.active = False

        self.conn = None
        self.f = None
        self.ack_q = queue.Queue()

        self.shm = None
        self.sem = None

        self.H = 5
        self.R = 15
        self.last_tick_s = 0.5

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

        self.send(f"TYPE predator PID {os.getpid()} ENERGY {self.energy}")

    def send(self, msg: str):
        if self.conn:
            self.conn.sendall((msg + "\n").encode("utf-8"))

    def listen_env(self):
        while True:
            try:
                line = self.f.readline()
            except Exception:
                break
            if not line:
                break
            self.ack_q.put(line.strip())

    def wait_ack(self, timeout=0.3):
        try:
            return self.ack_q.get(timeout=timeout)
        except queue.Empty:
            return None

    def step(self):
        wb = self.read_whiteboard()
        self.H = wb.H
        self.R = wb.R
        self.last_tick_s = max(0.01, float(wb.tick_ms) / 1000.0)

        # ===================== S2: METABOLISM CLAMP =====================
        before = self.energy
        after = before - 1.0
        if after <= 0.0:
            delta = -before
            self.energy = 0.0
            if delta != 0.0:
                self.send(f"UPDATE_ENERGY_PREDATOR {delta}")
            self.send("DIE_PREDATOR ENERGY 0")
            self.send("BYE")
            return False
        else:
            self.energy = after
            self.send("UPDATE_ENERGY_PREDATOR -1")
        # ================================================================

        # Active/passive + reproduction
        if self.energy < self.H:
            self.active = True
        elif self.energy > self.R:
            if random.random() < 0.2:
                child_energy = self.energy / 2.0
                self.energy *= 0.5
                self.send(f"BORN_PREDATOR ENERGY {child_energy}")
                self.send(f"UPDATE_ENERGY_PREDATOR -{child_energy}")
            self.active = False
        else:
            self.active = False

        # Hunting (avec ACK)
        if self.active:
            self.send("EAT_PREY")
            ack = self.wait_ack(timeout=min(0.3, self.last_tick_s))
            if ack == "EAT_OK":
                self.energy += 4.0
                self.send("UPDATE_ENERGY_PREDATOR 4")

        return True

    def run(self):
        self.connect_whiteboard()
        self.connect_env()

        t = threading.Thread(target=self.listen_env, daemon=True)
        t.start()

        try:
            while self.step():
                time.sleep(self.last_tick_s)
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
    Predator(energy=10.0).run()
