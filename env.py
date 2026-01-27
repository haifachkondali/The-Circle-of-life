# env.py
import os
import socket
import threading
import time
import signal
import sysv_ipc
import multiprocessing as mp
import random  # ✅ NEW

from ipc_sysv import (
    Whiteboard, wb_pack,
    WHITEBOARD_SIZE,
    create_or_replace_shared_memory,
    create_or_replace_semaphore,
    create_or_replace_message_queue,
    MQ_ENV_TO_DISPLAY_KEY, MQ_DISPLAY_TO_ENV_KEY,
    mq_send_json, mq_recv_json,
)

HOST = "127.0.0.1"
PORT = 50000

# --- Parameters (modifiable by display) ---
H_THRESHOLD = mp.Value('i', 5)
R_THRESHOLD = mp.Value('i', 15)
tick_delay = mp.Value('d', 0.5)

grass = mp.Value('i', 100)
grass_growth_normal = mp.Value('i', 2)
grass_growth_drought = mp.Value('i', -1)

# --- Populations / stats ---
nb_predators = mp.Value('i', 0)
nb_preys = mp.Value('i', 0)
active_preys = mp.Value('i', 0)  # ✅ only active preys can be predated

total_predator_energy = mp.Value('d', 0.0)
total_prey_energy = mp.Value('d', 0.0)

pred_births = mp.Value('i', 0)
prey_births = mp.Value('i', 0)
pred_deaths = mp.Value('i', 0)
prey_deaths = mp.Value('i', 0)

drought_flag = mp.Value('i', 0)
running = mp.Value('i', 1)

# SysV objects (created in env)
shm = None
sem = None
mq_to_display = None
mq_from_display = None

# ✅ Registry des preys réelles connectées (PID -> session)
# session = {"conn": socket, "active": bool, "killing": bool}
prey_sessions = {}
prey_sessions_lock = threading.Lock()


# -------------------- SIGNAL --------------------
def handle_drought_signal(signum, frame):
    with drought_flag.get_lock():
        drought_flag.value = 1 - drought_flag.value


# -------------------- PREY REGISTRY HELPERS --------------------
def register_prey(pid: int, conn: socket.socket):
    with prey_sessions_lock:
        prey_sessions[pid] = {"conn": conn, "active": False, "killing": False}


def unregister_prey(pid: int):
    with prey_sessions_lock:
        prey_sessions.pop(pid, None)


def set_prey_active(pid: int, is_active: bool):
    with prey_sessions_lock:
        sess = prey_sessions.get(pid)
        if sess is None:
            return
        sess["active"] = bool(is_active)
        if not is_active:
            # si elle devient passive, on annule un éventuel "killing" bloqué
            sess["killing"] = False


def pick_active_prey_to_kill():
    """
    ✅ NEW: Choisit aléatoirement une prey ACTIVE non déjà en cours de kill.
    Retourne (pid, conn) ou (None, None).
    """
    with prey_sessions_lock:
        candidates = [
            (pid, sess["conn"])
            for pid, sess in prey_sessions.items()
            if sess.get("active") and not sess.get("killing")
        ]

        if not candidates:
            return None, None

        victim_pid, victim_conn = random.choice(candidates)

        sess = prey_sessions.get(victim_pid)
        if sess:
            sess["killing"] = True
            sess["active"] = False  # évite double sélection

        return victim_pid, victim_conn


# -------------------- SOCKET SERVER --------------------
def env_socket_server():
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        s.bind((HOST, PORT))
        s.listen()
        s.settimeout(1.0)

        while running.value == 1:
            try:
                conn, _ = s.accept()
                t = threading.Thread(target=handle_client, args=(conn,), daemon=True)
                t.start()
            except socket.timeout:
                continue


def handle_client(conn: socket.socket):
    """
    Protocol (lines):
      TYPE predator PID <pid> ENERGY <e>
      TYPE prey     PID <pid> ENERGY <e>

    predator -> env:
      UPDATE_ENERGY_PREDATOR <delta>
      EAT_PREY
      DIE_PREDATOR ENERGY <last_e>
      BYE

    prey -> env:
      SET_ACTIVE_PREY 0/1
      UPDATE_ENERGY_PREY <delta>
      EAT_GRASS
      DIE_PREY ENERGY <last_e>
      BYE

    env -> predator:
      EAT_OK / EAT_FAIL

    env -> prey:
      KILL
    """
    kind = None
    pid = None
    is_active_prey = False

    with conn:
        f = conn.makefile("r", encoding="utf-8", newline="\n")

        # handshake
        hello = f.readline()
        if not hello:
            return

        parts = hello.strip().split()
        if len(parts) >= 2 and parts[0] == "TYPE":
            kind = parts[1]

        if "PID" in parts:
            try:
                pid = int(parts[parts.index("PID") + 1])
            except Exception:
                pid = None

        energy = None
        if "ENERGY" in parts:
            try:
                energy = float(parts[parts.index("ENERGY") + 1])
            except Exception:
                energy = None

        # register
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

            if pid is not None:
                register_prey(pid, conn)

        # loop
        while running.value == 1:
            line = f.readline()
            if not line:
                break
            parts = line.strip().split()
            if not parts:
                continue

            cmd = parts[0]

            try:
                if cmd == "SET_ACTIVE_PREY":
                    if kind == "prey":
                        val = int(parts[1])

                        if val == 1 and not is_active_prey:
                            is_active_prey = True
                            with active_preys.get_lock():
                                active_preys.value += 1
                        elif val == 0 and is_active_prey:
                            is_active_prey = False
                            with active_preys.get_lock():
                                if active_preys.value > 0:
                                    active_preys.value -= 1

                        if pid is not None:
                            set_prey_active(pid, val == 1)

                elif cmd == "EAT_PREY":
                    victim_pid, victim_conn = pick_active_prey_to_kill()

                    ok = False
                    if victim_conn is not None:
                        try:
                            victim_conn.sendall(b"KILL\n")
                            ok = True
                        except Exception:
                            # ✅ NEW: socket morte => on enlève cette prey du registre
                            if victim_pid is not None:
                                unregister_prey(victim_pid)
                            ok = False

                    # ACK au predator
                    try:
                        conn.sendall(b"EAT_OK\n" if ok else b"EAT_FAIL\n")
                    except Exception:
                        pass

                    # ⚠️ On ne décrémente pas nb_preys ici:
                    # c’est la prey qui enverra DIE_PREY après avoir reçu KILL.

                elif cmd == "EAT_GRASS":
                    with grass.get_lock():
                        if grass.value > 0:
                            grass.value -= 1

                elif cmd == "BORN_PREDATOR":
                    child_e = float(parts[2]) if len(parts) >= 3 else 10.0
                    with nb_predators.get_lock():
                        nb_predators.value += 1
                    with total_predator_energy.get_lock():
                        total_predator_energy.value += child_e
                    with pred_births.get_lock():
                        pred_births.value += 1

                elif cmd == "BORN_PREY":
                    child_e = float(parts[2]) if len(parts) >= 3 else 8.0
                    with nb_preys.get_lock():
                        nb_preys.value += 1
                    with total_prey_energy.get_lock():
                        total_prey_energy.value += child_e
                    with prey_births.get_lock():
                        prey_births.value += 1

                elif cmd == "UPDATE_ENERGY_PREDATOR":
                    with total_predator_energy.get_lock():
                        total_predator_energy.value += float(parts[1])

                elif cmd == "UPDATE_ENERGY_PREY":
                    with total_prey_energy.get_lock():
                        total_prey_energy.value += float(parts[1])

                elif cmd == "DIE_PREDATOR":
                    last_e = float(parts[2]) if len(parts) >= 3 else 0.0
                    with nb_predators.get_lock():
                        if nb_predators.value > 0:
                            nb_predators.value -= 1
                    with total_predator_energy.get_lock():
                        total_predator_energy.value -= last_e
                    with pred_deaths.get_lock():
                        pred_deaths.value += 1

                elif cmd == "DIE_PREY":
                    last_e = float(parts[2]) if len(parts) >= 3 else 0.0
                    with nb_preys.get_lock():
                        if nb_preys.value > 0:
                            nb_preys.value -= 1
                    with total_prey_energy.get_lock():
                        total_prey_energy.value -= last_e
                    with prey_deaths.get_lock():
                        prey_deaths.value += 1

                    if kind == "prey" and is_active_prey:
                        is_active_prey = False
                        with active_preys.get_lock():
                            if active_preys.value > 0:
                                active_preys.value -= 1

                    if kind == "prey" and pid is not None:
                        unregister_prey(pid)

                elif cmd == "BYE":
                    break

            except (IndexError, ValueError):
                continue

        # disconnect cleanup
        if kind == "prey" and is_active_prey:
            with active_preys.get_lock():
                if active_preys.value > 0:
                    active_preys.value -= 1
        if kind == "prey" and pid is not None:
            unregister_prey(pid)


# -------------------- MAIN LOOP --------------------
def env_loop():
    global shm, sem, mq_to_display, mq_from_display

    signal.signal(signal.SIGUSR1, handle_drought_signal)

    shm = create_or_replace_shared_memory()
    sem = create_or_replace_semaphore()

    mq_to_display = create_or_replace_message_queue(MQ_ENV_TO_DISPLAY_KEY)
    mq_from_display = create_or_replace_message_queue(MQ_DISPLAY_TO_ENV_KEY)

    pid = os.getpid()
    tick = 0

    t = threading.Thread(target=env_socket_server, daemon=True)
    t.start()

    try:
        while running.value == 1:
            tick += 1

            with grass.get_lock(), drought_flag.get_lock():
                growth = grass_growth_drought.value if drought_flag.value else grass_growth_normal.value
                grass.value = max(0, grass.value + growth)

            wb = Whiteboard(
                H=H_THRESHOLD.value,
                R=R_THRESHOLD.value,
                nb_predators=nb_predators.value,
                nb_preys=nb_preys.value,
                grass=grass.value,
                drought=drought_flag.value
            )

            sem.acquire()
            try:
                shm.write(wb_pack(wb), offset=0)
            finally:
                sem.release()

            with nb_predators.get_lock(), total_predator_energy.get_lock():
                avg_pred = total_predator_energy.value / nb_predators.value if nb_predators.value > 0 else 0.0
            with nb_preys.get_lock(), total_prey_energy.get_lock():
                avg_prey = total_prey_energy.value / nb_preys.value if nb_preys.value > 0 else 0.0

            state = {
                "env_pid": pid,
                "tick": tick,
                "nb_predators": nb_predators.value,
                "nb_preys": nb_preys.value,
                "grass": grass.value,
                "drought": bool(drought_flag.value),
                "H": H_THRESHOLD.value,
                "R": R_THRESHOLD.value,
                "tick_delay": float(tick_delay.value),
                "grass_growth_normal": int(grass_growth_normal.value),
                "grass_growth_drought": int(grass_growth_drought.value),
                "avg_pred_energy": float(avg_pred),
                "avg_prey_energy": float(avg_prey),
                "pred_births": int(pred_births.value),
                "prey_births": int(prey_births.value),
                "pred_deaths": int(pred_deaths.value),
                "prey_deaths": int(prey_deaths.value),
            }
            mq_send_json(mq_to_display, {"msg": "STATE", "data": state}, mtype=1)

            try:
                cmd_obj, _ = mq_recv_json(mq_from_display, block=False)
                cmd = cmd_obj.get("cmd")
            except sysv_ipc.BusyError:
                cmd = None
            except Exception:
                cmd = None

            if cmd == "STOP":
                with running.get_lock():
                    running.value = 0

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
                with pred_births.get_lock():
                    pred_births.value += 1

            elif cmd == "ADD_PREY":
                with nb_preys.get_lock():
                    nb_preys.value += 1
                with prey_births.get_lock():
                    prey_births.value += 1

            elif cmd == "FASTER":
                with tick_delay.get_lock():
                    tick_delay.value = max(0.1, tick_delay.value * 0.8)
            elif cmd == "SLOWER":
                with tick_delay.get_lock():
                    tick_delay.value = tick_delay.value * 1.25

            elif cmd == "INC_GRASS_NORMAL":
                with grass_growth_normal.get_lock():
                    grass_growth_normal.value += 1
            elif cmd == "DEC_GRASS_NORMAL":
                with grass_growth_normal.get_lock():
                    grass_growth_normal.value -= 1

            elif cmd == "INC_GRASS_DROUGHT":
                with grass_growth_drought.get_lock():
                    grass_growth_drought.value += 1
            elif cmd == "DEC_GRASS_DROUGHT":
                with grass_growth_drought.get_lock():
                    grass_growth_drought.value -= 1

            time.sleep(float(tick_delay.value))

    finally:
        try:
            mq_send_json(mq_to_display, {"msg": "END"}, mtype=1)
        except Exception:
            pass

        try:
            shm.remove()
        except Exception:
            pass
        try:
            sem.remove()
        except Exception:
            pass
        try:
            mq_to_display.remove()
        except Exception:
            pass
        try:
            mq_from_display.remove()
        except Exception:
            pass


if __name__ == "__main__":
    env_loop()
