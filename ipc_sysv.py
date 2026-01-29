# ipc_sysv.py
# Couche IPC System V :
# - définit des clés stables (SHM/SEM/MQ)
# - définit un "whiteboard" binaire (struct) écrit par env et lu par predator/prey
# - fournit des helpers robustes (create/open avec retry) pour SHM, Semaphore, MQ
# - fournit un protocole simple MQ basé sur JSON (encode/decode UTF-8)

import json
import struct
import time
from dataclasses import dataclass

import sysv_ipc

# ---- Keys (stables) ----
# Clés SysV utilisées par tous les processus.
# SHM/SEM : état global minimal (whiteboard)
# MQ : communication env <-> display
SHM_KEY = 0x1234
SEM_KEY = 0x5678
MQ_ENV_TO_DISPLAY_KEY = 0x1357
MQ_DISPLAY_TO_ENV_KEY = 0x2468

# Whiteboard format : 7 int32
# Contenu compact et atomique (struct) pour éviter JSON en SHM.
# H, R, nb_predators, nb_preys, grass, drought_flag, tick_ms
STRUCT_FMT = "iiiiiii"
WHITEBOARD_SIZE = struct.calcsize(STRUCT_FMT)


@dataclass
class Whiteboard:
    # Modèle logique de l’état minimal partagé via SHM
    H: int
    R: int
    nb_predators: int
    nb_preys: int
    grass: int
    drought: int  # 0/1
    tick_ms: int  # tick_delay en millisecondes


def wb_pack(wb: Whiteboard) -> bytes:
    # Sérialisation binaire (struct.pack) du whiteboard
    return struct.pack(
        STRUCT_FMT,
        int(wb.H), int(wb.R),
        int(wb.nb_predators), int(wb.nb_preys),
        int(wb.grass), int(wb.drought),
        int(wb.tick_ms),
    )


def wb_unpack(data: bytes) -> Whiteboard:
    # Désérialisation binaire (struct.unpack) vers un objet Whiteboard
    H, R, npred, nprey, grass, drought, tick_ms = struct.unpack(STRUCT_FMT, data)
    return Whiteboard(H, R, npred, nprey, grass, drought, tick_ms)


# ---------------- SYSV OBJECTS HELPERS ----------------

def create_or_replace_shared_memory():
    """
    Côté env : crée la SHM, en supprimant une instance précédente si elle existe.
    Utilise IPC_CREX pour garantir une création exclusive.
    """
    try:
        old = sysv_ipc.SharedMemory(SHM_KEY)
        old.remove()
    except sysv_ipc.ExistentialError:
        pass
    return sysv_ipc.SharedMemory(SHM_KEY, sysv_ipc.IPC_CREX, size=WHITEBOARD_SIZE)


def open_shared_memory(retries: int | None = 200, delay: float = 0.05):
    """
    Côté clients (predator/prey) : ouvre une SHM existante.
    - retries=None : attend indéfiniment (utile si env démarre avant/ après)
    - retries=N    : tente N fois puis fait un dernier essai (lève si absent)
    """
    if retries is None:
        while True:
            try:
                return sysv_ipc.SharedMemory(SHM_KEY)
            except sysv_ipc.ExistentialError:
                time.sleep(delay)

    for _ in range(retries):
        try:
            return sysv_ipc.SharedMemory(SHM_KEY)
        except sysv_ipc.ExistentialError:
            time.sleep(delay)

    return sysv_ipc.SharedMemory(SHM_KEY)


def create_or_replace_semaphore():
    """
    Côté env : crée le sémaphore binaire associé à la SHM.
    initial_value=1 => mutex pour protéger lecture/écriture du whiteboard.
    """
    try:
        old = sysv_ipc.Semaphore(SEM_KEY)
        old.remove()
    except sysv_ipc.ExistentialError:
        pass

    sem = sysv_ipc.Semaphore(SEM_KEY, sysv_ipc.IPC_CREX, initial_value=1)

    # Initialisation “safe” : certaines implémentations utilisent o_time pour indiquer
    # que le sémaphore a déjà été utilisé (semop). On force une opération.
    sem.release()
    sem.acquire()
    return sem


def open_semaphore(retries: int | None = 200, delay: float = 0.05):
    """
    Côté clients : ouvre le sémaphore existant et attend l'initialisation.
    Le wait sur sem.o_time évite que des clients utilisent un sémaphore non prêt.
    """
    if retries is None:
        while True:
            try:
                sem = sysv_ipc.Semaphore(SEM_KEY)
                break
            except sysv_ipc.ExistentialError:
                time.sleep(delay)
    else:
        sem = None
        for _ in range(retries):
            try:
                sem = sysv_ipc.Semaphore(SEM_KEY)
                break
            except sysv_ipc.ExistentialError:
                time.sleep(delay)

        if sem is None:
            sem = sysv_ipc.Semaphore(SEM_KEY)

    # Attendre que le sémaphore ait déjà subi une opération (o_time != 0)
    while not sem.o_time:
        time.sleep(0.05)
    return sem


def create_or_replace_message_queue(key: int):
    """
    Côté env : crée/remplace une MQ.
    On supprime d’abord l’ancienne pour éviter de relire des messages stale.
    """
    try:
        old = sysv_ipc.MessageQueue(int(key))
        old.remove()
    except sysv_ipc.ExistentialError:
        pass
    return sysv_ipc.MessageQueue(int(key), sysv_ipc.IPC_CREX)


def open_message_queue(key: int, retries: int | None = 200, delay: float = 0.05):
    """
    Ouvre une MQ existante.
    - retries=None : attend indéfiniment (typique côté display)
    - retries=N    : tente N fois puis lève si absent
    """
    key = int(key)

    if retries is None:
        while True:
            try:
                return sysv_ipc.MessageQueue(key)
            except sysv_ipc.ExistentialError:
                time.sleep(delay)

    for _ in range(retries):
        try:
            return sysv_ipc.MessageQueue(key)
        except sysv_ipc.ExistentialError:
            time.sleep(delay)

    return sysv_ipc.MessageQueue(key)


# -------------- MQ protocol (JSON bytes) --------------

def mq_send_json(mq: sysv_ipc.MessageQueue, obj: dict, mtype: int = 1):
    # Envoi d’un objet Python via MQ : sérialisation JSON -> bytes UTF-8
    payload = json.dumps(obj).encode("utf-8")
    mq.send(payload, type=mtype)


def mq_recv_json(mq: sysv_ipc.MessageQueue, block: bool, mtype: int = 0):
    # Réception via MQ : bytes UTF-8 -> JSON -> dict Python
    msg, t = mq.receive(block=block, type=mtype)
    return json.loads(msg.decode("utf-8")), t
