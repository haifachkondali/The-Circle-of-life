# display.py
import multiprocessing as mp
import subprocess
import time
import threading
import os
import sys
import json
import random
from pathlib import Path

import env  # utilise env.start_env, env.to_display, env.from_display

CONFIG_PATH = Path("config.json")

def load_config():
    if CONFIG_PATH.exists():
        with open(CONFIG_PATH, "r", encoding="utf-8") as f:
            return json.load(f)
    return {}

CONFIG = load_config()
SCENARIOS = CONFIG.get("scenarios", {})
DEFAULT_SCENARIO = CONFIG.get("defaults", {}).get("scenario", "balance")


def clear_screen():
    os.system("clear")


def input_thread(stop_event, from_display):
    help_text = (
        "Commands:\n"
        "  q: quit\n"
        "  d: toggle drought\n"
        "  h: increase H\n"
        "  j: decrease H\n"
        "  r: increase R\n"
        "  f: decrease R\n"
        "  p: add predator (logical)\n"
        "  o: add prey (logical)\n"
        "  +: faster simulation\n"
        "  -: slower simulation\n"
        "  g: increase normal grass growth\n"
        "  b: decrease normal grass growth\n"
        "  y: increase drought grass growth\n"
        "  n: decrease drought grass growth\n"
    )
    print(help_text)
    while not stop_event.is_set():
        try:
            cmd = input("Command: ").strip()
        except EOFError:
            break

        if cmd == "q":
            from_display.put(("STOP", None))
            stop_event.set()
        elif cmd == "d":
            from_display.put(("TOGGLE_DROUGHT", None))
        elif cmd == "h":
            from_display.put(("INC_H", None))
        elif cmd == "j":
            from_display.put(("DEC_H", None))
        elif cmd == "r":
            from_display.put(("INC_R", None))
        elif cmd == "f":
            from_display.put(("DEC_R", None))
        elif cmd == "p":
            from_display.put(("ADD_PREDATOR", None))
        elif cmd == "o":
            from_display.put(("ADD_PREY", None))
        elif cmd == "+":
            from_display.put(("FASTER", None))
        elif cmd == "-":
            from_display.put(("SLOWER", None))
        elif cmd == "g":
            from_display.put(("INC_GRASS_NORMAL", None))
        elif cmd == "b":
            from_display.put(("DEC_GRASS_NORMAL", None))
        elif cmd == "y":
            from_display.put(("INC_GRASS_DROUGHT", None))
        elif cmd == "n":
            from_display.put(("DEC_GRASS_DROUGHT", None))


def choose_initial_counts():
    all_scenarios = list(SCENARIOS.keys())
    print("Available scenarios:", ", ".join(all_scenarios + ["random"]))

    while True:
        scenario = input(f"Scenario [{DEFAULT_SCENARIO}/random]: ").strip()
        if not scenario:
            scenario = DEFAULT_SCENARIO

        if scenario == "random":
            nb_pred = random.randint(1, 8)
            nb_prey = random.randint(5, 20)
            print(f"Random scenario: {nb_pred} predators, {nb_prey} preys")
            return nb_pred, nb_prey

        if scenario in SCENARIOS:
            cfg = SCENARIOS[scenario]
            nb_pred = int(cfg.get("predators", 5))
            nb_prey = int(cfg.get("preys", 20))
            print(f"Scenario '{scenario}': {nb_pred} predators, {nb_prey} preys")
            return nb_pred, nb_prey

        # ici: scénario inconnu
        print(f"Unknown scenario '{scenario}'. Please choose among: {', '.join(all_scenarios + ['random'])}.")



def start_individuals():
    procs = []
    nb_pred, nb_prey = choose_initial_counts()

    for _ in range(nb_pred):
        p = subprocess.Popen([sys.executable, "predator.py"])
        procs.append(p)
    for _ in range(nb_prey):
        p = subprocess.Popen([sys.executable, "prey.py"])
        procs.append(p)
    return procs


def main():
    env_process = mp.Process(target=env.start_env)
    env_process.start()

    individuals = start_individuals()

    stop_event = threading.Event()
    t_in = threading.Thread(
        target=input_thread,
        args=(stop_event, env.from_display),
        daemon=True,
    )
    t_in.start()

    last_print = 0.0
    interval = 1.5  # rafraîchit l'affichage toutes les 1.5 secondes

    while True:
        msg, data = env.to_display.get()
        if msg == "END":
            break
        if msg == "STATE":
            now = time.time()
            if now - last_print >= interval:
                last_print = now
                clear_screen()
                print(f"Tick      : {data['tick']}")
                print(f"Predators : {data['nb_predators']}")
                print(f"Preys     : {data['nb_preys']}")
                print(f"Grass     : {data['grass']}")
                print(f"Climate   : {'DROUGHT' if data['drought'] else 'NORMAL'}")
                print()
                print(f"H (energy active)    : {data['H']}")
                print(f"R (energy reproduce) : {data['R']}")
                print(f"Tick delay (seconds) : {data['tick_delay']:.2f}")
                print(f"Grass growth normal  : {data['grass_growth_normal']}")
                print(f"Grass growth drought : {data['grass_growth_drought']}")
                print()
                print(f"Avg predator energy  : {data['avg_pred_energy']:.2f}")
                print(f"Avg prey energy      : {data['avg_prey_energy']:.2f}")
                print()
                print(f"Pred births/deaths   : {data['pred_births']} / {data['pred_deaths']}")
                print(f"Prey births/deaths   : {data['prey_births']} / {data['prey_deaths']}")
                print()
                print("Commands: q,d,h,j,r,f,p,o,+,-,g,b,y,n")

    stop_event.set()

    for p in individuals:
        p.terminate()
    env_process.join()


if __name__ == "__main__":
    main()
