# env.py
import os
import socket
import threading
import time
import signal
import sysv_ipc
import subprocess
import sys
import json
from pathlib import Path

from ipc_sysv import (
    Whiteboard, wb_pack,
    create_or_replace_shared_memory,
    create_or_replace_semaphore,
    create_or_replace_message_queue,
    MQ_ENV_TO_DISPLAY_KEY, MQ_DISPLAY_TO_ENV_KEY,
    mq_send_json, mq_recv_json,
)

HOST = "127.0.0.1"
PORT = 50000
CONFIG_PATH = Path("config.json")


def load_config():
    if CONFIG_PATH.exists():
        with open(CONFIG_PATH, "r", encoding="utf-8") as f:
            return json.load(f)
    return {}


CONFIG = load_config()
DEFAULTS = CONFIG.get("defaults", {})

# ---- Parameters (modifiable by display) ----
H = int(DEFAULTS.get("H", 5))
R = int(DEFAULTS.get("R", 15))
tick_delay = float(DEFAULTS.get("tick_delay", 0.5))

grass = int(DEFAULTS.get("initial_grass", 100))
grass_growth_normal = int(DEFAULTS.get("grass_growth_normal", 2))
grass_growth_drought = int(DEFAULTS.get("grass_growth_drought", -1))

# ---- State / stats ----
drought_flag = 0
running = True
tick = 0

nb_predators = 0
nb_preys = 0

total_predator_energy = 0.0
total_prey_energy = 0.0

pred_births = 0
prey_births = 0
pred_deaths = 0
prey_deaths = 0

# ---- Track sockets for clean STOP ----
_conns_lock = threading.Lock()
_all_conns: set[socket.socket] = set()

# ---- Track prey activity ----
_prey_lock = threading.Lock()
_prey_active: dict[socket.socket, bool] = {}

# ---- Per-individual energy tracking (min/max real) ----
_energy_lock = threading.Lock()
_pred_energy: dict[socket.socket, float] = {}
_prey_energy: dict[socket.socket, float] = {}


def _script_path(name: str) -> str:
    here = os.path.dirname(os.path.abspath(__file__))
    return os.path.join(here, name)


def spawn_predator(energy: float) -> None:
    subprocess.Popen(
        [sys.executable, _script_path("predator.py"), "--energy", str(energy)],
        start_new_session=True
    )


def spawn_prey(energy: float) -> None:
    subprocess.Popen(
        [sys.executable, _script_path("prey.py"), "--energy", str(energy)],
        start_new_session=True
    )


def register_conn(c: socket.socket):
    with _conns_lock:
        _all_conns.add(c)


def unregister_conn(c: socket.socket):
    with _conns_lock:
        _all_conns.discard(c)
    with _prey_lock:
        _prey_active.pop(c, None)
    with _energy_lock:
        _pred_energy.pop(c, None)
        _prey_energy.pop(c, None)


def broadcast_stop():
    with _conns_lock:
        conns = list(_all_conns)

    for c in conns:
        try:
            c.sendall(b"STOP\n")
        except Exception:
            pass
        try:
            c.shutdown(socket.SHUT_RDWR)
        except Exception:
            pass
        # pas de close ici : c'est le thread client_loop qui close dans finally

    with _conns_lock:
        _all_conns.clear()
    with _prey_lock:
        _prey_active.clear()
    with _energy_lock:
        _pred_energy.clear()
        _prey_energy.clear()



def handle_sigusr1(signum, frame):
    global drought_flag
    drought_flag = 1 - drought_flag


def send_line(c: socket.socket, s: str):
    try:
        c.sendall((s + "\n").encode("utf-8"))
    except Exception:
        pass


def pick_active_prey_and_kill() -> bool:
    """
    Source de vérité "deaths": uniquement DIE_PREY.
    Ici: on envoie KILL, aucune stat n'est modifiée.
    """
    with _prey_lock:
        active_conns = [c for c, active in _prey_active.items() if active]

    if not active_conns:
        return False

    victim = active_conns[0]
    send_line(victim, "KILL")

    with _prey_lock:
        if victim in _prey_active:
            _prey_active[victim] = False

    return True


def _min_max_energy(d: dict[socket.socket, float]) -> tuple[float, float]:
    if not d:
        return 0.0, 0.0
    vals = list(d.values())
    return float(min(vals)), float(max(vals))


def client_loop(conn: socket.socket):
    global nb_predators, nb_preys
    global total_predator_energy, total_prey_energy
    global pred_births, prey_births, pred_deaths, prey_deaths
    global grass

    register_conn(conn)
    kind = None

    try:
        conn.settimeout(1.0)

        # First line: TYPE ...
        hello = b""
        while b"\n" not in hello:
            chunk = conn.recv(1024)
            if not chunk:
                return
            hello += chunk
        hello_line = hello.split(b"\n", 1)[0].decode("utf-8", "replace").strip()

        parts = hello_line.split()
        if len(parts) >= 2 and parts[0] == "TYPE":
            kind = parts[1]

        energy = None
        if "ENERGY" in parts:
            try:
                energy = float(parts[parts.index("ENERGY") + 1])
            except Exception:
                energy = None

        # Register counts/initial energy ONLY HERE (avoid double counting)
        if kind == "predator":
            nb_predators += 1
            e0 = float(energy) if energy is not None else 0.0
            total_predator_energy += e0
            with _energy_lock:
                _pred_energy[conn] = e0

        elif kind == "prey":
            nb_preys += 1
            e0 = float(energy) if energy is not None else 0.0
            total_prey_energy += e0
            with _energy_lock:
                _prey_energy[conn] = e0
            with _prey_lock:
                _prey_active[conn] = False

        buf = b""
        while running:
            try:
                data = conn.recv(4096)
                if not data:
                    break
                buf += data
            except socket.timeout:
                continue

            while b"\n" in buf:
                line, buf = buf.split(b"\n", 1)
                msg = line.decode("utf-8", "replace").strip()
                if not msg:
                    continue

                p = msg.split()
                cmd = p[0]

                if cmd == "SET_ACTIVE_PREY" and kind == "prey":
                    v = 1 if (len(p) > 1 and p[1] == "1") else 0
                    with _prey_lock:
                        _prey_active[conn] = bool(v)

                elif cmd == "EAT_PREY" and kind == "predator":
                    ok = pick_active_prey_and_kill()
                    send_line(conn, "EAT_OK" if ok else "EAT_FAIL")

                elif cmd == "EAT_GRASS" and kind == "prey":
                    if grass > 0:
                        grass -= 1
                        send_line(conn, "GRASS_OK")
                    else:
                        send_line(conn, "GRASS_FAIL")

                elif cmd == "UPDATE_ENERGY_PREDATOR":
                    if len(p) >= 2:
                        try:
                            delta = float(p[1])
                            total_predator_energy += delta
                            with _energy_lock:
                                _pred_energy[conn] = _pred_energy.get(conn, 0.0) + delta
                        except Exception:
                            pass

                elif cmd == "UPDATE_ENERGY_PREY":
                    if len(p) >= 2:
                        try:
                            delta = float(p[1])
                            total_prey_energy += delta
                            with _energy_lock:
                                _prey_energy[conn] = _prey_energy.get(conn, 0.0) + delta
                        except Exception:
                            pass

                # births counted here, counts/energy counted on TYPE
                elif cmd == "BORN_PREDATOR":
                    pred_births += 1
                    e = 10.0
                    if "ENERGY" in p:
                        try:
                            e = float(p[p.index("ENERGY") + 1])
                        except Exception:
                            pass
                    spawn_predator(e)

                elif cmd == "BORN_PREY":
                    prey_births += 1
                    e = 8.0
                    if "ENERGY" in p:
                        try:
                            e = float(p[p.index("ENERGY") + 1])
                        except Exception:
                            pass
                    spawn_prey(e)

                # ---------------------------
                # (1) ROBUSTESSE ENERGIE: source de vérité = dict env
                # ---------------------------
                elif cmd == "DIE_PREDATOR":
                    pred_deaths += 1
                    if nb_predators > 0:
                        nb_predators -= 1

                    # on retire l'énergie connue par env (pas celle déclarée)
                    with _energy_lock:
                        e = _pred_energy.pop(conn, 0.0)
                    total_predator_energy -= e

                elif cmd == "DIE_PREY":
                    prey_deaths += 1
                    if nb_preys > 0:
                        nb_preys -= 1

                    with _energy_lock:
                        e = _prey_energy.pop(conn, 0.0)
                    total_prey_energy -= e

                    with _prey_lock:
                        _prey_active.pop(conn, None)
                # ---------------------------

                elif cmd == "BYE":
                    return

    finally:
        unregister_conn(conn)
        try:
            conn.close()
        except Exception:
            pass


def socket_server():
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        s.bind((HOST, PORT))
        s.listen()
        s.settimeout(1.0)

        while running:
            try:
                conn, _ = s.accept()
            except socket.timeout:
                continue
            t = threading.Thread(target=client_loop, args=(conn,), daemon=True)
            t.start()


def main():
    global running, tick, grass, H, R, tick_delay
    global grass_growth_normal, grass_growth_drought

    signal.signal(signal.SIGUSR1, handle_sigusr1)

    shm = create_or_replace_shared_memory()
    sem = create_or_replace_semaphore()
    mq_to_display = create_or_replace_message_queue(MQ_ENV_TO_DISPLAY_KEY)
    mq_from_display = create_or_replace_message_queue(MQ_DISPLAY_TO_ENV_KEY)

    t = threading.Thread(target=socket_server, daemon=True)
    t.start()

    try:
        while running:
            tick += 1

            growth = grass_growth_drought if drought_flag else grass_growth_normal
            grass = max(0, grass + growth)

            wb = Whiteboard(
                H=H, R=R,
                nb_predators=nb_predators,
                nb_preys=nb_preys,
                grass=grass,
                drought=drought_flag,
                tick_ms=int(tick_delay * 1000),
            )
            sem.acquire()
            try:
                shm.write(wb_pack(wb), 0)
            finally:
                sem.release()

            avg_pred = (total_predator_energy / nb_predators) if nb_predators > 0 else 0.0
            avg_prey = (total_prey_energy / nb_preys) if nb_preys > 0 else 0.0

            with _energy_lock:
                min_pred, max_pred = _min_max_energy(_pred_energy)
                min_prey, max_prey = _min_max_energy(_prey_energy)

            state = {
                "env_pid": os.getpid(),
                "tick": tick,
                "nb_predators": nb_predators,
                "nb_preys": nb_preys,
                "grass": grass,
                "drought": bool(drought_flag),
                "H": H,
                "R": R,
                "tick_delay": float(tick_delay),
                "grass_growth_normal": int(grass_growth_normal),
                "grass_growth_drought": int(grass_growth_drought),
                "avg_pred_energy": float(avg_pred),
                "avg_prey_energy": float(avg_prey),
                "pred_births": int(pred_births),
                "prey_births": int(prey_births),
                "pred_deaths": int(pred_deaths),
                "prey_deaths": int(prey_deaths),
                "min_pred_energy": float(min_pred),
                "max_pred_energy": float(max_pred),
                "min_prey_energy": float(min_prey),
                "max_prey_energy": float(max_prey),
            }
            mq_send_json(mq_to_display, {"msg": "STATE", "data": state})

            try:
                obj, _ = mq_recv_json(mq_from_display, block=False)
                cmd = obj.get("cmd")
            except sysv_ipc.BusyError:
                cmd = None
            except Exception:
                cmd = None

            if cmd == "STOP":
                broadcast_stop()
                running = False

            elif cmd == "INC_H":
                H += 1
            elif cmd == "DEC_H":
                H = max(0, H - 1)
            elif cmd == "INC_R":
                R += 1
            elif cmd == "DEC_R":
                R = max(H, R - 1)

            elif cmd == "FASTER":
                tick_delay = max(0.1, tick_delay * 0.8)
            elif cmd == "SLOWER":
                tick_delay = tick_delay * 1.25

            elif cmd == "INC_GRASS_NORMAL":
                grass_growth_normal += 1
            elif cmd == "DEC_GRASS_NORMAL":
                grass_growth_normal -= 1
            elif cmd == "INC_GRASS_DROUGHT":
                grass_growth_drought += 1
            elif cmd == "DEC_GRASS_DROUGHT":
                grass_growth_drought -= 1

            time.sleep(tick_delay)

        mq_send_json(mq_to_display, {"msg": "END"})

    finally:
        try:
            broadcast_stop()
        except Exception:
            pass
        for obj in (mq_to_display, mq_from_display, sem, shm):
            try:
                obj.remove()
            except Exception:
                pass


if __name__ == "__main__":
    main()
