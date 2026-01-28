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

# ---------------------------------------------------------
# PID as the only source of truth for individuals
# ---------------------------------------------------------
_state_lock = threading.Lock()

_conn_to_pid: dict[socket.socket, int] = {}
_pid_kind: dict[int, str] = {}            # pid -> "predator"/"prey"
_pred_energy: dict[int, float] = {}       # pid -> energy
_prey_energy: dict[int, float] = {}       # pid -> energy
_prey_active: dict[int, bool] = {}        # pid -> bool
_pid_to_conn: dict[int, socket.socket] = {}  # pid -> conn (needed for KILL/STOP targeting)

# ---------------------------------------------------------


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

    with _state_lock:
        pid = _conn_to_pid.pop(c, None)
        if pid is None:
            return

        kind = _pid_kind.pop(pid, None)
        _pid_to_conn.pop(pid, None)

        if kind == "predator":
            _pred_energy.pop(pid, None)
        elif kind == "prey":
            _prey_energy.pop(pid, None)
            _prey_active.pop(pid, None)
        else:
            _pred_energy.pop(pid, None)
            _prey_energy.pop(pid, None)
            _prey_active.pop(pid, None)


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

    with _conns_lock:
        _all_conns.clear()

    with _state_lock:
        _conn_to_pid.clear()
        _pid_kind.clear()
        _pred_energy.clear()
        _prey_energy.clear()
        _prey_active.clear()
        _pid_to_conn.clear()


def handle_sigusr1(signum, frame):
    global drought_flag
    drought_flag = 1 - drought_flag


def send_line(c: socket.socket, s: str):
    try:
        c.sendall((s + "\n").encode("utf-8"))
    except Exception:
        pass


def parse_type_line(line: str):
    # TYPE <kind> PID <pid> ENERGY <e>
    parts = line.split()
    kind = parts[1] if len(parts) >= 2 and parts[0] == "TYPE" else "unknown"

    pid = None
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

    return kind, pid, energy


def pick_active_prey_pid() -> int | None:
    with _state_lock:
        for pid, active in _prey_active.items():
            if active:
                return pid
    return None


def _min_max_energy_pid(d: dict[int, float]) -> tuple[float, float]:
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
    kind = "unknown"
    pid = None

    try:
        conn.settimeout(1.0)

        # First line: TYPE ...
        hello = b""
        while b"\n" not in hello:
            try:
                chunk = conn.recv(1024)
            except (ConnectionResetError, OSError):
                return
            if not chunk:
                return
            hello += chunk

        hello_line = hello.split(b"\n", 1)[0].decode("utf-8", "replace").strip()
        kind, pid0, e0 = parse_type_line(hello_line)
        pid = pid0 if pid0 is not None else int(threading.get_ident())
        e0 = float(e0 or 0.0)

        with _state_lock:
            _conn_to_pid[conn] = pid
            _pid_kind[pid] = kind
            _pid_to_conn[pid] = conn

            if kind == "predator":
                _pred_energy[pid] = e0
            elif kind == "prey":
                _prey_energy[pid] = e0
                _prey_active[pid] = False

        # Register counts/initial energy ONLY HERE
        if kind == "predator":
            nb_predators += 1
            total_predator_energy += e0
        elif kind == "prey":
            nb_preys += 1
            total_prey_energy += e0

        buf = b""
        while running:
            try:
                data = conn.recv(4096)
                if not data:
                    break
                buf += data
            except socket.timeout:
                continue
            except (ConnectionResetError, BrokenPipeError, OSError):
                return

            while b"\n" in buf:
                line, buf = buf.split(b"\n", 1)
                msg = line.decode("utf-8", "replace").strip()
                if not msg:
                    continue

                p = msg.split()
                cmd = p[0]

                # ---- Prey state updates (PID only) ----
                if cmd == "SET_ACTIVE_PREY" and kind == "prey":
                    v = 1 if (len(p) > 1 and p[1] == "1") else 0
                    with _state_lock:
                        _prey_active[pid] = bool(v)

                elif cmd == "STATE_PREY" and kind == "prey":
                    if len(p) >= 2:
                        is_active = (p[1].upper() == "ACTIVE")
                        with _state_lock:
                            _prey_active[pid] = is_active

                # ---- Interactions ----
                elif cmd == "EAT_PREY" and kind == "predator":
                    victim_pid = pick_active_prey_pid()
                    if victim_pid is None:
                        send_line(conn, "EAT_FAIL")
                    else:
                        with _state_lock:
                            vconn = _pid_to_conn.get(victim_pid)
                            _prey_active[victim_pid] = False
                        if vconn is not None:
                            send_line(vconn, "KILL")
                        send_line(conn, "EAT_OK")

                elif cmd == "EAT_GRASS" and kind == "prey":
                    if grass > 0:
                        grass -= 1
                        send_line(conn, "GRASS_OK")
                    else:
                        send_line(conn, "GRASS_FAIL")

                # ---- Energy deltas (PID only) ----
                elif cmd == "UPDATE_ENERGY_PREDATOR" and kind == "predator":
                    if len(p) >= 2:
                        try:
                            delta = float(p[1])
                        except Exception:
                            delta = 0.0
                        total_predator_energy += delta
                        with _state_lock:
                            _pred_energy[pid] = _pred_energy.get(pid, 0.0) + delta

                elif cmd == "UPDATE_ENERGY_PREY" and kind == "prey":
                    if len(p) >= 2:
                        try:
                            delta = float(p[1])
                        except Exception:
                            delta = 0.0
                        total_prey_energy += delta
                        with _state_lock:
                            _prey_energy[pid] = _prey_energy.get(pid, 0.0) + delta

                # births counted here, counts/energy counted on TYPE
                elif cmd == "BORN_PREDATOR" and kind == "predator":
                    pred_births += 1
                    e = 10.0
                    if "ENERGY" in p:
                        try:
                            e = float(p[p.index("ENERGY") + 1])
                        except Exception:
                            pass
                    spawn_predator(e)

                elif cmd == "BORN_PREY" and kind == "prey":
                    prey_births += 1
                    e = 8.0
                    if "ENERGY" in p:
                        try:
                            e = float(p[p.index("ENERGY") + 1])
                        except Exception:
                            pass
                    spawn_prey(e)

                # ---- Deaths: remove PID state ----
                elif cmd == "DIE_PREDATOR" and kind == "predator":
                    pred_deaths += 1
                    if nb_predators > 0:
                        nb_predators -= 1

                    with _state_lock:
                        e = _pred_energy.pop(pid, 0.0)
                        _pid_kind.pop(pid, None)
                        _pid_to_conn.pop(pid, None)
                    total_predator_energy -= e

                elif cmd == "DIE_PREY" and kind == "prey":
                    prey_deaths += 1
                    if nb_preys > 0:
                        nb_preys -= 1

                    with _state_lock:
                        e = _prey_energy.pop(pid, 0.0)
                        _prey_active.pop(pid, None)
                        _pid_kind.pop(pid, None)
                        _pid_to_conn.pop(pid, None)
                    total_prey_energy -= e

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

            with _state_lock:
                min_pred, max_pred = _min_max_energy_pid(_pred_energy)
                min_prey, max_prey = _min_max_energy_pid(_prey_energy)

                pid_state_snapshot = {
                    "pred_energy_by_pid": dict(_pred_energy),
                    "prey_energy_by_pid": dict(_prey_energy),
                    "prey_active_by_pid": dict(_prey_active),
                }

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

                # display.py utilise déjà min/max (conn-based avant), on les garde mais PID-based maintenant
                "min_pred_energy": float(min_pred),
                "max_pred_energy": float(max_pred),
                "min_prey_energy": float(min_prey),
                "max_prey_energy": float(max_prey),

                # debug/rapport
                "pid_state": pid_state_snapshot,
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
