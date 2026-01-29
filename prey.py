# prey.py (fixed version - corrected death reporting)
import os, socket, time, random, threading, argparse, queue
from ipc_sysv import open_shared_memory, open_semaphore, wb_unpack

HOST, PORT = "127.0.0.1", 50000
H_DEFAULT, R_DEFAULT = 5, 15

class Prey:
    def __init__(self, energy=10.0):
        self.energy = float(energy)
        self.active = False
        self.H, self.R = H_DEFAULT, R_DEFAULT
        self.conn = None

        self._stop = threading.Event()
        self._killed = threading.Event()
        self._grass_responses = queue.SimpleQueue()

        self._shm = None
        self._sem = None
        self._tick_delay = 0.5

    def send(self, msg: str):
        try:
            self.conn.sendall((msg + "\n").encode("utf-8"))
        except Exception:
            self._stop.set()

    def connect_env(self):
        self.conn = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.conn.connect((HOST, PORT))
        self.send(f"TYPE prey PID {os.getpid()} ENERGY {self.energy}")

        self._shm = open_shared_memory(retries=None, delay=0.05)
        self._sem = open_semaphore(retries=None, delay=0.05)

        threading.Thread(target=self._listen_env, daemon=True).start()

    def _refresh_params(self):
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

                    if cmd in ("GRASS_OK", "GRASS_FAIL"):
                        self._grass_responses.put(cmd)
                        continue

                    if cmd == "STOP":
                        self.send("BYE")
                        self._stop.set()
                        return

                    # FIXED: When killed by predator, env will count the death
                    # We just need to exit cleanly without reporting DIE_PREY
                    if cmd == "KILL":
                        self._killed.set()
                        self._stop.set()
                        return
        except Exception:
            self._stop.set()

    def step(self) -> bool:
        self._refresh_params()

        # FIXED: If killed by predator, env already counted the death
        # Just exit without sending DIE_PREY
        if self._killed.is_set():
            return False

        # metabolism
        self.energy -= 1
        self.send("UPDATE_ENERGY_PREY -1")
        if self.energy < 0:
            # Natural death - report it
            self.send("DIE_PREY")
            return False

        prev = self.active

        # state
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

        if self.active != prev:
            self.send("STATE_PREY " + ("ACTIVE" if self.active else "PASSIVE"))

        # grazing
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
        self.connect_env()
        try:
            while not self._stop.is_set():
                if not self.step():
                    break
                time.sleep(self._tick_delay)
        finally:
            try: self.conn.close()
            except Exception: pass

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--energy", type=float, default=10.0)
    Prey(energy=ap.parse_args().energy).run()

if __name__ == "__main__":
    main()