import multiprocessing as mp
import socket
import time
import signal

HOST = "127.0.0.1"
PORT = 50000

def env_loop(shared_data):
    """
    shared_data : Manager.dict() avec :
    - 'grass': int
    - 'num_preys': int
    - 'num_preds': int
    """
    grass_growth = 2
    
    tick = 0
    while True:
        tick += 1
        
        # Herbe pousse
        shared_data['grass'] += grass_growth
        
        print(f"[ENV] Tick {tick}: Grass={shared_data['grass']}, "
              f"Preys={shared_data['num_preys']}, Preds={shared_data['num_preds']}")
        
        time.sleep(1)  # 1s par tick

if __name__ == "__main__":
    manager = mp.Manager()
    shared_data = manager.dict()
    shared_data['grass'] = 10
    shared_data['num_preys'] = 1
    shared_data['num_preds'] = 1
    
    env_process = mp.Process(target=env_loop, args=(shared_data,))
    env_process.start()
    
    env_process.join()
