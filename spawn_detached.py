# spawn_detached.py
import os, sys

def _devnull():
    fd = os.open("/dev/null", os.O_RDWR)
    for std in (0, 1, 2):
        try: os.dup2(fd, std)
        except OSError: pass
    try: os.close(fd)
    except OSError: pass

def spawn(argv: list[str]) -> None:
    # fork #1
    if os.fork() > 0:
        os._exit(0)

    os.setsid()  # nouvelle session

    # fork #2
    if os.fork() > 0:
        os._exit(0)

    _devnull()
    try: os.chdir("/")
    except OSError: pass

    os.execvpe(argv[0], argv, os.environ)

if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("Usage: spawn_detached.py <cmd> [args...]", file=sys.stderr)
        raise SystemExit(2)
    spawn(sys.argv[1:])
