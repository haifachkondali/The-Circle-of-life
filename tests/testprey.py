
grass = 10  # quantité d'herbe globale

class Prey:
    def __init__(self, initial_energy=15, cost_per_tick=1, H=3):
        self.energy = initial_energy
        self.cost_per_tick = cost_per_tick
        self.H = H
        self.alive = True
        self.active = False

    def tick(self):
        if not self.alive:
            return

        # 1) si le temps passe elle perd de l'énergie
        self.energy -= self.cost_per_tick

        # 2) mise à jour de l'état actif/passif selon H
        if self.energy < self.H:
            self.active = True
        else:
            self.active = False
        global grass
        # 3) NOUVEAU : si active ET il y a de l'herbe, elle mange
        if self.active and grass > 0:
            self.energy += 8  # gain nutrition
            
            grass -= 1
            print(f"  → Prey ate grass! Grass left: {grass}")

        # 4) si l'énergie <0 la proie meurt
        if self.energy < 0:
            self.alive = False

    def __str__(self):
        status = "alive" if self.alive else "dead"
        activity = "active" if self.active else "passive"
        return f"Prey(energy={self.energy}, status={status}, activity={activity}, grass={grass})"

def main():
    global grass
    grass = 10  # reset herbe

    prey = Prey(initial_energy=5, cost_per_tick=1, H=3)

    print(f"Tick 0 (initial): {prey}")

    for tick in range(1, 15):  # plus de ticks pour voir l'effet
        prey.tick()
        print(f"Tick {tick}: {prey}")
        if not prey.alive:
            print(f"Prey died at tick {tick}")
            break

if __name__ == "__main__":
    main()