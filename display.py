# display.py
# Processus "display" :
# - interface console de la simulation
# - sélection des scénarios définis dans config.json
# - lancement initial des processus predator/prey (processus détachés)
# - envoi de commandes à env via Message Queue SysV
# - affichage périodique de l’état global reçu depuis env

import os, sys, time, json, random, signal, threading, subprocess
from pathlib import Path
from ipc_sysv import (
    open_message_queue, MQ_ENV_TO_DISPLAY_KEY, MQ_DISPLAY_TO_ENV_KEY,
    mq_send_json, mq_recv_json
)

# Fichier de configuration (scénarios + defaults)
CONFIG_PATH = Path("config.json")

def load_config():
    # Charge le fichier de configuration JSON
    if CONFIG_PATH.exists():
        with open(CONFIG_PATH, "r", encoding="utf-8") as f:
            return json.load(f)
    return {}

CONFIG = load_config()
SCENARIOS = CONFIG.get("scenarios", {})
DEFAULT_SCENARIO = CONFIG.get("defaults", {}).get("scenario", "equilibrium")

def here(name: str) -> str:
    # Chemin absolu vers un fichier du projet
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), name)

def clear_screen():
    # Nettoyage console (Linux / Windows)
    os.system("cls" if os.name == "nt" else "clear")

def print_scenario_menu():
    """
    Affiche le menu de sélection des scénarios.
    Rôle purement UI : aucune logique métier ici.
    """
    clear_screen()
    print("=" * 75)
    print(" " * 22 + "THE CIRCLE OF LIFE")
    print("=" * 75)
    print()
    print("SELECT YOUR SCENARIO")
    print("-" * 75)

    # Affichage des scénarios définis dans config.json
    for i, (name, scenario) in enumerate(SCENARIOS.items(), 1):
        desc = scenario.get("description", "No description")
        pred = scenario.get("predators", "?")
        prey = scenario.get("preys", "?")
        comment = scenario.get("comment", "")

        print(f"\n{i}. {name.upper()}")
        print(f"   {desc}")
        print(f"   predators: {pred} | preys: {prey}")
        if comment:
            print(f"   note: {comment}")

    print()
    print("-" * 75)
    print(f"Press Enter to use default: {DEFAULT_SCENARIO}")
    print(f"Type scenario name or number (1-{len(SCENARIOS)})")
    print("-" * 75)
    print()

def choose_initial_counts():
    """
    Interaction utilisateur pour choisir un scénario.
    Retourne uniquement le nombre initial de predators et preys.
    """
    print_scenario_menu()
    scenario_list = list(SCENARIOS.keys())

    while True:
        try:
            s = input(f"Choose scenario [{DEFAULT_SCENARIO}]: ").strip().lower()
        except (EOFError, KeyboardInterrupt):
            print("\nGoodbye.")
            raise SystemExit(0)

        # Entrée vide → scénario par défaut
        if not s:
            s = DEFAULT_SCENARIO

        # Sélection par numéro
        if s.isdigit():
            idx = int(s) - 1
            if 0 <= idx < len(scenario_list):
                s = scenario_list[idx]
            else:
                print(f"Invalid number. Choose 1-{len(scenario_list)}")
                continue

        # Sélection par nom
        if s in SCENARIOS:
            cfg = SCENARIOS[s]
            pred = int(cfg.get("predators", 5))
            prey = int(cfg.get("preys", 20))

            print(f"\nSelected: {s.upper()}")
            print(f"predators: {pred} | preys: {prey}\n")
            return pred, prey

        print(f"\nUnknown scenario: '{s}'\n")

def spawn_detached(argv: list[str]) -> None:
    """
    Lance un processus détaché via helper (double-fork).
    Le display ne garde aucune relation avec le processus lancé.
    """
    helper = here("spawn_detached.py")
    subprocess.run([sys.executable, helper, *argv],
                   stdin=subprocess.DEVNULL,
                   stdout=subprocess.DEVNULL,
                   stderr=subprocess.DEVNULL,
                   check=False)

def spawn_kind(kind: str):
    # Spawn d’un predator ou d’une proie (processus indépendant)
    script = "predator.py" if kind == "predator" else "prey.py"
    spawn_detached([sys.executable, here(script)])

def start_individuals():
    """
    Lancement initial des individus selon le scénario choisi.
    Le display ne contrôle pas les individus après leur lancement.
    """
    nb_pred, nb_prey = choose_initial_counts()
    print(f"Spawning {nb_pred} predators and {nb_prey} preys...")
    for _ in range(nb_pred):
        spawn_kind("predator")
    for _ in range(nb_prey):
        spawn_kind("prey")
    print("All individuals spawned.")
    time.sleep(1)

def stop_everything(stop_event, mq_from_display):
    # Envoie la commande STOP à env et signale l’arrêt local
    try:
        mq_send_json(mq_from_display, {"cmd": "STOP"})
    except Exception:
        pass
    stop_event.set()

def input_loop(stop_event, mq_from_display, get_env_pid):
    """
    Thread dédié à la lecture clavier.
    Traduit les entrées utilisateur en commandes envoyées à env.
    """
    mq_map = {
        "h": "INC_H", "j": "DEC_H",
        "r": "INC_R", "f": "DEC_R",
        "+": "FASTER", "-": "SLOWER",
        "g": "INC_GRASS_NORMAL", "b": "DEC_GRASS_NORMAL",
        "y": "INC_GRASS_DROUGHT", "n": "DEC_GRASS_DROUGHT",
    }

    while not stop_event.is_set():
        try:
            cmd = input().strip().lower()
        except (EOFError, KeyboardInterrupt):
            stop_everything(stop_event, mq_from_display)
            break

        if not cmd:
            continue

        # Arrêt global
        if cmd == "q":
            stop_everything(stop_event, mq_from_display)

        # Toggle sécheresse via signal Unix
        elif cmd == "d":
            pid = get_env_pid()
            if pid:
                try:
                    os.kill(pid, signal.SIGUSR1)
                except Exception:
                    pass

        # Spawn manuel d’individus
        elif cmd == "p":
            spawn_kind("predator")
        elif cmd == "o":
            spawn_kind("prey")

        # Commandes runtime envoyées à env
        elif cmd in mq_map:
            try:
                mq_send_json(mq_from_display, {"cmd": mq_map[cmd]})
            except Exception:
                pass

def render(data: dict):
    """
    Affichage de l’état courant de la simulation.
    Fonction purement graphique (aucune logique système).
    """
    clear_screen()

    BOX_W = 62
    INNER = BOX_W - 4

    def vislen(t: str) -> int:
        # Calcul approximatif de largeur pour alignement console
        L = 0
        for ch in t:
            if ch in ["🦊", "🦌", "🌱", "☀️", "🌧️"]:
                L += 2
            elif ch == "\ufe0f":
                pass
            else:
                L += 1
        return L

    def row(t: str):
        pad = max(0, INNER - vislen(t))
        print(f"║ {t}{' ' * pad} ║")

    def sep():
        print("╠" + "═" * (BOX_W - 2) + "╣")

    def top(title: str):
        d = (BOX_W - 2 - len(title) - 2) // 2
        extra = "═" if (len(title) % 2) else ""
        print(f"╔{'═'*d} {title} {'═'*d}{extra}╗")

    def bot():
        print("╚" + "═" * (BOX_W - 2) + "╝")

    # Données extraites du message STATE
    fast = "(FAST)" if data.get("tick_delay", 1.0) < 0.3 else ""
    pred = int(data.get("nb_predators", 0))
    prey = int(data.get("nb_preys", 0))
    grass = int(data.get("grass", 0))

    pred_act = int(data.get("nb_predators_active", 0))
    prey_act = int(data.get("nb_preys_active", 0))

    # Barres visuelles (bornées)
    p_bar = "█" * min(15, pred)
    pr_bar = "░" * min(15, prey)
    g_bar = "░" * min(15, grass // 5)

    # Affichage principal
    top("THE CIRCLE OF LIFE")
    row(f"TICK: {data.get('tick', 0):<6} | DELAY: {data.get('tick_delay', 0.0):.2f}s {fast}")
    sep()
    row(f"PREDATORS : {pred:<3} (act:{pred_act:<2}) {p_bar}")
    row(f"PREYS     : {prey:<3} (act:{prey_act:<2}) {pr_bar}")
    row(f"GRASS     : {grass:<3} {g_bar}")
    sep()

    clim = "DROUGHT" if data.get("drought") else "NORMAL"
    row(f"CLIMATE: {clim}")
    row(f"Growth -> Normal: {data.get('grass_growth_normal', 0):<2} | "
        f"Drought: {data.get('grass_growth_drought', 0):<2}")
    sep()
    row(f"Min/Max Ener.: P {data.get('min_pred_energy', 0.0):>5.1f}/"
        f"{data.get('max_pred_energy', 0.0):<5.1f} | "
        f"R {data.get('min_prey_energy', 0.0):>5.1f}/"
        f"{data.get('max_prey_energy', 0.0):<5.1f}")
    row(f"Births/Deaths: P {data.get('pred_births', 0)}/{data.get('pred_deaths', 0)} | "
        f"R {data.get('prey_births', 0)}/{data.get('prey_deaths', 0)}")
    sep()
    row(f"[H] Hunger Thresh : {data.get('H', 0):<3} | "
        f"[R] Reprod Thresh : {data.get('R', 0):<3}")
    bot()

    print(" [CMD] Quit:q | Drought:d | Speed:+/- | Add:p/o | H:h/j | R:r/f")
    print(" Enter command: ", end="", flush=True)

def main():
    """
    Point d’entrée du display :
    - ouverture des Message Queues SysV
    - lancement initial des individus
    - boucle principale de réception et affichage
    """
    print("Waiting for Environment (SysV MQ)...")
    mq_to_display = open_message_queue(MQ_ENV_TO_DISPLAY_KEY, retries=None, delay=0.1)
    mq_from_display = open_message_queue(MQ_DISPLAY_TO_ENV_KEY, retries=None, delay=0.1)

    start_individuals()

    stop_event = threading.Event()
    env_pid = {"pid": None}
    get_env_pid = lambda: env_pid["pid"]

    # Thread entrée utilisateur
    threading.Thread(
        target=input_loop,
        args=(stop_event, mq_from_display, get_env_pid),
        daemon=True
    ).start()

    last_print = 0.0
    interval = 1.0
    print("Simulation started.")

    try:
        while True:
            # Phase d’arrêt : attendre END depuis env
            if stop_event.is_set():
                end_deadline = time.time() + 2.0
                while time.time() < end_deadline:
                    try:
                        obj, _ = mq_recv_json(mq_to_display, block=False)
                        if obj.get("msg") == "END":
                            break
                    except Exception:
                        time.sleep(0.05)
                break

            # Réception bloquante de l’état global
            obj, _ = mq_recv_json(mq_to_display, block=True)
            msg = obj.get("msg")

            if msg == "END":
                print("\nReceived END signal from Environment.")
                break

            if msg == "STATE":
                data = obj.get("data", {})
                env_pid["pid"] = data.get("env_pid")

                # Limitation de la fréquence d’affichage
                now = time.time()
                if now - last_print >= interval:
                    last_print = now
                    render(data)

    finally:
        print("\nBye.")

if __name__ == "__main__":
    main()
