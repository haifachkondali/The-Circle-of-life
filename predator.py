# predator.py
import socket
import time
import random

HOST = "127.0.0.1"
PORT = 50000

# Constants (fallback)
H_DEFAULT = 5
R_DEFAULT = 15

class Predator:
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
        msg = f"TYPE predator ENERGY {self.energy}\n"
        self.conn.sendall(msg.encode())

    def send(self, msg: str):
        if self.conn:
            self.conn.sendall((msg + "\n").encode())

    def step(self):
        # 1. Metabolism: Lose 1 energy every tick
        self.energy -= 1
        # FIX: Send only the change (-1), not the total
        self.send("UPDATE_ENERGY_PREDATOR -1")

        if self.energy < 0:
            self.send(f"DIE_PREDATOR ENERGY {self.energy}")
            self.send("BYE")
            return False

        # 2. State Logic (Active vs Passive)
        if self.energy < self.H:
            self.active = True
        elif self.energy > self.R:
            # Reproduction chance
            if random.random() < 0.2:
                child_energy = self.energy / 2
                self.energy /= 2
                
                # Tell Env a new predator is born with specific energy
                self.send(f"BORN_PREDATOR ENERGY {child_energy}")
                
                # FIX: Tell Env the parent lost energy due to birth
                self.send(f"UPDATE_ENERGY_PREDATOR -{child_energy}")
            self.active = False
        else:
            self.active = False

        # 3. Hunting Logic
        if self.active:
            self.send("EAT_PREY")
            self.energy += 4
            # FIX: Tell Env we gained energy from eating
            self.send("UPDATE_ENERGY_PREDATOR 4")

        return True

    def run(self):
        self.connect_env()
        try:
            while True:
                alive = self.step()
                if not alive: break
                time.sleep(0.7)
        except (BrokenPipeError, ConnectionResetError, KeyboardInterrupt):
            pass
        finally:
            if self.conn: self.conn.close()

def main():
    p = Predator(energy=10)
    p.run()

if __name__ == "__main__":
    main()