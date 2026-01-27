# run_all.py
import subprocess
import sys
import time

def main():
    env_proc = subprocess.Popen([sys.executable, "env.py"])
    try:
        # laisse env créer SHM/SEM/MQ
        time.sleep(0.8)
        subprocess.run([sys.executable, "display.py"])
    finally:
        try:
            env_proc.terminate()
        except Exception:
            pass

if __name__ == "__main__":
    main()
