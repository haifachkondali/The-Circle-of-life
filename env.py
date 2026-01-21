# env.py
import multiprocessing as mp
import socket
import threading
import time
import signal
import json
from dataclasses import dataclass
from pathlib import Path

HOST = "127.0.0.1"
PORT = 50000

CONFIG_PATH = Path("config.json")

# ------------------ Chargement config ------------------ #

def load_config():
    if CONFIG_PATH.exists():
        with open(CONFIG_PATH, "r", encoding="utf-8") as f:
            return json.load(f)
    # valeurs par défaut de secours
    return {
        "defaults": {
            "H": 5,
            "R": 15,
            "initial_grass": 100,
            "tick_delay": 0.5,
            "grass_growth_normal": 2,
            "grass_growth_drought": -1
        }
    }

CONFIG = load_config()
DEFAULTS = CONFIG.get("defaults", {})

# Seuils d'énergie (configurables)
H_THRESHOLD = mp.Value('i', int(DEFAULTS.get("H", 5)))
R_THRESHOLD = mp.Value('i', int(DEFAULTS.get("R", 15)))

# Populations et herbe
nb_predators = mp.Value('i', 0)
nb_preys = mp.Value('i', 0)
grass = mp.Value('i', int(DEFAULTS.get("initial_grass", 100)))

# Climat et contrôle
drought_flag = mp.Value('i', 0)   # 0 = normal, 1 = sécheresse
running = mp.Value('i', 1)        # 1 = tourne, 0 = stop

# Vitesse de la simulation (sleep de env_loop)
tick_delay = mp.Value('d', float(DEFAULTS.get("tick_delay", 0.5)))

# Stats énergies et cumulées
total_predator_energy = mp.Value('d', 0.0)
total_prey_energy = mp.Value('d', 0.0)

total_predator_births = mp.Value('i', 0)
total_prey_births = mp.Value('i', 0)
total_predator_deaths = mp.Value('i', 0)
total_prey_deaths = mp.Value('i', 0)

# Message queues : env <-> display
to_display = mp.Queue()
from_display = mp.Queue()


@dataclass
class EnvConfig:
    grass_growth_normal: int = int(DEFAULTS.get("grass_growth_normal", 2))
    grass_growth_drought: int = int(DEFAULTS.get("grass_growth_drought", -1))


env_config = EnvConfig()

# ------------------ Signaux ------------------ #

def handle_drought_signal(signum, frame):
    with drought_flag.get_lock():
        drought_flag.value = 1 - drought_flag.value

# ------------------ Socket server ------------------ #

def env_socket_server():
    """Serveur TCP pour predators/preys."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        s.bind((HOST, PORT))
        s.listen()
        s.settimeout(1.0)

        while running.value == 1:
            try:
                conn, addr = s.accept()
            except socket.timeout:
                continue
            t = threading.Thread(target=handle_client, args=(conn,))
            t.daemon = True
            t.start()


def handle_client(conn: socket.socket):
    """Protocole simple avec predators/preys."""
    with conn:
        conn.settimeout(1.0)
        try:
            hello = conn.recv(1024).decode().strip()
        except socket.timeout:
            return

        # hello: "TYPE predator ENERGY 10" ou "TYPE prey ENERGY 8"
        kind = None
        energy = None
        if hello.startswith("TYPE"):
            parts = hello.split()
            if len(parts) >= 2:
                kind = parts[1]
            if "ENERGY" in parts:
                idx = parts.index("ENERGY")
                if idx + 1 < len(parts):
                    try:
                        energy = float(parts[idx + 1])
                    except ValueError:
                        energy = None

        if kind == "predator":
            with nb_predators.get_lock():
                nb_predators.value += 1
            if energy is not None:
                with total_predator_energy.get_lock():
                    total_predator_energy.value += energy
        elif kind == "prey":
            with nb_preys.get_lock():
                nb_preys.value += 1
            if energy is not None:
                with total_prey_energy.get_lock():
                    total_prey_energy.value += energy

        while running.value == 1:
            try:
                data = conn.recv(1024)
            except socket.timeout:
                continue
            if not data:
                break
            msg = data.decode().strip()
            parts = msg.split()

            if parts[0] == "EAT_PREY":
                with nb_preys.get_lock():
                    if nb_preys.value > 0:
                        nb_preys.value -= 1

            elif parts[0] == "EAT_GRASS":
                with grass.get_lock():
                    if grass.value > 0:
                        grass.value -= 1

            elif parts[0] == "BORN_PREDATOR":
                energy_child = float(parts[2]) if len(parts) >= 3 else 10.0
                with nb_predators.get_lock():
                    nb_predators.value += 1
                with total_predator_energy.get_lock():
                    total_predator_energy.value += energy_child
                with total_predator_births.get_lock():
                    total_predator_births.value += 1

            elif parts[0] == "BORN_PREY":
                energy_child = float(parts[2]) if len(parts) >= 3 else 8.0
                with nb_preys.get_lock():
                    nb_preys.value += 1
                with total_prey_energy.get_lock():
                    total_prey_energy.value += energy_child
                with total_prey_births.get_lock():
                    total_prey_births.value += 1

            elif parts[0] == "UPDATE_ENERGY_PREDATOR":
                new_e = float(parts[1])
                with total_predator_energy.get_lock():
                    total_predator_energy.value += new_e  # approx

            elif parts[0] == "UPDATE_ENERGY_PREY":
                new_e = float(parts[1])
                with total_prey_energy.get_lock():
                    total_prey_energy.value += new_e  # approx

            elif parts[0] == "DIE_PREDATOR":
                last_e = float(parts[2]) if len(parts) >= 3 else 0.0
                with nb_predators.get_lock():
                    if nb_predators.value > 0:
                        nb_predators.value -= 1
                with total_predator_energy.get_lock():
                    total_predator_energy.value -= last_e
                with total_predator_deaths.get_lock():
                    total_predator_deaths.value += 1

            elif parts[0] == "DIE_PREY":
                last_e = float(parts[2]) if len(parts) >= 3 else 0.0
                with nb_preys.get_lock():
                    if nb_preys.value > 0:
                        nb_preys.value -= 1
                with total_prey_energy.get_lock():
                    total_prey_energy.value -= last_e
                with total_prey_deaths.get_lock():
                    total_prey_deaths.value += 1

            elif parts[0] == "BYE":
                break

# ------------------ Boucle principale ------------------ #

def env_loop():
    signal.signal(signal.SIGUSR1, handle_drought_signal)

    tick = 0
    while running.value == 1:
        tick += 1

        # Croissance de l'herbe
        with grass.get_lock():
            if drought_flag.value == 0:
                grass.value += env_config.grass_growth_normal
            else:
                grass.value += env_config.grass_growth_drought
                if grass.value < 0:
                    grass.value = 0

        # Moyennes d'énergie
        with nb_predators.get_lock(), total_predator_energy.get_lock():
            avg_pred_energy = (
                total_predator_energy.value / nb_predators.value
                if nb_predators.value > 0 else 0.0
            )
        with nb_preys.get_lock(), total_prey_energy.get_lock():
            avg_prey_energy = (
                total_prey_energy.value / nb_preys.value
                if nb_preys.value > 0 else 0.0
            )

        state = {
            "tick": tick,
            "nb_predators": nb_predators.value,
            "nb_preys": nb_preys.value,
            "grass": grass.value,
            "drought": bool(drought_flag.value),
            "H": H_THRESHOLD.value,
            "R": R_THRESHOLD.value,
            "tick_delay": tick_delay.value,
            "grass_growth_normal": env_config.grass_growth_normal,
            "grass_growth_drought": env_config.grass_growth_drought,
            "avg_pred_energy": avg_pred_energy,
            "avg_prey_energy": avg_prey_energy,
            "pred_births": total_predator_births.value,
            "prey_births": total_prey_births.value,
            "pred_deaths": total_predator_deaths.value,
            "prey_deaths": total_prey_deaths.value,
        }
        to_display.put(("STATE", state))

        # Commandes venant de display
        try:
            cmd, data = from_display.get_nowait()
        except Exception:
            cmd, data = None, None

        if cmd == "STOP":
            with running.get_lock():
                running.value = 0

        elif cmd == "TOGGLE_DROUGHT":
            with drought_flag.get_lock():
                drought_flag.value = 1 - drought_flag.value

        elif cmd == "INC_H":
            with H_THRESHOLD.get_lock():
                H_THRESHOLD.value += 1

        elif cmd == "DEC_H":
            with H_THRESHOLD.get_lock():
                H_THRESHOLD.value = max(0, H_THRESHOLD.value - 1)

        elif cmd == "INC_R":
            with R_THRESHOLD.get_lock():
                R_THRESHOLD.value += 1

        elif cmd == "DEC_R":
            with R_THRESHOLD.get_lock():
                R_THRESHOLD.value = max(H_THRESHOLD.value, R_THRESHOLD.value - 1)

        elif cmd == "ADD_PREDATOR":
            with nb_predators.get_lock():
                nb_predators.value += 1

        elif cmd == "ADD_PREY":
            with nb_preys.get_lock():
                nb_preys.value += 1

        elif cmd == "FASTER":
            with tick_delay.get_lock():
                tick_delay.value = max(0.1, tick_delay.value * 0.8)

        elif cmd == "SLOWER":
            with tick_delay.get_lock():
                tick_delay.value = tick_delay.value * 1.25

        elif cmd == "INC_GRASS_NORMAL":
            env_config.grass_growth_normal += 1

        elif cmd == "DEC_GRASS_NORMAL":
            env_config.grass_growth_normal -= 1

        elif cmd == "INC_GRASS_DROUGHT":
            env_config.grass_growth_drought += 1

        elif cmd == "DEC_GRASS_DROUGHT":
            env_config.grass_growth_drought -= 1

        time.sleep(tick_delay.value)

    to_display.put(("END", None))


def start_env():
    server_thread = threading.Thread(target=env_socket_server, daemon=True)
    server_thread.start()
    env_loop()


if __name__ == "__main__":
    start_env()
