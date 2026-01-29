# Ressources globales
grass = 10
preys_alive = 1

class Prey:
    def __init__(self, initial_energy=5, cost_per_tick=1, H=3):
        self.energy = initial_energy
        self.cost_per_tick = cost_per_tick
        self.H = H
        self.alive = True
        self.active = self.energy < self.H

    def tick(self):
        global grass, preys_alive
        if not self.alive or preys_alive == 0:
            return

        # Coût du temps
        self.energy -= self.cost_per_tick
        
        # État actif/passif
        self.active = self.energy < self.H

        # Manger herbe
        if self.active and grass > 0:
            old_energy = self.energy
            self.energy += 8
            grass -= 1
            print(f"  → Prey ate grass! ({old_energy}+8={self.energy}) Grass: {grass}")
            # RECALCUL après manger
            self.active = self.energy < self.H

        # Mort
        if self.energy < 0:
            preys_alive -= 1
            self.alive = False

    def __str__(self):
        status = "alive" if self.alive else "dead"
        activity = "active" if self.active else "passive"
        return f"Prey(e={self.energy},s={status[0]},a={activity[0]})"


class Predator:
    def __init__(self, initial_energy=8, cost_per_tick=2, H=10):
        self.energy = initial_energy
        self.cost_per_tick = cost_per_tick
        self.H = H
        self.alive = True
        self.active = self.energy < self.H

    def tick(self):
        global preys_alive
        if not self.alive:
            return

        # Coût du temps
        self.energy -= self.cost_per_tick
        
        # État actif/passif
        self.active = self.energy < self.H

        # Manger proie
        if self.active and preys_alive > 0:
            old_energy = self.energy
            self.energy += 15
            preys_alive = 0  # Tue toutes les proies
            print(f"  → Predator ate a prey! ({old_energy}+15={self.energy}) Preys: {preys_alive}")
            # RECALCUL après manger (Remarque 1)
            self.active = self.energy < self.H
            # Marquer proie comme morte
            prey.alive = False  # ← globale (hack mono-fichier)

        # Mort
        if self.energy < 0:
            self.alive = False

    def __str__(self):
        status = "alive" if self.alive else "dead"
        activity = "active" if self.active else "passive"
        return f"Predator(e={self.energy},s={status[0]},a={activity[0]})"



global prey

def main():
    global grass, preys_alive, prey
    grass = 10
    preys_alive = 1

    prey = Prey(initial_energy=5, cost_per_tick=1, H=3)
    predator = Predator(initial_energy=8, cost_per_tick=2, H=10)

    print("=== INITIAL ===")
    print(f"Prey: {prey}")
    print(f"Predator: {predator}")
    print(f"Grass: {grass}, Preys alive: {preys_alive}\n")

    for tick in range(1, 15):
        print(f"=== Tick {tick} ===")
        prey.tick()
        predator.tick()
        print(f"Prey: {prey}")
        print(f"Predator: {predator}")
        print(f"Grass: {grass}, Preys alive: {preys_alive}\n")
        
        if not prey.alive and not predator.alive:
            break

if __name__ == "__main__":
    main()
