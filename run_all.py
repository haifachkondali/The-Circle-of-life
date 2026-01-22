# run_all.py
import subprocess
import sys

def main():
    try:
        subprocess.run([sys.executable, "display.py"])
    except KeyboardInterrupt:
        pass

if __name__ == "__main__":
    main()