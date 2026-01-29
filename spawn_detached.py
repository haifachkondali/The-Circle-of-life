# spawn_detached.py
# Helper système : lancement d’un processus totalement détaché (double-fork).
# Objectif :
# - éviter toute relation parent/enfant entre le lanceur (env/display) et l’individu
# - éviter les zombies (le parent immédiat exit)
# - éviter la propagation de signaux et l’attachement au terminal
# Le processus final devient un enfant de init/systemd (selon l’OS).

import os, sys

def _devnull():
    # Redirige stdin/stdout/stderr vers /dev/null (pas de pollution console)
    fd = os.open("/dev/null", os.O_RDWR)
    for std in (0, 1, 2):
        try:
            os.dup2(fd, std)
        except OSError:
            pass
    try:
        os.close(fd)
    except OSError:
        pass

def spawn(argv: list[str]) -> None:
    """
    Double-fork classique :
    1) fork : le parent sort immédiatement (évite zombie + libère le lanceur)
    2) setsid : crée une nouvelle session (détache du terminal)
    3) fork : empêche de redevenir leader de session (démon-like)
    4) redirection /dev/null + chdir("/") + exec du vrai programme
    """

    # fork #1 : le parent quitte -> l'enfant devient orphelin, récupéré par init/systemd
    if os.fork() > 0:
        os._exit(0)

    # Détachement du terminal : nouvelle session / nouveau groupe de processus
    os.setsid()

    # fork #2 : garantit que le process final ne sera pas leader de session
    if os.fork() > 0:
        os._exit(0)

    # I/O vers /dev/null pour éviter tout lien avec le terminal d'origine
    _devnull()

    # Se placer dans un répertoire neutre (évite garder un cwd monté/verrouillé)
    try:
        os.chdir("/")
    except OSError:
        pass

    # Remplace le processus courant par la commande demandée
    os.execvpe(argv[0], argv, os.environ)

if __name__ == "__main__":
    # Interface CLI minimale : spawn_detached.py <cmd> [args...]
    if len(sys.argv) < 2:
        print("Usage: spawn_detached.py <cmd> [args...]", file=sys.stderr)
        raise SystemExit(2)
    spawn(sys.argv[1:])
