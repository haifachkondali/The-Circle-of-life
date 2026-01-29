# predator.py (fixed version - simplified death handling)
import os, socket, time, random, threading, argparse, queue
from ipc_sysv import open_shared_memory, open_semaphore, wb_unpack

HOST, PORT = "127.0.0.1", 50000
H_DEFAULT, R_DEFAULT = 5, 15

class Predator:
    def __init__(self, energy=10.0):
        self.energy = float(energy)
        self.active = False
        self.H, self.R = H_DEFAULT, R_DEFAULT
        self.conn = None

        self._stop = threading.Event()
        self._eat_responses = queue.SimpleQueue()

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
        self.send(f"TYPE predator PID {os.getpid()} ENERGY {self.energy}")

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

                    if cmd in ("EAT_OK", "EAT_FAIL"):
                        self._eat_responses.put(cmd)
                        continue

                    if cmd == "STOP":
                        self.send("BYE")
                        self._stop.set()
                        return

                    # Predators shouldn't receive KILL, but handle it just in case
                    if cmd == "KILL":
                        self._stop.set()
                        return
        except Exception:
            self._stop.set()

    def step(self) -> bool:
        self._refresh_params()

        # metabolism
        self.energy -= 1
        self.send("UPDATE_ENERGY_PREDATOR -1")
        if self.energy < 0:
            # Natural death - report it
            self.send("DIE_PREDATOR")
            return False

        prev = self.active

        # state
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

        if self.active != prev:
            self.send("STATE_PREDATOR " + ("ACTIVE" if self.active else "PASSIVE"))

        # hunt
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
    Predator(energy=ap.parse_args().energy).run()

if __name__ == "__main__":
    main()