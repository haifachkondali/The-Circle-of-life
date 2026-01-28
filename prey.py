# prey.py
import socket
import time
import random
import threading
import argparse

from ipc_sysv import open_shared_memory, open_semaphore, wb_unpack, WHITEBOARD_SIZE

HOST = "127.0.0.1"
PORT = 50000


class Prey:
    def __init__(self, energy=8.0):
        self.energy = float(energy)
        self.active = False
        self.conn: socket.socket | None = None

        self.H = 5
        self.R = 15
        self.tick_delay = 0.5

        self._stop = threading.Event()
        self._killed = threading.Event()
        self._listener_thread: threading.Thread | None = None
        self._last_sent_active: int | None = None  # 0/1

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

        msg = f"TYPE prey ENERGY {self.energy}\n"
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

                    if msg == "KILL":
                        self._killed.set()
                        self._stop.set()
                        return
                    if msg == "STOP":
                        self._stop.set()
                        return
        except Exception:
            self._stop.set()

    def send(self, msg: str):
        if not self.conn:
            return
        try:
            self.conn.sendall((msg + "\n").encode())
        except (BrokenPipeError, ConnectionResetError, OSError):
            self._stop.set()

    def _send_active_state_if_changed(self):
        v = 1 if self.active else 0
        if self._last_sent_active != v:
            self._last_sent_active = v
            self.send(f"SET_ACTIVE_PREY {v}")

    def step(self):
        self._refresh_from_whiteboard()

        # 1) Metabolism
        self.energy -= 1
        self.send("UPDATE_ENERGY_PREY -1")

        if self.energy < 0:
            self.send(f"DIE_PREY ENERGY {self.energy}")
            self.send("BYE")
            return False

        # 2) State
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

        self._send_active_state_if_changed()

        # 3) Grazing
        if self.active:
            self.send("EAT_GRASS")
            self.energy += 3
            self.send("UPDATE_ENERGY_PREY 3")

        return True

    def run(self):
        self.connect_env()
        try:
            while not self._stop.is_set():
                alive = self.step()
                if not alive:
                    break
                time.sleep(self.tick_delay)

            if self._killed.is_set():
                self.send(f"DIE_PREY ENERGY {self.energy}")
                self.send("BYE")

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
    parser.add_argument("--energy", type=float, default=8.0)
    args = parser.parse_args()

    Prey(energy=args.energy).run()


if __name__ == "__main__":
    main()
