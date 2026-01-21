# predator.py
import socket
import time
import random

HOST = "127.0.0.1"
PORT = 50000

# Ces valeurs doivent être cohérentes avec env,
# mais on peut garder les mêmes constantes ici.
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
        msg = f"TYPE predator ENERGY {self.energy}\n"
        self.conn.sendall(msg.encode())

    def send(self, msg: str):
        self.conn.sendall((msg + "\n").encode())

    def update_energy_in_env(self):
        self.send(f"UPDATE_ENERGY_PREDATOR {self.energy}")

    def step(self):
        self.energy -= 1

        if self.energy < 0:
            self.send(f"DIE_PREDATOR ENERGY {self.energy}")
            self.send("BYE")
            return False

        if self.energy < self.H:
            self.active = True
        elif self.energy > self.R:
            if random.random() < 0.2:
                child_energy = self.energy / 2
                self.energy /= 2
                self.send(f"BORN_PREDATOR ENERGY {child_energy}")
                self.update_energy_in_env()
            self.active = False
        else:
            self.active = False

        if self.active:
            self.send("EAT_PREY")
            self.energy += 4

        self.update_energy_in_env()
        return True

    def run(self):
        self.connect_env()
        alive = True
        while alive:
            alive = self.step()
            time.sleep(0.7)


def main():
    p = Predator(energy=10)
    p.run()


if __name__ == "__main__":
    main()
