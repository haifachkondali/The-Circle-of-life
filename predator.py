# predator.py
import os
import socket
import time
import random
import threading
import queue

HOST = "127.0.0.1"
PORT = 50000

H_DEFAULT = 5
R_DEFAULT = 15


class Predator:
    def __init__(self, energy=10.0):
        self.energy = float(energy)
        self.active = False

        self.conn = None
        self.f_in = None

        self.H = H_DEFAULT
        self.R = R_DEFAULT

        # paramètres “jeu”
        self.metabolism_cost = 1.0
        self.eat_gain = 4.0
        self.tick_sleep = 0.7

        # ✅ ACK pipeline
        self._in_q: "queue.Queue[str]" = queue.Queue()
        self._stop = threading.Event()

    def connect_env(self):
        self.conn = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.conn.connect((HOST, PORT))

        self.send(f"TYPE predator PID {os.getpid()} ENERGY {self.energy}")

        self.f_in = self.conn.makefile("r", encoding="utf-8", newline="\n")

        # ✅ thread lecteur (ne bloque pas le tick)
        t = threading.Thread(target=self._reader_loop, daemon=True)
        t.start()

    def _reader_loop(self):
        """
        Lit en continu les messages env->predator (EAT_OK / EAT_FAIL)
        et les met en queue.
        """
        try:
            while not self._stop.is_set():
                line = self.f_in.readline()
                if not line:
                    break
                msg = line.strip()
                # on accepte seulement les ACK connus
                if msg in ("EAT_OK", "EAT_FAIL"):
                    self._in_q.put(msg)
        except Exception:
            pass

    def send(self, msg: str):
        if self.conn:
            try:
                self.conn.sendall((msg + "\n").encode("utf-8"))
            except Exception:
                pass

    def wait_ack(self, timeout=0.5):
        """
        Attend un ACK (EAT_OK/EAT_FAIL) depuis la queue.
        Retourne str ou None.
        """
        try:
            return self._in_q.get(timeout=timeout)
        except queue.Empty:
            return None

    def step(self):
        # 1) métabolisme
        self.energy -= self.metabolism_cost
        self.send(f"UPDATE_ENERGY_PREDATOR -{self.metabolism_cost}")

        if self.energy < 0:
            self.send(f"DIE_PREDATOR ENERGY {self.energy}")
            self.send("BYE")
            return False

        # 2) état actif/passif + reproduction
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

        # 3) chasse si actif : EAT_PREY + attendre ACK
        if self.active:
            # ✅ on purge les vieux ACK (au cas où)
            while True:
                try:
                    self._in_q.get_nowait()
                except queue.Empty:
                    break

            self.send("EAT_PREY")

            ack = self.wait_ack(timeout=0.6)
            if ack == "EAT_OK":
                self.energy += self.eat_gain
                self.send(f"UPDATE_ENERGY_PREDATOR {self.eat_gain}")
            # EAT_FAIL ou None => rien

        return True

    def run(self):
        self.connect_env()
        try:
            while True:
                if not self.step():
                    break
                time.sleep(self.tick_sleep)
        except (BrokenPipeError, ConnectionResetError, KeyboardInterrupt):
            pass
        finally:
            self._stop.set()
            try:
                if self.conn:
                    self.conn.close()
            except Exception:
                pass


def main():
    Predator(energy=10.0).run()


if __name__ == "__main__":
    main()
