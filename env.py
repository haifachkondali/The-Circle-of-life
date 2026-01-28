# env.py
import os
import json
import socket
import threading
import time
import signal
import sysv_ipc
import multiprocessing as mp
import random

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

# ===================== STEP 3: load config.json (defaults) =====================
def _find_config_path() -> str:
    p1 = os.path.join(os.getcwd(), "config.json")
    if os.path.exists(p1):
        return p1
    return os.path.join(os.path.dirname(__file__), "config.json")


def _load_defaults_from_config(path: str) -> dict:
    defaults = {
        "H": 5,
        "R": 15,
        "initial_grass": 100,
        "tick_delay": 0.5,
        "grass_growth_normal": 2,
        "grass_growth_drought": -1,
    }
    try:
        with open(path, "r", encoding="utf-8") as f:
            raw = json.load(f)
        cfg = raw.get("defaults", {})
        if not isinstance(cfg, dict):
            cfg = {}
    except Exception:
        cfg = {}

    out = dict(defaults)
    for k in out:
        if k in cfg:
            out[k] = cfg[k]

    out["H"] = max(0, int(out["H"]))
    out["R"] = max(out["H"], int(out["R"]))
    out["initial_grass"] = max(0, int(out["initial_grass"]))
    out["tick_delay"] = max(0.01, float(out["tick_delay"]))
    out["grass_growth_normal"] = int(out["grass_growth_normal"])
    out["grass_growth_drought"] = int(out["grass_growth_drought"])
    return out


_CFG = _load_defaults_from_config(_find_config_path())
# ==============================================================================

# --- Parameters (modifiable by display) ---
H_THRESHOLD = mp.Value('i', _CFG["H"])
R_THRESHOLD = mp.Value('i', _CFG["R"])
tick_delay = mp.Value('d', _CFG["tick_delay"])

grass = mp.Value('i', _CFG["initial_grass"])
grass_growth_normal = mp.Value('i', _CFG["grass_growth_normal"])
grass_growth_drought = mp.Value('i', _CFG["grass_growth_drought"])

# --- Populations / stats ---
nb_predators = mp.Value('i', 0)
nb_preys = mp.Value('i', 0)
active_preys = mp.Value('i', 0)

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

_server_sock = None

prey_sessions = {}
prey_sessions_lock = threading.Lock()


def handle_drought_signal(signum, frame):
    with drought_flag.get_lock():
        drought_flag.value = 1 - drought_flag.value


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
            sess["killing"] = False


def pick_active_prey_to_kill():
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
            sess["active"] = False
        return victim_pid, victim_conn


def env_socket_server():
    global _server_sock
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        _server_sock = s
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        s.bind((HOST, PORT))
        s.listen()
        s.settimeout(1.0)

        while True:
            with running.get_lock():
                if running.value != 1:
                    break
            try:
                conn, _ = s.accept()
                t = threading.Thread(target=handle_client, args=(conn,), daemon=True)
                t.start()
            except socket.timeout:
                continue
            except OSError:
                break


def _safe_readline(f):
    """
    Python 3.12 + makefile + timeout => peut lever:
      - socket.timeout
      - OSError("cannot read from timed out object")
      - ConnectionResetError
    On normalise:
      - return None : "pas de ligne (timeout), continue"
      - return ""   : EOF
      - return "..." : ligne ok
      - raise : autre erreur -> stop
    """
    try:
        return f.readline()
    except socket.timeout:
        return None
    except ConnectionResetError:
        return ""
    except OSError as e:
        msg = str(e).lower()
        if "timed out" in msg:
            return None
        return ""


def handle_client(conn: socket.socket):
    kind = None
    pid = None
    is_active_prey = False

    # On garde le timeout: ça permet de vérifier running régulièrement
    conn.settimeout(1.0)

    with conn:
        f = conn.makefile("r", encoding="utf-8", newline="\n")

        # ---- handshake robuste
        hello = _safe_readline(f)
        if hello is None:
            return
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

        # register (connexion = process réel)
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

        # ---- loop robuste
        while True:
            with running.get_lock():
                if running.value != 1:
                    break

            line = _safe_readline(f)
            if line is None:
                continue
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
                            if victim_pid is not None:
                                unregister_prey(victim_pid)
                            ok = False

                    try:
                        conn.sendall(b"EAT_OK\n" if ok else b"EAT_FAIL\n")
                    except Exception:
                        pass

                elif cmd == "EAT_GRASS":
                    eaten = False
                    with grass.get_lock():
                        if grass.value > 0:
                            grass.value -= 1
                            eaten = True
                    try:
                        conn.sendall(b"GRASS_OK\n" if eaten else b"GRASS_FAIL\n")
                    except Exception:
                        break

                # births: STAT ONLY
                elif cmd == "BORN_PREDATOR":
                    with pred_births.get_lock():
                        pred_births.value += 1

                elif cmd == "BORN_PREY":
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


def env_loop():
    global shm, sem, mq_to_display, mq_from_display, _server_sock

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
        while True:
            with running.get_lock():
                if running.value != 1:
                    break

            tick += 1

            with grass.get_lock(), drought_flag.get_lock():
                growth = grass_growth_drought.value if drought_flag.value else grass_growth_normal.value
                grass.value = max(0, grass.value + growth)

            tick_ms = int(max(10, float(tick_delay.value) * 1000.0))

            wb = Whiteboard(
                H=H_THRESHOLD.value,
                R=R_THRESHOLD.value,
                nb_predators=nb_predators.value,
                nb_preys=nb_preys.value,
                grass=grass.value,
                drought=drought_flag.value,
                tick_ms=tick_ms,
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

            # Step4: no-op
            elif cmd == "ADD_PREDATOR":
                pass
            elif cmd == "ADD_PREY":
                pass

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
            if _server_sock is not None:
                _server_sock.close()
        except Exception:
            pass

        try:
            mq_send_json(mq_to_display, {"msg": "END"}, mtype=1)
        except Exception:
            pass

        for obj in (shm, sem, mq_to_display, mq_from_display):
            try:
                obj.remove()
            except Exception:
                pass


if __name__ == "__main__":
    env_loop()
