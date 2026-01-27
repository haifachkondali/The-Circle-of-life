# ipc_bootstrap.py
from multiprocessing.managers import BaseManager

class BootstrapManager(BaseManager):
    pass

# client side register
BootstrapManager.register("get_env_pid")
BootstrapManager.register("get_shm_key")
BootstrapManager.register("get_sem_key")
BootstrapManager.register("get_mq_env_to_display_key")
BootstrapManager.register("get_mq_display_to_env_key")
