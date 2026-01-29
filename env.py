# Processus central (env) :
# - accepte les connexions predator/prey via TCP
# - publie l’état minimal en SHM (whiteboard) protégée par sémaphore
# - échange commandes/état avec display via MQ SysV
# - toggle la sécheresse via SIGUSR1

import os, sys, time, json, signal, socket, threading, subprocess, sysv_ipc
from pathlib import Path
from ipc_sysv import (
    Whiteboard, wb_pack,
    create_or_replace_shared_memory, create_or_replace_semaphore, create_or_replace_message_queue,
    MQ_ENV_TO_DISPLAY_KEY, MQ_DISPLAY_TO_ENV_KEY, mq_send_json, mq_recv_json,
)

HOST, PORT = "127.0.0.1", 50000
CONFIG_PATH = Path("config.json")

def load_defaults():
    # Lit la config par défaut (H, R, tick_delay, herbe, growth, …)
    if CONFIG_PATH.exists():
        with open(CONFIG_PATH, "r", encoding="utf-8") as f:
            return json.load(f).get("defaults", {})
    return {}

D = load_defaults()

# Paramètres globaux (modifiables en runtime via display)
H = int(D.get("H", 5))
R = int(D.get("R", 15))
tick_delay = float(D.get("tick_delay", 0.5))

# Ressource environnement : herbe + règles de croissance
grass = int(D.get("initial_grass", 100))
gg_normal = int(D.get("grass_growth_normal", 2))
gg_drought = int(D.get("grass_growth_drought", -1))

# Contrôle de boucle + état sécheresse
running, tick, drought_flag = True, 0, 0

# Locks : env est multi-thread (1 thread par socket), donc tout état partagé est protégé
stats_lock = threading.Lock()
grass_lock = threading.Lock()
state_lock = threading.Lock()
conns_lock = threading.Lock()

# Stats globales (vivants, somme énergie, naissances, morts)
counts = {"predator": 0, "prey": 0}
totals = {"predator": 0.0, "prey": 0.0}
births = {"predator": 0, "prey": 0}
deaths = {"predator": 0, "prey": 0}

# Suivi par PID (identité stable, indépendance parent/enfant)
pid_by_conn: dict[socket.socket, int] = {}
conn_by_pid: dict[int, socket.socket] = {}
kind_by_pid: dict[int, str] = {}
energy_by_pid: dict[int, float] = {}
active_by_pid: dict[int, bool] = {}

# Sockets actives (utile pour STOP global)
all_conns: set[socket.socket] = set()

def _here(name: str) -> str:
    # Chemin absolu vers un script du projet (spawn)
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), name)

def spawn_detached(argv: list[str]) -> None:
    # Spawn détaché via helper (double-fork) : évite parent-child avec env
    helper = _here("spawn_detached.py")
    subprocess.run([sys.executable, helper, *argv],
                   stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                   check=False)

def spawn_kind(kind: str, energy: float) -> None:
    # Lance un predator/prey avec énergie initiale
    script = "predator.py" if kind == "predator" else "prey.py"
    spawn_detached([sys.executable, _here(script), "--energy", str(energy)])

def send_line(c: socket.socket, s: str):
    # Envoi best-effort d’une commande texte
    try:
        c.sendall((s + "\n").encode("utf-8"))
    except Exception:
        pass

def parse_type(line: str):
    # Parse handshake client : "TYPE prey PID 123 ENERGY 8.0"
    p = line.split()
    if len(p) < 2 or p[0] != "TYPE":
        return "unknown", None, 0.0
    kind = p[1]
    pid = None
    e = 0.0
    for i, tok in enumerate(p):
        if tok == "PID" and i + 1 < len(p):
            try: pid = int(p[i + 1])
            except Exception: pid = None
        elif tok == "ENERGY" and i + 1 < len(p):
            try: e = float(p[i + 1])
            except Exception: e = 0.0
    return kind, pid, e

def broadcast_stop():
    # Arrêt global : STOP à tous les clients + purge des structures
    with conns_lock:
        conns = list(all_conns)
        all_conns.clear()

    for c in conns:
        try: c.sendall(b"STOP\n")
        except Exception: pass
        try: c.shutdown(socket.SHUT_RDWR)
        except Exception: pass

    with state_lock:
        pid_by_conn.clear(); conn_by_pid.clear(); kind_by_pid.clear()
        energy_by_pid.clear(); active_by_pid.clear()

def handle_sigusr1(_sig, _frame):
    # Toggle sécheresse (0/1)
    global drought_flag
    drought_flag = 1 - drought_flag

def _account_join(kind: str, pid: int, e0: float, conn: socket.socket):
    # Enregistre un individu (PID<->socket + stats + énergie)
    with state_lock:
        pid_by_conn[conn] = pid
        conn_by_pid[pid] = conn
        kind_by_pid[pid] = kind
        energy_by_pid[pid] = e0
        active_by_pid[pid] = False

    with stats_lock:
        if kind in counts:
            counts[kind] += 1
            totals[kind] += e0

def _account_leave(conn: socket.socket, dirty_death=True):
    # Retire un individu ; dirty_death=True => décès “sale” (crash sans DIE_*)
    with state_lock:
        pid = pid_by_conn.pop(conn, None)
        if pid is None:
            return  # déjà traité
        kind = kind_by_pid.pop(pid, None)
        conn_by_pid.pop(pid, None)
        e = float(energy_by_pid.pop(pid, 0.0))
        active_by_pid.pop(pid, None)

    if kind not in counts:
        return

    with stats_lock:
        if counts[kind] > 0:
            counts[kind] -= 1
        totals[kind] -= e
        if dirty_death:
            deaths[kind] += 1

def pick_active_prey_pid() -> int | None:
    # Sélection simple d’une proie ACTIVE (mangeable)
    with state_lock:
        for pid, k in kind_by_pid.items():
            if k == "prey" and active_by_pid.get(pid):
                return pid
    return None

def _minmax(kind: str):
    # Min/max d’énergie par espèce (pour display)
    with state_lock:
        vals = [e for pid, e in energy_by_pid.items() if kind_by_pid.get(pid) == kind]
    return (min(vals), max(vals)) if vals else (0.0, 0.0)

def client_loop(conn: socket.socket):
    # Thread dédié à un client TCP (predator/prey) : parse commandes et met à jour l’état global
    global grass
    with conns_lock:
        all_conns.add(conn)

    try:
        conn.settimeout(1.0)

        # Handshake : attendre "TYPE ..."
        buf = b""
        while b"\n" not in buf:
            try:
                chunk = conn.recv(1024)
            except (ConnectionResetError, OSError):
                return
            if not chunk:
                return
            buf += chunk

        first, buf = buf.split(b"\n", 1)
        kind, pid, e0 = parse_type(first.decode("utf-8", "replace").strip())
        if pid is None:
            pid = int(threading.get_ident())  # fallback si protocole incomplet
        e0 = float(e0)

        _account_join(kind, pid, e0, conn)

        # Boucle de traitement des messages ligne par ligne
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

                # État actif/passif (sert à la prédation : seules les proies actives sont mangeables)
                if cmd == "SET_ACTIVE_PREY" and kind == "prey":
                    v = (len(p) > 1 and p[1] == "1")
                    with state_lock: active_by_pid[pid] = bool(v)

                elif cmd == "STATE_PREY" and kind == "prey" and len(p) > 1:
                    with state_lock: active_by_pid[pid] = (p[1].upper() == "ACTIVE")

                elif cmd == "STATE_PREDATOR" and kind == "predator" and len(p) > 1:
                    with state_lock: active_by_pid[pid] = (p[1].upper() == "ACTIVE")

                # Prédation : predator demande une proie active, env choisit et envoie KILL à la victime
                elif cmd == "EAT_PREY" and kind == "predator":
                    victim = pick_active_prey_pid()
                    if victim is None:
                        send_line(conn, "EAT_FAIL")
                    else:
                        with state_lock:
                            vconn = conn_by_pid.get(victim)
                            active_by_pid[victim] = False
                        if vconn:
                            send_line(vconn, "KILL")
                        send_line(conn, "EAT_OK")

                # Broutage : décrémente l’herbe si dispo, et répond OK/FAIL au client
                elif cmd == "EAT_GRASS" and kind == "prey":
                    with grass_lock:
                        ok = grass > 0
                        if ok: grass -= 1
                    send_line(conn, "GRASS_OK" if ok else "GRASS_FAIL")

                # Mise à jour de l’énergie (delta envoyé par l’individu)
                elif cmd in ("UPDATE_ENERGY_PREDATOR", "UPDATE_ENERGY_PREY"):
                    if len(p) > 1:
                        try: delta = float(p[1])
                        except Exception: delta = 0.0
                        with state_lock:
                            energy_by_pid[pid] = energy_by_pid.get(pid, 0.0) + delta
                        with stats_lock:
                            totals[kind] += delta

                # Naissances : env spawn un nouveau processus detached (l’individu fournit une énergie enfant)
                elif cmd == "BORN_PREDATOR" and kind == "predator":
                    with stats_lock: births["predator"] += 1
                    e = 10.0
                    if "ENERGY" in p:
                        try: e = float(p[p.index("ENERGY") + 1])
                        except Exception: pass
                    spawn_kind("predator", e)

                elif cmd == "BORN_PREY" and kind == "prey":
                    with stats_lock: births["prey"] += 1
                    e = 8.0
                    if "ENERGY" in p:
                        try: e = float(p[p.index("ENERGY") + 1])
                        except Exception: pass
                    spawn_kind("prey", e)

                # Mort “propre” : on incrémente deaths ici, puis on retire l’individu sans double comptage
                elif cmd == "DIE_PREDATOR" and kind == "predator":
                    with stats_lock:
                        deaths["predator"] += 1
                    _account_leave(conn, dirty_death=False)
                    return

                elif cmd == "DIE_PREY" and kind == "prey":
                    with stats_lock:
                        deaths["prey"] += 1
                    _account_leave(conn, dirty_death=False)
                    return

                # Sortie propre (sans décès)
                elif cmd == "BYE":
                    _account_leave(conn, dirty_death=False)
                    return

    finally:
        # Nettoyage “dernier recours” : si fin de thread sans DIE_* => décès sale (crash/kill -9)
        with conns_lock:
            all_conns.discard(conn)
        _account_leave(conn, dirty_death=True)
        try: conn.close()
        except Exception: pass

def socket_server():
    # Serveur TCP : accept() + thread client_loop() par connexion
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
            threading.Thread(target=client_loop, args=(conn,), daemon=True).start()

def main():
    # Boucle principale : tick, croissance herbe, publication SHM, échange MQ avec display
    global running, tick, grass, H, R, tick_delay, gg_normal, gg_drought

    signal.signal(signal.SIGUSR1, handle_sigusr1)

    # IPC SysV : env crée/remplace et possède les ressources
    shm = create_or_replace_shared_memory()
    sem = create_or_replace_semaphore()
    mq_to_display = create_or_replace_message_queue(MQ_ENV_TO_DISPLAY_KEY)
    mq_from_display = create_or_replace_message_queue(MQ_DISPLAY_TO_ENV_KEY)

    # Thread réseau pour les individus
    threading.Thread(target=socket_server, daemon=True).start()

    try:
        while running:
            tick += 1
            growth = gg_drought if drought_flag else gg_normal

            # Update herbe (ressource partagée)
            with grass_lock:
                grass = max(0, grass + growth)
                g = grass

            # Snapshot stats (évite de garder le lock longtemps)
            with stats_lock:
                npred, nprey = counts["predator"], counts["prey"]
                tpred, tprey = totals["predator"], totals["prey"]
                bpred, bprey = births["predator"], births["prey"]
                dpred, dprey = deaths["predator"], deaths["prey"]

            # Whiteboard en SHM (lecture par predator/prey)
            wb = Whiteboard(H=H, R=R, nb_predators=npred, nb_preys=nprey, grass=g,
                            drought=drought_flag, tick_ms=int(tick_delay * 1000))
            sem.acquire()
            try: shm.write(wb_pack(wb), 0)
            finally: sem.release()

            # Stats dérivées pour display
            avg_pred = (tpred / npred) if npred else 0.0
            avg_prey = (tprey / nprey) if nprey else 0.0
            min_pred, max_pred = _minmax("predator")
            min_prey, max_prey = _minmax("prey")

            # Export état PID (debug/affichage)
            with state_lock:
                act_pred = sum(1 for pid, k in kind_by_pid.items()
                               if k == "predator" and active_by_pid.get(pid))
                act_prey = sum(1 for pid, k in kind_by_pid.items()
                               if k == "prey" and active_by_pid.get(pid))
                pid_state = {
                    "energy_by_pid": dict(energy_by_pid),
                    "active_by_pid": dict(active_by_pid),
                    "kind_by_pid": dict(kind_by_pid),
                }

            # Envoi vers display via MQ
            mq_send_json(mq_to_display, {"msg": "STATE", "data": {
                "env_pid": os.getpid(), "tick": tick,
                "nb_predators": npred, "nb_preys": nprey,
                "nb_predators_active": int(act_pred), "nb_preys_active": int(act_prey),
                "grass": g, "drought": bool(drought_flag),
                "H": H, "R": R, "tick_delay": float(tick_delay),
                "grass_growth_normal": int(gg_normal), "grass_growth_drought": int(gg_drought),
                "avg_pred_energy": float(avg_pred), "avg_prey_energy": float(avg_prey),
                "pred_births": int(bpred), "prey_births": int(bprey),
                "pred_deaths": int(dpred), "prey_deaths": int(dprey),
                "min_pred_energy": float(min_pred), "max_pred_energy": float(max_pred),
                "min_prey_energy": float(min_prey), "max_prey_energy": float(max_prey),
                "pid_state": pid_state,
            }})

            # Commandes display (non bloquant)
            try:
                obj, _ = mq_recv_json(mq_from_display, block=False)
                cmd = obj.get("cmd")
            except sysv_ipc.BusyError:
                cmd = None
            except Exception:
                cmd = None

            # Application commandes runtime
            if cmd == "STOP":
                broadcast_stop()
                running = False
            elif cmd == "INC_H": H += 1
            elif cmd == "DEC_H": H = max(0, H - 1)
            elif cmd == "INC_R": R += 1
            elif cmd == "DEC_R": R = max(H, R - 1)
            elif cmd == "FASTER": tick_delay = max(0.1, tick_delay * 0.8)
            elif cmd == "SLOWER": tick_delay = tick_delay * 1.25
            elif cmd == "INC_GRASS_NORMAL": gg_normal += 1
            elif cmd == "DEC_GRASS_NORMAL": gg_normal -= 1
            elif cmd == "INC_GRASS_DROUGHT": gg_drought += 1
            elif cmd == "DEC_GRASS_DROUGHT": gg_drought -= 1

            time.sleep(tick_delay)

        # Fin propre : informer display
        mq_send_json(mq_to_display, {"msg": "END"})

    finally:
        # Cleanup : sockets + IPC SysV (remove)
        try: broadcast_stop()
        except Exception: pass
        for obj in (mq_to_display, mq_from_display, sem, shm):
            try: obj.remove()
            except Exception: pass

if __name__ == "__main__":
    main()
