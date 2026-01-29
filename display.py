# display.py (optimized for 5 essential scenarios)
import os, sys, time, json, random, signal, threading, subprocess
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
DEFAULT_SCENARIO = CONFIG.get("defaults", {}).get("scenario", "equilibrium")

def here(name: str) -> str:
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), name)

def clear_screen():
    os.system("cls" if os.name == "nt" else "clear")

def print_scenario_menu():
    """Display scenario selection menu"""
    clear_screen()
    print("=" * 75)
    print(" " * 22 + "🌍 THE CIRCLE OF LIFE 🌍")
    print("=" * 75)
    print()
    print("📋 SELECT YOUR SCENARIO")
    print("-" * 75)
    
    # Display each scenario with details
    for i, (name, scenario) in enumerate(SCENARIOS.items(), 1):
        desc = scenario.get("description", "No description")
        pred = scenario.get("predators", "?")
        prey = scenario.get("preys", "?")
        comment = scenario.get("comment", "")
        
        print(f"\n{i}. {name.upper()}")
        print(f"   📝 {desc}")
        print(f"   🦊 {pred:2} predators | 🦌 {prey:2} preys")
        if comment:
            print(f"   💡 {comment}")
    
    print()
    print("-" * 75)
    print(f"💡 Press Enter to use default: {DEFAULT_SCENARIO}")
    print(f"💡 Type scenario name or number (1-{len(SCENARIOS)})")
    print("-" * 75)
    print()

def choose_initial_counts():
    """Interactive scenario selection"""
    print_scenario_menu()
    
    scenario_list = list(SCENARIOS.keys())
    
    while True:
        try:
            s = input(f"🎮 Choose scenario [{DEFAULT_SCENARIO}]: ").strip().lower()
        except (EOFError, KeyboardInterrupt):
            print("\n👋 Goodbye!")
            raise SystemExit(0)
        
        # Empty input = default
        if not s:
            s = DEFAULT_SCENARIO
        
        # Number input (1-5)
        if s.isdigit():
            idx = int(s) - 1
            if 0 <= idx < len(scenario_list):
                s = scenario_list[idx]
            else:
                print(f"❌ Invalid number. Choose 1-{len(scenario_list)}")
                continue
        
        # Valid scenario name
        if s in SCENARIOS:
            cfg = SCENARIOS[s]
            pred = int(cfg.get("predators", 5))
            prey = int(cfg.get("preys", 20))
            
            desc = cfg.get("description", "")
            print(f"\n✅ Selected: {s.upper()}")
            print(f"   {desc}")
            print(f"   🦊 {pred} predators | 🦌 {prey} preys")
            print()
            
            return pred, prey
        
        # Unknown
        print(f"\n❌ Unknown scenario: '{s}'")
        print()

def spawn_detached(argv: list[str]) -> None:
    helper = here("spawn_detached.py")
    subprocess.run([sys.executable, helper, *argv],
                   stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                   check=False)

def spawn_kind(kind: str):
    script = "predator.py" if kind == "predator" else "prey.py"
    spawn_detached([sys.executable, here(script)])

def start_individuals():
    nb_pred, nb_prey = choose_initial_counts()
    print(f"🚀 Spawning {nb_pred} predators and {nb_prey} preys...")
    for _ in range(nb_pred): spawn_kind("predator")
    for _ in range(nb_prey): spawn_kind("prey")
    print("✅ All individuals spawned!")
    time.sleep(1)

def stop_everything(stop_event, mq_from_display):
    try: mq_send_json(mq_from_display, {"cmd": "STOP"})
    except Exception: pass
    stop_event.set()

def input_loop(stop_event, mq_from_display, get_env_pid):
    mq_map = {
        "h": "INC_H", "j": "DEC_H", "r": "INC_R", "f": "DEC_R",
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

        if cmd == "q":
            stop_everything(stop_event, mq_from_display)

        elif cmd == "d":
            pid = get_env_pid()
            if pid:
                try: os.kill(pid, signal.SIGUSR1)
                except Exception: pass

        elif cmd == "p":
            spawn_kind("predator")
        elif cmd == "o":
            spawn_kind("prey")

        elif cmd in mq_map:
            try: mq_send_json(mq_from_display, {"cmd": mq_map[cmd]})
            except Exception: pass

def render(data: dict):
    clear_screen()

    BOX_W = 62
    INNER = BOX_W - 4

    def vislen(t: str) -> int:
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

    fast = "(FAST)" if data.get("tick_delay", 1.0) < 0.3 else ""
    pred = int(data.get("nb_predators", 0))
    prey = int(data.get("nb_preys", 0))
    grass = int(data.get("grass", 0))

    pred_act = int(data.get("nb_predators_active", 0))
    prey_act = int(data.get("nb_preys_active", 0))

    p_bar = "█" * min(15, pred)
    pr_bar = "░" * min(15, prey)
    g_bar = "░" * min(15, grass // 5)

    top("THE CIRCLE OF LIFE")
    row(f"TICK: {data.get('tick', 0):<6} | DELAY: {data.get('tick_delay', 0.0):.2f}s {fast}")
    sep()
    row(f"🦊 PREDATORS : {pred:<3} (act:{pred_act:<2}) {p_bar}")
    row(f"🦌 PREYS     : {prey:<3} (act:{prey_act:<2}) {pr_bar}")
    row(f"🌱 GRASS     : {grass:<3} {g_bar}")
    sep()

    clim = "DROUGHT ☀️ " if data.get("drought") else "NORMAL 🌧️  "
    row(f"CLIMATE: {clim}")
    row(f"Growth -> Normal: {data.get('grass_growth_normal', 0):<2} | Drought: {data.get('grass_growth_drought', 0):<2}")
    sep()
    row(f"Min/Max Ener.: 🦊 {data.get('min_pred_energy', 0.0):>5.1f}/{data.get('max_pred_energy', 0.0):<5.1f} | "
        f"🦌 {data.get('min_prey_energy', 0.0):>5.1f}/{data.get('max_prey_energy', 0.0):<5.1f}")
    row(f"Births/Deaths: 🦊 {data.get('pred_births', 0)}/{data.get('pred_deaths', 0)}   | 🦌 {data.get('prey_births', 0)}/{data.get('prey_deaths', 0)}")
    sep()
    row(f"[H] Hunger Thresh : {data.get('H', 0):<3} | [R] Reprod Thresh : {data.get('R', 0):<3}")
    bot()

    print(" [CMD] Quit:q | Drought:d | Speed:+/- | Add:p/o | H:h/j | R:r/f")
    print(" Enter command: ", end="", flush=True)

def main():
    print("Waiting for Environment (SysV MQ)...")
    mq_to_display = open_message_queue(MQ_ENV_TO_DISPLAY_KEY, retries=None, delay=0.1)
    mq_from_display = open_message_queue(MQ_DISPLAY_TO_ENV_KEY, retries=None, delay=0.1)

    start_individuals()

    stop_event = threading.Event()
    env_pid = {"pid": None}
    get_env_pid = lambda: env_pid["pid"]

    threading.Thread(target=input_loop, args=(stop_event, mq_from_display, get_env_pid), daemon=True).start()

    last_print = 0.0
    interval = 1.0
    print("🎬 Simulation started!")

    try:
        while True:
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

            obj, _ = mq_recv_json(mq_to_display, block=True)
            msg = obj.get("msg")

            if msg == "END":
                print("\nReceived END signal from Environment.")
                break

            if msg == "STATE":
                data = obj.get("data", {})
                env_pid["pid"] = data.get("env_pid")

                now = time.time()
                if now - last_print >= interval:
                    last_print = now
                    render(data)

    finally:
        print("\n👋 Bye!")

if __name__ == "__main__":
    main()

