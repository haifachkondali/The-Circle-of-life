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

import env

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
    os.system("cls" if os.name == "nt" else "clear")


def input_thread(stop_event, from_display):
    """Listens for user commands without blocking the main display loop."""
    while not stop_event.is_set():
        try:
            # Simple non-blocking input attempt structure
            cmd = input().strip().lower()
        except (EOFError, KeyboardInterrupt):
            from_display.put(("STOP", None))
            stop_event.set()
            break
        
        if not cmd: continue

        if cmd == "q": 
            from_display.put(("STOP", None))
            stop_event.set()
        elif cmd == "d": from_display.put(("TOGGLE_DROUGHT", None))
        elif cmd == "h": from_display.put(("INC_H", None))
        elif cmd == "j": from_display.put(("DEC_H", None))
        elif cmd == "r": from_display.put(("INC_R", None))
        elif cmd == "f": from_display.put(("DEC_R", None))
        elif cmd == "p": from_display.put(("ADD_PREDATOR", None))
        elif cmd == "o": from_display.put(("ADD_PREY", None))
        elif cmd == "+": from_display.put(("FASTER", None))
        elif cmd == "-": from_display.put(("SLOWER", None))
        elif cmd == "g": from_display.put(("INC_GRASS_NORMAL", None))
        elif cmd == "b": from_display.put(("DEC_GRASS_NORMAL", None))
        elif cmd == "y": from_display.put(("INC_GRASS_DROUGHT", None))
        elif cmd == "n": from_display.put(("DEC_GRASS_DROUGHT", None))


def choose_initial_counts():
    all_scenarios = list(SCENARIOS.keys())
    print("Available scenarios:", ", ".join(all_scenarios + ["random"]))
    while True:
        try:
            scenario = input(f"Scenario [{DEFAULT_SCENARIO}/random]: ").strip()
        except: sys.exit(0)
        
        if not scenario: scenario = DEFAULT_SCENARIO
        if scenario == "random":
            return random.randint(1, 8), random.randint(5, 20)
        if scenario in SCENARIOS:
            cfg = SCENARIOS[scenario]
            return int(cfg.get("predators", 5)), int(cfg.get("preys", 20))
        print(f"Unknown scenario. Choose: {all_scenarios}")


def start_individuals():
    procs = []
    nb_pred, nb_prey = choose_initial_counts()
    for _ in range(nb_pred):
        procs.append(subprocess.Popen([sys.executable, "predator.py"]))
    for _ in range(nb_prey):
        procs.append(subprocess.Popen([sys.executable, "prey.py"]))
    return procs


def main():
    env_process = mp.Process(target=env.start_env)
    env_process.start()
    
    time.sleep(1.0)
    individuals = start_individuals()

    stop_event = threading.Event()
    t_in = threading.Thread(target=input_thread, args=(stop_event, env.from_display), daemon=True)
    t_in.start()

    last_print = 0.0
    interval = 1.0

    print("Simulation started...")

    try:
        while True:
            if stop_event.is_set(): break

            try:
                msg, data = env.to_display.get(timeout=0.1)
            except: continue

            if msg == "END":
                print("\nReceived END signal from Environment.")
                break

            if msg == "STATE":
                now = time.time()
                if now - last_print >= interval:
                    last_print = now
                    clear_screen()
                    
                    # --- CONFIGURATION ---
                    BOX_WIDTH = 62  # Total width of the box
                    INNER_WIDTH = BOX_WIDTH - 4  # Text area width

                    def print_row(text):
                        """Prints a row with robust manual padding."""
                        visual_len = 0
                        for char in text:
                            # These emojis are visually 2 spaces wide
                            if char in ["🦁", "🦓", "🌱", "☀️","🌧️"]:
                                visual_len += 2
                            # The variation selector often follows cloud/sun but has 0 width if merged
                            elif char == '\ufe0f': 
                                pass
                            else:
                                visual_len += 1
                        
                        padding = max(0, INNER_WIDTH - visual_len)
                        # We construct the string manually with spaces
                        print(f"║ {text}{' ' * padding} ║")

                    def print_sep():
                        print("╠" + "═" * (BOX_WIDTH - 2) + "╣")

                    def print_top(title):
                        dash_len = (BOX_WIDTH - 2 - len(title) - 2) // 2
                        dashes = "═" * dash_len
                        extra = "═" if (len(title) % 2 != 0) else ""
                        print(f"╔{dashes} {title} {dashes}{extra}╗")

                    def print_bot():
                        print("╚" + "═" * (BOX_WIDTH - 2) + "╝")

                    # --- DRAWING DASHBOARD ---
                    print_top("THE CIRCLE OF LIFE")
                    
                    # 1. Tick
                    fast_txt = "(FAST)" if data['tick_delay'] < 0.3 else ""
                    print_row(f"TICK: {data['tick']:<6} | DELAY: {data['tick_delay']:.2f}s {fast_txt}")
                    
                    print_sep()
                    
                    # 2. Populations
                    p_bar = "█" * min(15, data['nb_predators'])
                    pr_bar = "▒" * min(15, data['nb_preys'])
                    g_bar = "░" * min(15, int(data['grass'] / 5))
                    
                    print_row(f"🦁 PREDATORS : {data['nb_predators']:<3} {p_bar}")
                    print_row(f"🦓 PREYS     : {data['nb_preys']:<3} {pr_bar}")
                    print_row(f"🌱 GRASS     : {data['grass']:<3} {g_bar}")
                    
                    print_sep()
                    
                    # 3. Climate
                    clim = "DROUGHT ☀️ " if data['drought'] else "NORMAL 🌧️  "
                    print_row(f"CLIMATE: {clim}")
                    print_row(f"Growth -> Normal: {data['grass_growth_normal']:<2} | Drought: {data['grass_growth_drought']:<2}")
                    
                    print_sep()
                    
                    # 4. Stats
                    print_row(f"Avg Energy   : 🦁 {data['avg_pred_energy']:<5.1f} | 🦓 {data['avg_prey_energy']:<5.1f}")
                    print_row(f"Births/Deaths: 🦁 {data['pred_births']}/{data['pred_deaths']}   | 🦓 {data['prey_births']}/{data['prey_deaths']}")
                    
                    print_sep()
                    
                    # 5. Parameters
                    print_row(f"[H] Hunger Thresh : {data['H']:<3} | [R] Reprod Thresh : {data['R']:<3}")
                    
                    print_bot()
                    print(f" [CMD] Quit:q | Drought:d | Speed:+/- | Add:p/o | H:h/j | R:r/f")
                    print(" Enter command: ", end="", flush=True)

    except KeyboardInterrupt:
        print("\n[!] KeyboardInterrupt caught.")
        env.from_display.put(("STOP", None))
        stop_event.set()

    finally:
        print("Cleaning up...")
        for p in individuals: p.terminate()
        
        if env_process.is_alive():
            env_process.join(timeout=3.0)
            if env_process.is_alive(): env_process.terminate()
        
        print("Bye! 👋")

if __name__ == "__main__":
    main()