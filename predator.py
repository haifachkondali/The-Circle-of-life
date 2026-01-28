# predator.py
import socket
import time
import random
import threading
import argparse
from queue import Queue, Empty

from ipc_sysv import open_shared_memory, open_semaphore, wb_unpack, WHITEBOARD_SIZE

HOST = "127.0.0.1"
PORT = 50000


class Predator:
    def __init__(self, energy=10.0):
        self.energy = float(energy)
        self.active = False
        self.conn: socket.socket | None = None

        # Thresholds come from env whiteboard
        self.H = 5
        self.R = 15
        self.tick_delay = 0.5  # seconds (from wb.tick_ms)

        self._stop = threading.Event()
        self._listener_thread: threading.Thread | None = None
        self._eat_results: "Queue[bool]" = Queue()

        # SysV whiteboard access (wait indefinitely until env creates them)
        self.shm = open_shared_memory(retries=None, delay=0.05)
        self.sem = open_semaphore(retries=None, delay=0.05)

    def _refresh_from_whiteboard(self):
        self.sem.acquire()
        try:
            data = self.shm.read(WHITEBOARD_SIZE, 0)
        finally:
            self.sem.release()

        wb = wb_unpack(data)
        self.H = int(wb.H)
        self.R = int(wb.R)
        self.tick_delay = max(0.05, int(wb.tick_ms) / 1000.0)

    def connect_env(self):
        self.conn = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.conn.connect((HOST, PORT))
        self.conn.settimeout(1.0)

        msg = f"TYPE predator ENERGY {self.energy}\n"
        self.conn.sendall(msg.encode())

        self._listener_thread = threading.Thread(target=self._listen_env, daemon=True)
        self._listener_thread.start()

    def _listen_env(self):
        assert self.conn is not None
        buf = b""
        try:
            while not self._stop.is_set():
                try:
                    chunk = self.conn.recv(4096)
                    if not chunk:
                        self._stop.set()
                        break
                    buf += chunk
                except socket.timeout:
                    continue

                while b"\n" in buf:
                    line, buf = buf.split(b"\n", 1)
                    msg = line.decode(errors="replace").strip()
                    if not msg:
                        continue

                    if msg == "STOP":
                        self._stop.set()
                        return
                    if msg == "EAT_OK":
                        self._eat_results.put(True)
                    elif msg == "EAT_FAIL":
                        self._eat_results.put(False)
        except Exception:
            self._stop.set()

    def send(self, msg: str):
        if not self.conn:
            return
        try:
            self.conn.sendall((msg + "\n").encode())
        except (BrokenPipeError, ConnectionResetError, OSError):
            self._stop.set()

    def step(self):
        # Sync thresholds + tick speed with env
        self._refresh_from_whiteboard()

        # 1) Metabolism
        self.energy -= 1
        self.send("UPDATE_ENERGY_PREDATOR -1")

        if self.energy < 0:
            self.send(f"DIE_PREDATOR ENERGY {self.energy}")
            self.send("BYE")
            return False

        # 2) State
        if self.energy < self.H:
            self.active = True
        elif self.energy > self.R:
            if random.random() < 0.2:
                child_energy = self.energy / 2
                self.energy /= 2
                self.send(f"BORN_PREDATOR ENERGY {child_energy}")
                self.send(f"UPDATE_ENERGY_PREDATOR -{child_energy}")
            self.active = False
        else:
            self.active = False

        # 3) Hunt if active: gain only if EAT_OK
        if self.active:
            self.send("EAT_PREY")
            try:
                ok = self._eat_results.get(timeout=0.25)
            except Empty:
                ok = False

            if ok:
                self.energy += 4
                self.send("UPDATE_ENERGY_PREDATOR 4")

        return True

    def run(self):
        self.connect_env()
        try:
            while not self._stop.is_set():
                alive = self.step()
                if not alive:
                    break
                time.sleep(self.tick_delay)
        except KeyboardInterrupt:
            pass
        finally:
            try:
                if self.conn:
                    self.conn.close()
            except Exception:
                pass


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--energy", type=float, default=10.0)
    args = parser.parse_args()

    Predator(energy=args.energy).run()


if __name__ == "__main__":
    main()
