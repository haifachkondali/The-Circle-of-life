# display.py
import subprocess
import time
import threading
import os
import sys
import json
import random
import signal
from pathlib import Path

from ipc_sysv import (
    open_message_queue, MQ_ENV_TO_DISPLAY_KEY, MQ_DISPLAY_TO_ENV_KEY,
    mq_send_json, mq_recv_json
)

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


def choose_initial_counts():
    all_scenarios = list(SCENARIOS.keys())
    print("Available scenarios:", ", ".join(all_scenarios + ["random"]))
    while True:
        try:
            scenario = input(f"Scenario [{DEFAULT_SCENARIO}/random]: ").strip()
        except:
            sys.exit(0)

        if not scenario:
            scenario = DEFAULT_SCENARIO
        if scenario == "random":
            return random.randint(1, 8), random.randint(5, 20)
        if scenario in SCENARIOS:
            cfg = SCENARIOS[scenario]
            return int(cfg.get("predators", 5)), int(cfg.get("preys", 20))
        print(f"Unknown scenario. Choose: {all_scenarios}")


def spawn_predator(individuals):
    p = subprocess.Popen([sys.executable, "predator.py"])
    individuals.append(p)


def spawn_prey(individuals):
    p = subprocess.Popen([sys.executable, "prey.py"])
    individuals.append(p)


def start_individuals(individuals):
    nb_pred, nb_prey = choose_initial_counts()
    for _ in range(nb_pred):
        spawn_predator(individuals)
    for _ in range(nb_prey):
        spawn_prey(individuals)


def stop_everything(mq_from_display, stop_event):
    # STOP env
    try:
        mq_send_json(mq_from_display, {"cmd": "STOP"})
    except Exception:
        pass
    stop_event.set()


def input_thread(stop_event, mq_from_display, get_env_pid, individuals):
    while not stop_event.is_set():
        try:
            cmd = input().strip().lower()
        except (EOFError, KeyboardInterrupt):
            stop_everything(mq_from_display, stop_event)
            break

        if not cmd:
            continue

        if cmd == "q":
            stop_everything(mq_from_display, stop_event)

        elif cmd == "d":
            pid = get_env_pid()
            if pid:
                try:
                    os.kill(pid, signal.SIGUSR1)
                except Exception:
                    pass

        elif cmd == "h":
            mq_send_json(mq_from_display, {"cmd": "INC_H"})
        elif cmd == "j":
            mq_send_json(mq_from_display, {"cmd": "DEC_H"})
        elif cmd == "r":
            mq_send_json(mq_from_display, {"cmd": "INC_R"})
        elif cmd == "f":
            mq_send_json(mq_from_display, {"cmd": "DEC_R"})

        elif cmd == "p":
            spawn_predator(individuals)
        elif cmd == "o":
            spawn_prey(individuals)

        elif cmd == "+":
            mq_send_json(mq_from_display, {"cmd": "FASTER"})
        elif cmd == "-":
            mq_send_json(mq_from_display, {"cmd": "SLOWER"})
        elif cmd == "g":
            mq_send_json(mq_from_display, {"cmd": "INC_GRASS_NORMAL"})
        elif cmd == "b":
            mq_send_json(mq_from_display, {"cmd": "DEC_GRASS_NORMAL"})
        elif cmd == "y":
            mq_send_json(mq_from_display, {"cmd": "INC_GRASS_DROUGHT"})
        elif cmd == "n":
            mq_send_json(mq_from_display, {"cmd": "DEC_GRASS_DROUGHT"})


def terminate_individuals(individuals, gentle_timeout=1.0):
    # 1) terminate
    for p in individuals:
        try:
            if p.poll() is None:
                p.terminate()
        except Exception:
            pass

    # 2) wait a bit
    deadline = time.time() + gentle_timeout
    for p in individuals:
        try:
            remaining = max(0.0, deadline - time.time())
            if remaining > 0:
                p.wait(timeout=remaining)
        except Exception:
            pass

    # 3) kill if still alive
    for p in individuals:
        try:
            if p.poll() is None:
                p.kill()
        except Exception:
            pass


def main():
    print("Waiting for Environment (SysV MQ).")
    mq_to_display = open_message_queue(MQ_ENV_TO_DISPLAY_KEY, retries=None, delay=0.1)
    mq_from_display = open_message_queue(MQ_DISPLAY_TO_ENV_KEY, retries=None, delay=0.1)

    individuals = []
    start_individuals(individuals)

    stop_event = threading.Event()

    env_pid_holder = {"pid": None}

    def get_env_pid():
        return env_pid_holder["pid"]

    t_in = threading.Thread(
        target=input_thread,
        args=(stop_event, mq_from_display, get_env_pid, individuals),
        daemon=True
    )
    t_in.start()

    last_print = 0.0
    interval = 1.0

    print("Simulation started.")

    try:
        while True:
            # si q -> on attend END proprement
            if stop_event.is_set():
                # on attend END max 2s
                end_deadline = time.time() + 2.0
                while time.time() < end_deadline:
                    try:
                        obj, _ = mq_recv_json(mq_to_display, block=False)
                        if obj.get("msg") == "END":
                            break
                    except Exception:
                        time.sleep(0.05)
                break

            obj, _ = mq_recv_json(mq_to_display, block=True)
            msg = obj.get("msg")

            if msg == "END":
                print("\nReceived END signal from Environment.")
                break

            if msg == "STATE":
                data = obj["data"]
                env_pid_holder["pid"] = data.get("env_pid")

                now = time.time()
                if now - last_print >= interval:
                    last_print = now
                    clear_screen()

                    BOX_WIDTH = 62
                    INNER_WIDTH = BOX_WIDTH - 4

                    def print_row(text):
                        visual_len = 0
                        for char in text:
                            if char in ["🦁", "🦓", "🌱", "☀️", "🌧️"]:
                                visual_len += 2
                            elif char == '\ufe0f':
                                pass
                            else:
                                visual_len += 1
                        padding = max(0, INNER_WIDTH - visual_len)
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

                    print_top("THE CIRCLE OF LIFE")
                    fast_txt = "(FAST)" if data['tick_delay'] < 0.3 else ""
                    print_row(f"TICK: {data['tick']:<6} | DELAY: {data['tick_delay']:.2f}s {fast_txt}")
                    print_sep()

                    # ✅ NEW: actifs (si pas présent -> 0)
                    pred_active = int(data.get("nb_predators_active", 0))
                    prey_active = int(data.get("nb_preys_active", 0))

                    p_bar = "█" * min(15, data['nb_predators'])
                    pr_bar = "▒" * min(15, data['nb_preys'])
                    g_bar = "░" * min(15, int(data['grass'] / 5))

                    print_row(f"🦁 PREDATORS : {data['nb_predators']:<3} (act:{pred_active:<2}) {p_bar}")
                    print_row(f"🦓 PREYS     : {data['nb_preys']:<3} (act:{prey_active:<2}) {pr_bar}")
                    print_row(f"🌱 GRASS     : {data['grass']:<3} {g_bar}")
                    print_sep()

                    clim = "DROUGHT ☀️ " if data['drought'] else "NORMAL 🌧️  "
                    print_row(f"CLIMATE: {clim}")
                    print_row(f"Growth -> Normal: {data['grass_growth_normal']:<2} | Drought: {data['grass_growth_drought']:<2}")
                    print_sep()

                    # Averages (existing)
                    print_row(f"Avg Energy   : 🦁 {data['avg_pred_energy']:<5.1f} | 🦓 {data['avg_prey_energy']:<5.1f}")

                    # Min/Max energy
                    min_pred = data.get("min_pred_energy", 0.0)
                    max_pred = data.get("max_pred_energy", 0.0)
                    min_prey = data.get("min_prey_energy", 0.0)
                    max_prey = data.get("max_prey_energy", 0.0)
                    print_row(f"Min/Max Ener.: 🦁 {min_pred:>5.1f}/{max_pred:<5.1f} | 🦓 {min_prey:>5.1f}/{max_prey:<5.1f}")

                    print_row(f"Births/Deaths: 🦁 {data['pred_births']}/{data['pred_deaths']}   | 🦓 {data['prey_births']}/{data['prey_deaths']}")
                    print_sep()

                    print_row(f"[H] Hunger Thresh : {data['H']:<3} | [R] Reprod Thresh : {data['R']:<3}")
                    print_bot()
                    print(" [CMD] Quit:q | Drought:d | Speed:+/- | Add:p/o | H:h/j | R:r/f")
                    print(" Enter command: ", end="", flush=True)

    finally:
        print("\nCleaning up...")
        terminate_individuals(individuals, gentle_timeout=1.0)
        print("Bye! 👋")


if __name__ == "__main__":
    main()
