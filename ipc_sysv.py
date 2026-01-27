# ipc_sysv.py
import json
import struct
import time
from dataclasses import dataclass

import sysv_ipc

# ---- Keys (stables) ----
SHM_KEY = 0x1234
SEM_KEY = 0x5678
MQ_ENV_TO_DISPLAY_KEY = 0x1357
MQ_DISPLAY_TO_ENV_KEY = 0x2468

# Whiteboard format : 7 int32
# H, R, nb_predators, nb_preys, grass, drought_flag, tick_ms
STRUCT_FMT = "iiiiiii"
WHITEBOARD_SIZE = struct.calcsize(STRUCT_FMT)


@dataclass
class Whiteboard:
    H: int
    R: int
    nb_predators: int
    nb_preys: int
    grass: int
    drought: int  # 0/1
    tick_ms: int  # ✅ NEW (ms)


def wb_pack(wb: Whiteboard) -> bytes:
    return struct.pack(
        STRUCT_FMT,
        int(wb.H), int(wb.R),
        int(wb.nb_predators), int(wb.nb_preys),
        int(wb.grass), int(wb.drought),
        int(wb.tick_ms),
    )


def wb_unpack(data: bytes) -> Whiteboard:
    H, R, npred, nprey, grass, drought, tick_ms = struct.unpack(STRUCT_FMT, data)
    return Whiteboard(H, R, npred, nprey, grass, drought, tick_ms)


# ---------------- SYSV OBJECTS HELPERS ----------------

def create_or_replace_shared_memory():
    try:
        old = sysv_ipc.SharedMemory(SHM_KEY)
        old.remove()
    except sysv_ipc.ExistentialError:
        pass
    return sysv_ipc.SharedMemory(SHM_KEY, sysv_ipc.IPC_CREX, size=WHITEBOARD_SIZE)


def open_shared_memory(retries: int | None = 200, delay: float = 0.05):
    """
    Ouvre une SysV SHM existante.
    - retries = None  => attend indéfiniment
    - retries = N     => attend N essais puis fait un dernier essai (exception si absent)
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
    try:
        old = sysv_ipc.Semaphore(SEM_KEY)
        old.remove()
    except sysv_ipc.ExistentialError:
        pass

    sem = sysv_ipc.Semaphore(SEM_KEY, sysv_ipc.IPC_CREX, initial_value=1)

    # init safe (o_time != 0) : on force une première opération semop
    sem.release()
    sem.acquire()
    return sem


def open_semaphore(retries: int | None = 200, delay: float = 0.05):
    """
    Ouvre un SysV semaphore existant + attend qu'il soit initialisé (o_time != 0).
    - retries = None  => attend indéfiniment
    - retries = N     => attend N essais puis fait un dernier essai (exception si absent)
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

    # attendre l'initialisation “safe”
    while not sem.o_time:
        time.sleep(0.05)
    return sem


def create_or_replace_message_queue(key: int):
    try:
        old = sysv_ipc.MessageQueue(int(key))
        old.remove()
    except sysv_ipc.ExistentialError:
        pass
    return sysv_ipc.MessageQueue(int(key), sysv_ipc.IPC_CREX)


def open_message_queue(key: int, retries: int | None = 200, delay: float = 0.05):
    """
    Ouvre une SysV MQ existante.
    - retries = None  => attend indéfiniment (recommandé côté display)
    - retries = N     => attend N essais puis lève l'exception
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
    payload = json.dumps(obj).encode("utf-8")
    mq.send(payload, type=mtype)


def mq_recv_json(mq: sysv_ipc.MessageQueue, block: bool, mtype: int = 0):
    msg, t = mq.receive(block=block, type=mtype)
    return json.loads(msg.decode("utf-8")), t
