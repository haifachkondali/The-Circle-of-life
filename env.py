# env.py
import multiprocessing as mp
from multiprocessing import shared_memory
import struct
import sys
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

# ------------------ Shared Memory Config ------------------ #
SHARED_MEM_NAME = "CircleOfLife_Mem"
# We store 5 integers: H, R, nb_predators, nb_preys, grass
# 5 ints * 4 bytes = 20 bytes
MEM_SIZE = 20 

# ------------------ Configuration Loading ------------------ #

def load_config():
    if CONFIG_PATH.exists():
        with open(CONFIG_PATH, "r", encoding="utf-8") as f:
            return json.load(f)
    return {
        "defaults": {
            "H": 5, "R": 15, "initial_grass": 100,
            "tick_delay": 0.5, "grass_growth_normal": 2, "grass_growth_drought": -1
        }
    }

CONFIG = load_config()
DEFAULTS = CONFIG.get("defaults", {})

# Shared Values (Private to Env, but written to Shared Memory)
H_THRESHOLD = mp.Value('i', int(DEFAULTS.get("H", 5)))
R_THRESHOLD = mp.Value('i', int(DEFAULTS.get("R", 15)))
nb_predators = mp.Value('i', 0)
nb_preys = mp.Value('i', 0)
grass = mp.Value('i', int(DEFAULTS.get("initial_grass", 100)))

# Control Flags
drought_flag = mp.Value('i', 0)   # 0 = normal, 1 = drought
running = mp.Value('i', 1)        # 1 = running, 0 = stop
tick_delay = mp.Value('d', float(DEFAULTS.get("tick_delay", 0.5)))

# Statistics
total_predator_energy = mp.Value('d', 0.0)
total_prey_energy = mp.Value('d', 0.0)
total_predator_births = mp.Value('i', 0)
total_prey_births = mp.Value('i', 0)
total_predator_deaths = mp.Value('i', 0)
total_prey_deaths = mp.Value('i', 0)

# Queues
to_display = mp.Queue()
from_display = mp.Queue()

@dataclass
class EnvConfig:
    grass_growth_normal: int = int(DEFAULTS.get("grass_growth_normal", 2))
    grass_growth_drought: int = int(DEFAULTS.get("grass_growth_drought", -1))

env_config = EnvConfig()

# ------------------ Helper Functions ------------------ #

def create_shared_memory():
    """Creates the shared memory block, cleaning up old ones if needed."""
    try:
        sm = shared_memory.SharedMemory(name=SHARED_MEM_NAME, create=False)
        sm.unlink()
    except FileNotFoundError:
        pass

    sm = shared_memory.SharedMemory(name=SHARED_MEM_NAME, create=True, size=MEM_SIZE)
    return sm

def handle_drought_signal(signum, frame):
    with drought_flag.get_lock():
        drought_flag.value = 1 - drought_flag.value

# ------------------ Socket Server ------------------ #

def env_socket_server():
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        s.bind((HOST, PORT))
        s.listen()
        s.settimeout(1.0)

        while running.value == 1:
            try:
                conn, addr = s.accept()
                t = threading.Thread(target=handle_client, args=(conn,))
                t.daemon = True
                t.start()
            except socket.timeout:
                continue

def handle_client(conn: socket.socket):
    with conn:
        conn.settimeout(1.0)
        try:
            hello = conn.recv(1024).decode().strip()
        except socket.timeout:
            return

        # Registration logic
        kind, energy = None, None
        if hello.startswith("TYPE"):
            parts = hello.split()
            if len(parts) >= 2: kind = parts[1]
            if "ENERGY" in parts:
                try: energy = float(parts[parts.index("ENERGY") + 1])
                except: energy = None

        if kind == "predator":
            with nb_predators.get_lock(): nb_predators.value += 1
            if energy: 
                with total_predator_energy.get_lock(): total_predator_energy.value += energy
        elif kind == "prey":
            with nb_preys.get_lock(): nb_preys.value += 1
            if energy:
                with total_prey_energy.get_lock(): total_prey_energy.value += energy

        # Command loop
        while running.value == 1:
            try:
                data = conn.recv(1024)
                if not data: break
                parts = data.decode().strip().split()
                if not parts: continue
                
                cmd = parts[0]

                if cmd == "EAT_PREY":
                    with nb_preys.get_lock():
                        if nb_preys.value > 0: 
                            nb_preys.value -= 1
                            # FIX 1: Count eaten prey as a death
                            with total_prey_deaths.get_lock():
                                total_prey_deaths.value += 1

                elif cmd == "EAT_GRASS":
                    with grass.get_lock():
                        if grass.value > 0: grass.value -= 1
                elif cmd == "BORN_PREDATOR":
                    e = float(parts[2]) if len(parts) >= 3 else 10.0
                    with nb_predators.get_lock(): nb_predators.value += 1
                    with total_predator_energy.get_lock(): total_predator_energy.value += e
                    with total_predator_births.get_lock(): total_predator_births.value += 1
                elif cmd == "BORN_PREY":
                    e = float(parts[2]) if len(parts) >= 3 else 8.0
                    with nb_preys.get_lock(): nb_preys.value += 1
                    with total_prey_energy.get_lock(): total_prey_energy.value += e
                    with total_prey_births.get_lock(): total_prey_births.value += 1
                elif cmd == "UPDATE_ENERGY_PREDATOR":
                    with total_predator_energy.get_lock(): total_predator_energy.value += float(parts[1])
                elif cmd == "UPDATE_ENERGY_PREY":
                    with total_prey_energy.get_lock(): total_prey_energy.value += float(parts[1])
                elif cmd == "DIE_PREDATOR":
                    last_e = float(parts[2]) if len(parts) >= 3 else 0.0
                    with nb_predators.get_lock(): 
                        if nb_predators.value > 0: nb_predators.value -= 1
                    with total_predator_energy.get_lock(): total_predator_energy.value -= last_e
                    with total_predator_deaths.get_lock(): total_predator_deaths.value += 1
                elif cmd == "DIE_PREY":
                    last_e = float(parts[2]) if len(parts) >= 3 else 0.0
                    with nb_preys.get_lock():
                        if nb_preys.value > 0: nb_preys.value -= 1
                    with total_prey_energy.get_lock(): total_prey_energy.value -= last_e
                    with total_prey_deaths.get_lock(): total_prey_deaths.value += 1
                elif cmd == "BYE":
                    break
            except (socket.timeout, IndexError, ValueError):
                continue

# ------------------ Main Loop ------------------ #

def env_loop():
    signal.signal(signal.SIGUSR1, handle_drought_signal)
    
    # Create the Whiteboard
    sm = create_shared_memory()

    try:
        tick = 0
        while running.value == 1:
            tick += 1

            # Logic: Grass Growth
            with grass.get_lock():
                growth = env_config.grass_growth_drought if drought_flag.value else env_config.grass_growth_normal
                grass.value = max(0, grass.value + growth)

            # Logic: Write to Whiteboard
            # Pack: H, R, Preds, Preys, Grass
            packed_data = struct.pack('iiiii', 
                H_THRESHOLD.value, R_THRESHOLD.value, 
                nb_predators.value, nb_preys.value, grass.value)
            sm.buf[:MEM_SIZE] = packed_data

            # Logic: Calculate Averages
            with nb_predators.get_lock(), total_predator_energy.get_lock():
                avg_pred = total_predator_energy.value / nb_predators.value if nb_predators.value > 0 else 0
            with nb_preys.get_lock(), total_prey_energy.get_lock():
                avg_prey = total_prey_energy.value / nb_preys.value if nb_preys.value > 0 else 0

            # Send State to Display
            state = {
                "tick": tick,
                "nb_predators": nb_predators.value, "nb_preys": nb_preys.value,
                "grass": grass.value, "drought": bool(drought_flag.value),
                "H": H_THRESHOLD.value, "R": R_THRESHOLD.value,
                "tick_delay": tick_delay.value,
                "grass_growth_normal": env_config.grass_growth_normal,
                "grass_growth_drought": env_config.grass_growth_drought,
                "avg_pred_energy": avg_pred, "avg_prey_energy": avg_prey,
                "pred_births": total_predator_births.value, "prey_births": total_prey_births.value,
                "pred_deaths": total_predator_deaths.value, "prey_deaths": total_prey_deaths.value,
            }
            to_display.put(("STATE", state))

            # Handle Commands from Display
            try:
                cmd, _ = from_display.get_nowait()
            except:
                cmd = None

            if cmd == "STOP": 
                with running.get_lock(): running.value = 0
            elif cmd == "TOGGLE_DROUGHT": 
                with drought_flag.get_lock(): drought_flag.value = 1 - drought_flag.value
            elif cmd == "INC_H": 
                with H_THRESHOLD.get_lock(): H_THRESHOLD.value += 1
            elif cmd == "DEC_H": 
                with H_THRESHOLD.get_lock(): H_THRESHOLD.value = max(0, H_THRESHOLD.value - 1)
            elif cmd == "INC_R": 
                with R_THRESHOLD.get_lock(): R_THRESHOLD.value += 1
            elif cmd == "DEC_R": 
                with R_THRESHOLD.get_lock(): R_THRESHOLD.value = max(H_THRESHOLD.value, R_THRESHOLD.value - 1)
            
            elif cmd == "ADD_PREDATOR":
                with nb_predators.get_lock(): 
                    nb_predators.value += 1
                # FIX 2: Count manual add as birth
                with total_predator_births.get_lock():
                    total_predator_births.value += 1

            elif cmd == "ADD_PREY":
                with nb_preys.get_lock(): 
                    nb_preys.value += 1
                # FIX 2: Count manual add as birth
                with total_prey_births.get_lock():
                    total_prey_births.value += 1

            elif cmd == "FASTER":
                with tick_delay.get_lock(): tick_delay.value = max(0.1, tick_delay.value * 0.8)
            elif cmd == "SLOWER":
                with tick_delay.get_lock(): tick_delay.value *= 1.25
            elif cmd == "INC_GRASS_NORMAL": env_config.grass_growth_normal += 1
            elif cmd == "DEC_GRASS_NORMAL": env_config.grass_growth_normal -= 1
            elif cmd == "INC_GRASS_DROUGHT": env_config.grass_growth_drought += 1
            elif cmd == "DEC_GRASS_DROUGHT": env_config.grass_growth_drought -= 1

            time.sleep(tick_delay.value)
        
        to_display.put(("END", None))

    finally:
        # CLEANUP
        sm.close()
        try:
            sm.unlink()
            print("Shared memory unlinked successfully.")
        except FileNotFoundError:
            print("Shared memory was already unlinked.")

def start_env():
    t = threading.Thread(target=env_socket_server, daemon=True)
    t.start()
    env_loop()

if __name__ == "__main__":
    start_env()