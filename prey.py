# prey.py
import socket
import time
import random

HOST = "127.0.0.1"
PORT = 50000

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
        msg = f"TYPE prey ENERGY {self.energy}\n"
        self.conn.sendall(msg.encode())

    def send(self, msg: str):
        self.conn.sendall((msg + "\n").encode())

    def update_energy_in_env(self):
        self.send(f"UPDATE_ENERGY_PREY {self.energy}")

    def step(self):
        self.energy -= 1

        if self.energy < 0:
            self.send(f"DIE_PREY ENERGY {self.energy}")
            self.send("BYE")
            return False

        if self.energy < self.H:
            self.active = True
        elif self.energy > self.R:
            if random.random() < 0.3:
                child_energy = self.energy / 2
                self.energy /= 2
                self.send(f"BORN_PREY ENERGY {child_energy}")
                self.update_energy_in_env()
            self.active = False
        else:
            self.active = False

        if self.active:
            self.send("EAT_GRASS")
            self.energy += 3

        self.update_energy_in_env()
        return True

    def run(self):
        self.connect_env()
        alive = True
        while alive:
            alive = self.step()
            time.sleep(0.5)


def main():
    prey = Prey(energy=8)
    prey.run()


if __name__ == "__main__":
    main()
