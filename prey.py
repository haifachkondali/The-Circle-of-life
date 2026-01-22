# prey.py
import socket
import time
import random

HOST = "127.0.0.1"
PORT = 50000

# Constants (fallback)
H_DEFAULT = 5
R_DEFAULT = 15

class Prey:
    def __init__(self, energy=10):
        self.energy = energy
        self.active = False
        self.conn = None
        self.H = H_DEFAULT
        self.R = R_DEFAULT

    def connect_env(self):
        self.conn = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.conn.connect((HOST, PORT))
        # Initial registration
        msg = f"TYPE prey ENERGY {self.energy}\n"
        self.conn.sendall(msg.encode())

    def send(self, msg: str):
        if self.conn:
            self.conn.sendall((msg + "\n").encode())

    def step(self):
        # 1. Metabolism: Lose 1 energy every tick
        self.energy -= 1
        # FIX: Send only the change (-1)
        self.send("UPDATE_ENERGY_PREY -1")

        if self.energy < 0:
            self.send(f"DIE_PREY ENERGY {self.energy}")
            self.send("BYE")
            return False

        # 2. State Logic (Active vs Passive)
        if self.energy < self.H:
            self.active = True
        elif self.energy > self.R:
            # Reproduction chance
            if random.random() < 0.3:
                child_energy = self.energy / 2
                self.energy /= 2
                
                # Tell Env a new prey is born
                self.send(f"BORN_PREY ENERGY {child_energy}")
                
                # FIX: Tell Env the parent lost energy
                self.send(f"UPDATE_ENERGY_PREY -{child_energy}")
            self.active = False
        else:
            self.active = False

        # 3. Grazing Logic
        if self.active:
            self.send("EAT_GRASS")
            self.energy += 3
            # FIX: Tell Env we gained energy from eating
            self.send("UPDATE_ENERGY_PREY 3")

        return True

    def run(self):
        self.connect_env()
        try:
            while True:
                alive = self.step()
                if not alive: break
                time.sleep(0.5)
        except (BrokenPipeError, ConnectionResetError, KeyboardInterrupt):
            pass
        finally:
            if self.conn: self.conn.close()

def main():
    prey = Prey(energy=8)
    prey.run()

if __name__ == "__main__":
    main()