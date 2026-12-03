"""Hunyuan3D 8-NPU router.

Two endpoints share one worker pool and are routed by capability:

    POST /generate      single-view      (dit-v2-0)   -> workers with 'single'
    POST /generate_mv   multiview        (dit-v2-mv)  -> workers with 'multiview'

A worker reports its role in /health (single | multiview | any). Roles are read
at startup, so the supervisor stays the single source of truth for how the eight
cards are divided (MV_WORKERS=... or DUAL_ROLE=1).

CONTRACT: both endpoints are SYNCHRONOUS. The call blocks until the GLB is
written and returns the generation report (asset_id, glb_url, timings, sha256).
An async/queued front-end is expected to wrap this layer: enqueue, call, store
the report, expose a job id. Nothing here keeps cross-request state beyond the
in-flight counter.

NOTE: the unauthenticated GLB is served from /assets/{worker}/{asset_id}.glb and
the router binds 0.0.0.0:18080, so keep it behind your own gateway/auth.
"""
import asyncio
import os
import re
import time
from pathlib import Path

import httpx
import uvicorn
from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse

BASE = Path(os.environ.get('HUNYUAN3D_HOME', '/opt/hunyuan3d-ascend-8npu'))
OUTPUT_ROOT = BASE / 'outputs' / 'service'
WORKER_PORTS = [int(p) for p in os.environ.get('WORKER_PORTS', '18201,18202,18203,18204,18205,18206,18207,18208').split(',')]
WORKERS = [f'http://127.0.0.1:{port}' for port in WORKER_PORTS]
VIEW_KEYS = ('front', 'left', 'back', 'right')
MAX_UPLOAD = 25 * 1024 * 1024

app = FastAPI(title='Hunyuan3D 8-NPU Service', version='1.1')
client = None
free_workers = asyncio.Queue()      # indices of idle workers
capabilities = {}                   # index -> {'single','multiview'}
pending_requests = 0


async def _fetch_health(index):
    try:
        response = await client.get(f'{WORKERS[index]}/health', timeout=5.0)
        response.raise_for_status()
        return response.json()
    except Exception as exc:
        return {'worker_id': index + 1, 'model_ready': False, 'role': None,
                'error': f'{type(exc).__name__}: {exc}'}


async def discover_capabilities(deadline_s=180):
    """Populate the free-worker queue once every worker reports ready + role."""
    started = time.monotonic()
    while True:
        results = await asyncio.gather(*(_fetch_health(i) for i in range(len(WORKERS))))
        found = {}
        for index, payload in enumerate(results):
            role = payload.get('role')
            if not payload.get('model_ready'):
                continue
            if role == 'any':
                found[index] = {'single', 'multiview'}
            elif role == 'multiview':
                found[index] = {'multiview'}
            elif role == 'single':
                found[index] = {'single'}
            else:
                caps = payload.get('capabilities') or []
                if caps:
                    found[index] = set(caps)
        if len(found) == len(WORKERS) or time.monotonic() - started > deadline_s:
            for index, caps in sorted(found.items()):
                capabilities[index] = caps
                await free_workers.put(index)
            return
        await asyncio.sleep(2)


@app.on_event('startup')
async def startup():
    global client
    client = httpx.AsyncClient(timeout=httpx.Timeout(3600.0, connect=3.0))
    await discover_capabilities()


@app.on_event('shutdown')
async def shutdown():
    if client is not None:
        await client.aclose()


@app.get('/')
async def root():
    return {
        'service': 'Hunyuan3D-2.0',
        'worker_capabilities': {f'worker-{i + 1}': sorted(c) for i, c in capabilities.items()},
        'free_workers': free_workers.qsize(),
        'endpoints': ['/health', '/generate', '/generate_mv', '/assets/{worker}/{filename}'],
    }


@app.get('/health')
async def health():
    workers = await asyncio.gather(*(_fetch_health(i) for i in range(len(WORKERS))))
    ready = sum(bool(w.get('model_ready')) for w in workers)
    return {
        'status': 'ok' if ready == len(WORKERS) else ('degraded' if ready else 'down'),
        'max_concurrency': len(WORKERS),
        'ready_workers': ready,
        'busy_workers': sum(bool(w.get('busy')) for w in workers),
        'idle_workers': free_workers.qsize(),
        'pending_requests': pending_requests,
        'capacity': {
            kind: sum(1 for caps in capabilities.values() if kind in caps)
            for kind in ('single', 'multiview')
        },
        'workers': workers,
    }


@app.get('/ready')
async def ready():
    result = await health()
    if result['status'] != 'ok':
        raise HTTPException(status_code=503, detail=result)
    return result


async def _dispatch(kind, path, files, data):
    """Wait for an idle worker that supports `kind`, call it, hand it back."""
    global pending_requests
    if not any(kind in caps for caps in capabilities.values()):
        raise HTTPException(status_code=503, detail=f'no worker is configured for {kind} jobs')

    pending_requests += 1
    queue_started = time.time()
    parked = []
    index = None
    try:
        while True:
            candidate = await free_workers.get()
            if kind in capabilities.get(candidate, ()):
                index = candidate
                break
            parked.append(candidate)
            if len(parked) >= len(capabilities):
                raise HTTPException(status_code=503, detail=f'no idle worker can serve {kind} jobs')
        queue_wait = time.time() - queue_started

        response = await client.post(f'{WORKERS[index]}{path}', files=files, data=data)
        if response.status_code != 200:
            raise HTTPException(status_code=response.status_code, detail=response.text)
        result = response.json()
        result['queue_wait_seconds'] = round(queue_wait, 3)
        result['max_concurrency'] = len(WORKERS)
        return result
    finally:
        if index is not None:
            await free_workers.put(index)
        for parked_index in parked:
            await free_workers.put(parked_index)
        pending_requests -= 1


async def _collect(fields, required):
    files = {}
    for key in VIEW_KEYS:
        upload = fields.get(key)
        if upload is None:
            continue
        data = await upload.read()
        if not data:
            raise HTTPException(status_code=400, detail=f'Empty image for view {key}')
        if len(data) > MAX_UPLOAD:
            raise HTTPException(status_code=413, detail=f'View {key} exceeds 25MiB limit')
        files[key] = (upload.filename or f'{key}.png', data,
                      upload.content_type or 'application/octet-stream')
    missing = [k for k in required if k not in files]
    if missing:
        raise HTTPException(status_code=400, detail=f'missing required view(s): {", ".join(missing)}')
    return files


@app.post('/generate')
async def generate(
    file: UploadFile = File(...),
    steps: int = Form(100),
    seed: int = Form(12345),
    face_count: int = Form(20000),
):
    data = await file.read()
    if not data:
        raise HTTPException(status_code=400, detail='Empty image')
    if len(data) > MAX_UPLOAD:
        raise HTTPException(status_code=413, detail='Image exceeds 25MiB limit')
    return await _dispatch(
        'single',
        '/generate',
        {'file': (file.filename or 'input.png', data, file.content_type or 'application/octet-stream')},
        {'steps': str(steps), 'seed': str(seed), 'face_count': str(face_count)},
    )


@app.post('/generate_mv')
async def generate_mv(
    front: UploadFile = File(...),
    left: UploadFile | None = File(None),
    back: UploadFile | None = File(None),
    right: UploadFile | None = File(None),
    steps: int = Form(100),
    seed: int = Form(12345),
    face_count: int = Form(20000),
):
    files = await _collect(
        {'front': front, 'left': left, 'back': back, 'right': right},
        required=('front',),
    )
    return await _dispatch(
        'multiview',
        '/generate_mv',
        files,
        {'steps': str(steps), 'seed': str(seed), 'face_count': str(face_count)},
    )


@app.get('/assets/{worker}/{filename}')
async def download_asset(worker: str, filename: str):
    if not re.fullmatch(r'worker-([1-8])', worker) or not re.fullmatch(r'[a-f0-9]{32}\.glb', filename):
        raise HTTPException(status_code=404, detail='Asset not found')
    directory = (OUTPUT_ROOT / worker).resolve()
    path = (directory / filename).resolve()
    if path.parent != directory or not path.is_file():
        raise HTTPException(status_code=404, detail='Asset not found')
    return FileResponse(path, media_type='model/gltf-binary', filename=filename)


if __name__ == '__main__':
    uvicorn.run(app, host='0.0.0.0', port=int(os.environ.get('ROUTER_PORT', '18080')), workers=1, log_level='info')
