#!/usr/bin/env python3
"""Supervisor for the Hunyuan3D 8-NPU service.

Starts one worker per NPU, waits for every model to be resident, then starts the
router. Workers are assigned a role up front:

    workers 1 .. (TOTAL - MV_WORKERS)  -> single     (dit-v2-0)
    workers (TOTAL - MV_WORKERS + 1) .. TOTAL -> multiview (dit-v2-mv)

TOTAL and MV_WORKERS come from the environment (default 8 / 2), so the split can
be rebalanced without touching code.
"""
import json
import os
import signal
import subprocess
import sys
import time
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

BASE = Path(os.environ.get('HUNYUAN3D_HOME', '/opt/hunyuan3d-ascend-8npu'))
SERVICE = BASE / 'service'
WORK = BASE / 'src/cann-recipes-embodied-ai/3d_vision/Hunyuan3D'
RECIPE_ROOT = BASE / 'src/cann-recipes-embodied-ai'
PYTHON = BASE / 'venv/bin/python'
LOGS = BASE / 'logs'
READY_FILE = SERVICE / 'ready.json'
PIDS_FILE = SERVICE / 'pids.json'
ROUTER_PORT = int(os.environ.get('ROUTER_PORT', '18080'))
TOTAL_WORKERS = int(os.environ.get('TOTAL_WORKERS', '8'))
MV_WORKERS = int(os.environ.get('MV_WORKERS', '2'))
DUAL_ROLE = os.environ.get('DUAL_ROLE', '1').lower() in ('1', 'true', 'yes')
STARTUP_DEADLINE = int(os.environ.get('STARTUP_DEADLINE', '1800'))
children = {}
log_files = {}
stopping = False


def log(message):
    print(f'{datetime.now(timezone.utc).isoformat()} {message}', flush=True)


def role_for(index):
    """index is 1-based worker id.

    DUAL_ROLE=1  -> every card loads both DiTs and can serve either endpoint
    otherwise    -> the last MV_WORKERS cards are multiview-only
    """
    if DUAL_ROLE:
        return 'any'
    if MV_WORKERS <= 0:
        return 'single'
    return 'multiview' if index > TOTAL_WORKERS - MV_WORKERS else 'single'


def write_pids():
    payload = {
        'supervisor': os.getpid(),
        'roles': {name: role_for(int(name.split('-')[1])) for name in children if name.startswith('worker-')},
        'children': {name: proc.pid for name, proc in children.items()},
    }
    PIDS_FILE.write_text(json.dumps(payload, indent=2), encoding='utf-8')


def spawn(name, script, env):
    log_path = LOGS / f'{name}.log'
    log_files[name] = open(log_path, 'a', buffering=1)
    proc = subprocess.Popen(
        [str(PYTHON), str(script)],
        cwd=str(WORK),
        env=env,
        stdout=log_files[name],
        stderr=subprocess.STDOUT,
        start_new_session=True,
    )
    children[name] = proc
    write_pids()
    log(f'Started {name}, pid={proc.pid}, role={role_for(int(name.split("-")[1])) if name.startswith("worker-") else "n/a"}')


def worker_env(index):
    env = os.environ.copy()
    env.update({
        'NPU_ID': str(index - 1),
        'WORKER_ID': str(index),
        'WORKER_ROLE': role_for(index),
        'WORKER_PORT': str(18200 + index),
        'ASCEND_RT_VISIBLE_DEVICES': str(index - 1),
        'PATH': f'{BASE}/venv/bin:' + env.get('PATH', ''),
        'LD_LIBRARY_PATH': env.get('LD_LIBRARY_PATH', ''),
        'PYTHONPATH': f'{SERVICE}:{WORK}:{RECIPE_ROOT}:' + env.get('PYTHONPATH', ''),
        'TMPDIR': str(BASE / 'tmp'),
        'TORCH_EXTENSIONS_DIR': str(BASE / 'packages/torch-extensions'),
        'HF_HOME': str(BASE / 'packages/huggingface'),
        'HY3DGEN_MODELS': str(BASE / 'models'),
        'HF_HUB_OFFLINE': '1',
        'TRANSFORMERS_OFFLINE': '1',
        'U2NET_HOME': str(BASE / 'models/rembg'),
        'PYTHONUNBUFFERED': '1',
        'MULTI_THREAD': 'true',
        'USE_RENDER_NPU': 'false',
        'SAVE_RENDER': 'false',
    })
    return env


def router_env():
    env = os.environ.copy()
    env.update({
        'PATH': f'{BASE}/venv/bin:' + env.get('PATH', ''),
        'LD_LIBRARY_PATH': env.get('LD_LIBRARY_PATH', ''),
        'PYTHONPATH': f'{SERVICE}:{WORK}:{RECIPE_ROOT}:' + env.get('PYTHONPATH', ''),
        'PYTHONUNBUFFERED': '1',
        'ROUTER_PORT': str(ROUTER_PORT),
    })
    return env


def start_worker(index):
    spawn(f'worker-{index}', SERVICE / 'worker_npu.py', worker_env(index))


def start_router():
    spawn('router', SERVICE / 'router.py', router_env())


def health(url, timeout=2):
    try:
        with urllib.request.urlopen(url, timeout=timeout) as response:
            if response.status != 200:
                return False
            payload = json.loads(response.read().decode('utf-8'))
            return bool(payload.get('model_ready', True))
    except Exception:
        return False


def wait_for_workers():
    deadline = time.monotonic() + STARTUP_DEADLINE
    expected = {f'worker-{index}' for index in range(1, TOTAL_WORKERS + 1)}
    while time.monotonic() < deadline:
        ready = set()
        for index in range(1, TOTAL_WORKERS + 1):
            if health(f'http://127.0.0.1:{18200 + index}/health'):
                ready.add(f'worker-{index}')
            proc = children.get(f'worker-{index}')
            if proc is not None and proc.poll() is not None:
                raise RuntimeError(f'worker-{index} exited during startup with code {proc.returncode}')
        if ready == expected:
            by_role = {}
            for index in range(1, TOTAL_WORKERS + 1):
                by_role.setdefault(role_for(index), []).append(index)
            log(f'All {TOTAL_WORKERS} model workers are ready; roles={by_role}')
            return by_role
        log(f'Waiting for model workers: {len(ready)}/{TOTAL_WORKERS} ready')
        time.sleep(10)
    raise TimeoutError(f'Timed out waiting for {TOTAL_WORKERS} model workers')


def stop_all():
    global stopping
    if stopping:
        return
    stopping = True
    READY_FILE.unlink(missing_ok=True)
    for name, proc in list(children.items()):
        if proc.poll() is None:
            log(f'Terminating {name}, pid={proc.pid}')
            try:
                proc.terminate()
            except ProcessLookupError:
                pass
    deadline = time.monotonic() + 20
    for proc in children.values():
        remaining = max(0.1, deadline - time.monotonic())
        try:
            proc.wait(timeout=remaining)
        except subprocess.TimeoutExpired:
            proc.kill()
    for file in log_files.values():
        try:
            file.close()
        except Exception:
            pass


def signal_handler(signum, frame):
    log(f'Received signal {signum}')
    stop_all()


def main():
    global children
    LOGS.mkdir(parents=True, exist_ok=True)
    READY_FILE.unlink(missing_ok=True)
    signal.signal(signal.SIGTERM, signal_handler)
    signal.signal(signal.SIGINT, signal_handler)
    write_pids()
    try:
        for index in range(1, TOTAL_WORKERS + 1):
            start_worker(index)
        by_role = wait_for_workers()
        start_router()
        deadline = time.monotonic() + 120
        while not health(f'http://127.0.0.1:{ROUTER_PORT}/health'):
            if children['router'].poll() is not None:
                raise RuntimeError(f"Router exited with code {children['router'].returncode}")
            if time.monotonic() > deadline:
                raise TimeoutError('Router did not become ready')
            time.sleep(1)
        READY_FILE.write_text(json.dumps({
            'ready': True,
            'router': f'http://0.0.0.0:{ROUTER_PORT}',
            'workers': TOTAL_WORKERS,
            'max_concurrency': TOTAL_WORKERS,
            'roles': by_role,
            'timestamp': datetime.now(timezone.utc).isoformat(),
        }, indent=2), encoding='utf-8')
        log(f'Service ready on port {ROUTER_PORT}, roles={by_role}')
        while not stopping:
            for index in range(1, TOTAL_WORKERS + 1):
                name = f'worker-{index}'
                proc = children[name]
                if proc.poll() is not None:
                    log(f'{name} exited with code {proc.returncode}; restarting in 10s')
                    time.sleep(10)
                    start_worker(index)
            router = children['router']
            if router.poll() is not None:
                raise RuntimeError(f'Router exited with code {router.returncode}')
            time.sleep(5)
    except Exception as exc:
        log(f'Supervisor failure: {type(exc).__name__}: {exc}')
        stop_all()
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
