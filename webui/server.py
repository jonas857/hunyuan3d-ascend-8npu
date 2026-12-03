#!/usr/bin/env python3
"""Hunyuan3D Kids Workbench - friendly web frontend on port 3094.

Serves a static single-page UI and a small async job queue in front of the
Hunyuan3D 8-NPU router (http://127.0.0.1:18080), whose /generate call is
synchronous and long (~100-250 s).  We keep jobs in memory + jobs.json so the
browser can poll for progress instead of holding one HTTP request open.
"""
import asyncio
import json
import os
import time
import uuid
from contextlib import contextmanager
from pathlib import Path

try:
    import fcntl
except ImportError:  # pragma: no cover - Linux production uses fcntl
    fcntl = None

import httpx
from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from starlette.concurrency import run_in_threadpool

BASE = Path(os.environ.get('HUNYUAN3D_HOME', '/opt/hunyuan3d-ascend-8npu'))
WEBUI = BASE / 'webui'
STATIC = WEBUI / 'static'
UPLOADS = WEBUI / 'uploads'
THUMBS = WEBUI / 'thumbs'
JOBS_FILE = WEBUI / 'jobs.json'
JOBS_LOCK_FILE = WEBUI / 'jobs.lock'
OUTPUT_ROOT = BASE / 'outputs' / 'service'
REPORT_INDEX_TTL = 10
LEGACY_STALE_SECONDS = 1800
ROUTER = os.environ.get('HUNYUAN3D_ROUTER_URL', 'http://127.0.0.1:18080')
ALLOWED_EXT = {'.png', '.jpg', '.jpeg', '.webp', '.bmp'}
VIEW_KEYS = ('front', 'left', 'back', 'right')
MAX_UPLOAD = 15 * 1024 * 1024
MAX_STORED_JOBS = 300

for directory in (STATIC, UPLOADS, THUMBS):
    directory.mkdir(parents=True, exist_ok=True)

app = FastAPI(title='Hunyuan3D Kids Workbench', version='1.0')
client = None
jobs = {}
save_lock = asyncio.Lock()
report_index_started = 0.0
report_index_by_seed = {}


def _job_version(job):
    return float(job.get('updated_at') or job.get('finished_at') or
                 job.get('started_at') or job.get('created_at') or 0)


def _touch(job):
    job['updated_at'] = time.time()


def _merge_job(job_id, incoming):
    """Merge by revision without replacing a live object held by run_job."""
    current = jobs.get(job_id)
    if current is None:
        jobs[job_id] = incoming
        return
    # A local update always wins ties with the disk record it came from.
    if _job_version(incoming) > _job_version(current):
        current.clear()
        current.update(incoming)


def _owner_alive(job):
    pid = job.get('owner_pid')
    if not pid:
        return False
    try:
        return b'webui/server.py' in Path(f'/proc/{pid}/cmdline').read_bytes()
    except (FileNotFoundError, ProcessLookupError, PermissionError, OSError):
        return False


def load_jobs():
    global jobs
    jobs = _read_jobs_file()
    now = time.time()
    for job in jobs.values():
        if job.get('status') not in ('queued', 'running'):
            continue
        if job.get('owner_pid'):
            interrupted = not _owner_alive(job)
        else:
            # Legacy records have no owner; only expire genuinely old entries.
            interrupted = now - _job_version(job) > LEGACY_STALE_SECONDS
        if interrupted:
            job['status'] = 'failed'
            job['finished_at'] = now
            job['error'] = '服务重启，任务中断，请重新生成'
            job['updated_at'] = now


def _read_jobs_file():
    try:
        if JOBS_FILE.is_file():
            data = json.loads(JOBS_FILE.read_text(encoding='utf-8'))
            return {j['id']: j for j in data if isinstance(j, dict) and 'id' in j}
    except Exception:
        pass
    return {}


def sync_jobs_from_disk():
    """Merge newer records from other WebUI processes, preserving local updates."""
    for job_id, job in _read_jobs_file().items():
        _merge_job(job_id, job)


@contextmanager
def _jobs_file_lock():
    with JOBS_LOCK_FILE.open('a') as handle:
        if fcntl is not None:
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
        try:
            yield
        finally:
            if fcntl is not None:
                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


async def save_jobs():
    async with save_lock:
        with _jobs_file_lock():
            sync_jobs_from_disk()
            ordered = sorted(jobs.values(), key=lambda j: j.get('created_at', 0), reverse=True)
            data = ordered[:MAX_STORED_JOBS]
            tmp = JOBS_FILE.with_name(f'.jobs.{os.getpid()}.{uuid.uuid4().hex}.tmp')
            try:
                tmp.write_text(json.dumps(data, ensure_ascii=False), encoding='utf-8')
                os.replace(tmp, JOBS_FILE)
            finally:
                tmp.unlink(missing_ok=True)


@app.on_event('startup')
async def startup():
    global client
    client = httpx.AsyncClient(timeout=httpx.Timeout(1800.0, connect=5.0))
    load_jobs()
    await save_jobs()


@app.on_event('shutdown')
async def shutdown():
    if client is not None:
        await client.aclose()


@app.get('/api/status')
async def status():
    try:
        response = await client.get(f'{ROUTER}/health', timeout=5.0)
        payload = response.json()
        payload['reachable'] = True
        return payload
    except Exception as exc:
        return {'reachable': False, 'status': 'down', 'ready_workers': 0,
                'busy_workers': 0, 'pending_requests': 0, 'error': str(exc)}


def public_job(job):
    return {k: v for k, v in job.items() if k not in ('glb_path', 'owner_pid')}


def ensure_stl(glb_path):
    """Convert once and cache beside the GLB; replace atomically on concurrent requests."""
    stl_path = glb_path.with_suffix('.stl')
    if stl_path.is_file() and stl_path.stat().st_mtime_ns >= glb_path.stat().st_mtime_ns:
        return stl_path
    import trimesh
    scene = trimesh.load(str(glb_path), force='scene', process=False)
    mesh = scene.to_mesh()
    data = mesh.export(file_type='stl')
    tmp_path = stl_path.with_name(f'.{stl_path.stem}.{uuid.uuid4().hex}.stl.tmp')
    try:
        tmp_path.write_bytes(data)
        tmp_path.replace(stl_path)
    finally:
        tmp_path.unlink(missing_ok=True)
    return stl_path


def _output_reports():
    global report_index_started, report_index_by_seed
    now = time.monotonic()
    if now - report_index_started < REPORT_INDEX_TTL:
        return report_index_by_seed
    index = {}
    for path in OUTPUT_ROOT.glob('worker-*/*.json'):
        try:
            report = json.loads(path.read_text(encoding='utf-8'))
            seed = report.get('seed')
            if seed is not None:
                index.setdefault(seed, []).append((path.stat().st_mtime, path, report))
        except (OSError, ValueError, TypeError):
            continue
    report_index_by_seed = index
    report_index_started = now
    return report_index_by_seed


async def reconcile_job_from_outputs(job):
    """Heal jobs whose original WebUI task disappeared before the worker finished."""
    if job.get('status') not in ('queued', 'running'):
        return False
    created = float(job.get('created_at') or 0)
    matches = [item for item in _output_reports().get(job.get('seed'), [])
               if item[0] + 1 >= created]
    if len(matches) != 1:
        return False
    finished, report_path, report = matches[0]
    glb_path = Path(report.get('output_path') or '')
    if not glb_path.is_file():
        return False
    import hashlib
    digest = hashlib.sha256(glb_path.read_bytes()).hexdigest()
    if digest != report.get('sha256'):
        return False
    job.update({
        'status': 'done',
        'finished_at': finished,
        'updated_at': time.time(),
        'glb_path': str(glb_path),
        'triangles': report.get('triangles'),
        'elapsed_seconds': report.get('elapsed_seconds'),
        'worker_id': report.get('worker_id'),
        'sha256': digest,
    })
    job.pop('retrying', None)
    await save_jobs()
    return True


def upload_path_for(job, view='front'):
    if job.get('mode') != 'multiview':
        return UPLOADS / f"{job['id']}{job.get('ext', '.png')}"
    ext = (job.get('view_exts') or {}).get(view, '.png')
    return UPLOADS / f"{job['id']}-{view}{ext}"


async def run_job(job_id, steps, seed, face_count):
    job = jobs[job_id]
    job['status'] = 'running'
    job['started_at'] = time.time()
    job['updated_at'] = job['started_at']
    await save_jobs()
    if job.get('mode') == 'multiview':
        files = {}
        for view in job.get('views', []):
            data = upload_path_for(job, view).read_bytes()
            name = (job.get('view_names') or {}).get(view, f'{view}.png')
            files[view] = (name, data, 'application/octet-stream')
        endpoint = f'{ROUTER}/generate_mv'
    else:
        data = upload_path_for(job).read_bytes()
        files = {'file': (job['image_name'], data, 'application/octet-stream')}
        endpoint = f'{ROUTER}/generate'
    last_error = None
    # The backend can still be warming or restarting; retry transient failures.
    for attempt in range(24):
        try:
            response = await client.post(
                endpoint,
                files=files,
                data={'steps': str(steps), 'seed': str(seed), 'face_count': str(face_count)},
            )
            if response.status_code == 200:
                result = response.json()
                job['status'] = 'done'
                job['finished_at'] = time.time()
                job['updated_at'] = job['finished_at']
                job['glb_path'] = result.get('output_path')
                job['triangles'] = result.get('triangles')
                job['elapsed_seconds'] = result.get('elapsed_seconds')
                job['worker_id'] = result.get('worker_id')
                job['seed'] = result.get('seed')
                job['sha256'] = result.get('sha256')
                job.pop('retrying', None)
                await save_jobs()
                return
            last_error = f'HTTP {response.status_code}: {response.text[:200]}'
            if response.status_code not in (429, 503):
                break
        except (httpx.ConnectError, httpx.ConnectTimeout, httpx.RemoteProtocolError,
                httpx.ReadTimeout, httpx.WriteError) as exc:
            last_error = f'{type(exc).__name__}: {exc}'
        except Exception as exc:
            last_error = f'{type(exc).__name__}: {exc}'
            break
        job['retrying'] = attempt + 1
        _touch(job)
        await save_jobs()
        await asyncio.sleep(10)
    job['status'] = 'failed'
    job['finished_at'] = time.time()
    job['updated_at'] = job['finished_at']
    job['error'] = (last_error or '未知错误')[:500]
    await save_jobs()


@app.post('/api/generate')
async def generate(file: UploadFile = File(...),
                   steps: int = Form(100),
                   seed: int = Form(-1),
                   face_count: int = Form(20000)):
    data = await file.read()
    if not data:
        raise HTTPException(status_code=400, detail='空图片')
    if len(data) > MAX_UPLOAD:
        raise HTTPException(status_code=413, detail='图片太大啦，请上传 15MB 以内的图片')
    ext = Path(file.filename or 'input.png').suffix.lower()
    if ext not in ALLOWED_EXT:
        ext = '.png'
    if seed is None or seed < 0:
        seed = int.from_bytes(uuid.uuid4().bytes[:4], 'big') % 2147483647
    steps = max(20, min(200, steps))
    face_count = max(5000, min(50000, face_count))

    job_id = uuid.uuid4().hex[:12]
    upload_path = UPLOADS / f'{job_id}{ext}'
    upload_path.write_bytes(data)
    jobs[job_id] = {
        'id': job_id,
        'status': 'queued',
        'created_at': time.time(),
        'updated_at': time.time(),
        'owner_pid': os.getpid(),
        'image_name': file.filename or 'input.png',
        'ext': ext,
        'mode': 'single',
        'views': ['front'],
        'seed': seed,
        'steps': steps,
    }
    await save_jobs()
    asyncio.create_task(run_job(job_id, steps, seed, face_count))
    return {'job_id': job_id, 'seed': seed}


@app.post('/api/generate_mv')
async def generate_mv(front: UploadFile = File(...),
                      left: UploadFile | None = File(None),
                      back: UploadFile | None = File(None),
                      right: UploadFile | None = File(None),
                      steps: int = Form(100),
                      seed: int = Form(-1),
                      face_count: int = Form(20000)):
    supplied = {'front': front, 'left': left, 'back': back, 'right': right}
    job_id = uuid.uuid4().hex[:12]
    view_exts = {}
    view_names = {}
    views = []
    for view in VIEW_KEYS:
        upload = supplied[view]
        if upload is None:
            continue
        data = await upload.read()
        if not data:
            raise HTTPException(status_code=400, detail=f'{view} 视图为空')
        if len(data) > MAX_UPLOAD:
            raise HTTPException(status_code=413, detail=f'{view} 视图超过 15MB 限制')
        ext = Path(upload.filename or f'{view}.png').suffix.lower()
        if ext not in ALLOWED_EXT:
            ext = '.png'
        (UPLOADS / f'{job_id}-{view}{ext}').write_bytes(data)
        views.append(view)
        view_exts[view] = ext
        view_names[view] = upload.filename or f'{view}.png'
    if seed is None or seed < 0:
        seed = int.from_bytes(uuid.uuid4().bytes[:4], 'big') % 2147483647
    steps = max(20, min(200, steps))
    face_count = max(5000, min(50000, face_count))
    jobs[job_id] = {
        'id': job_id,
        'status': 'queued',
        'created_at': time.time(),
        'updated_at': time.time(),
        'owner_pid': os.getpid(),
        'image_name': view_names['front'],
        'mode': 'multiview',
        'views': views,
        'view_exts': view_exts,
        'view_names': view_names,
        'seed': seed,
        'steps': steps,
    }
    await save_jobs()
    asyncio.create_task(run_job(job_id, steps, seed, face_count))
    return {'job_id': job_id, 'seed': seed}


@app.get('/api/jobs/{job_id}')
async def get_job(job_id: str):
    sync_jobs_from_disk()
    job = jobs.get(job_id)
    if not job:
        raise HTTPException(status_code=404, detail='任务不存在')
    await reconcile_job_from_outputs(job)
    return public_job(job)


@app.post('/api/jobs/{job_id}/thumbnail')
async def save_thumbnail(job_id: str, file: UploadFile = File(...)):
    sync_jobs_from_disk()
    job = jobs.get(job_id)
    if not job:
        raise HTTPException(status_code=404, detail='任务不存在')
    data = await file.read()
    if len(data) > 4 * 1024 * 1024:
        raise HTTPException(status_code=413, detail='thumbnail too large')
    (THUMBS / f'{job_id}.png').write_bytes(data)
    job['has_thumb'] = True
    _touch(job)
    await save_jobs()
    return {'ok': True}


@app.get('/api/models/{job_id}.glb')
async def get_model(job_id: str):
    sync_jobs_from_disk()
    job = jobs.get(job_id)
    if job:
        await reconcile_job_from_outputs(job)
    if not job or job.get('status') != 'done':
        raise HTTPException(status_code=404, detail='模型不存在')
    path = Path(job.get('glb_path') or '')
    if not path.is_file():
        raise HTTPException(status_code=404, detail='模型文件已被清理')
    return FileResponse(path, media_type='model/gltf-binary',
                        filename=f'hunyuan3d-{job_id}.glb')


@app.get('/api/models/{job_id}.stl')
async def get_model_stl(job_id: str):
    sync_jobs_from_disk()
    job = jobs.get(job_id)
    if job:
        await reconcile_job_from_outputs(job)
    if not job or job.get('status') != 'done':
        raise HTTPException(status_code=404, detail='模型不存在')
    glb_path = Path(job.get('glb_path') or '')
    if not glb_path.is_file():
        raise HTTPException(status_code=404, detail='模型文件已被清理')
    try:
        stl_path = await run_in_threadpool(ensure_stl, glb_path)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f'STL 转换失败: {type(exc).__name__}: {exc}') from exc
    return FileResponse(stl_path, media_type='model/stl',
                        filename=f'hunyuan3d-{job_id}.stl')


@app.get('/api/uploads/{job_id}')
async def get_upload(job_id: str, view: str = 'front'):
    sync_jobs_from_disk()
    job = jobs.get(job_id)
    if not job:
        raise HTTPException(status_code=404, detail='图片不存在')
    if view not in VIEW_KEYS or view not in job.get('views', ['front']):
        raise HTTPException(status_code=404, detail='视图不存在')
    path = upload_path_for(job, view)
    if not path.is_file():
        raise HTTPException(status_code=404, detail='图片已被清理')
    return FileResponse(path)


@app.get('/api/thumbs/{job_id}.png')
async def get_thumb(job_id: str):
    path = THUMBS / f'{job_id}.png'
    if not path.is_file():
        raise HTTPException(status_code=404, detail='缩略图不存在')
    return FileResponse(path)


@app.get('/api/gallery')
async def gallery():
    sync_jobs_from_disk()
    done = [j for j in jobs.values() if j.get('status') == 'done']
    done.sort(key=lambda j: j.get('created_at', 0), reverse=True)
    return {'items': [
        {
            'id': j['id'],
            'created_at': j['created_at'],
            'elapsed_seconds': j.get('elapsed_seconds'),
            'triangles': j.get('triangles'),
            'mode': j.get('mode', 'single'),
            'views': j.get('views', ['front']),
            'has_thumb': bool(j.get('has_thumb')) and (THUMBS / f"{j['id']}.png").is_file(),
        } for j in done[:60]
    ]}


app.mount('/', StaticFiles(directory=str(STATIC), html=True), name='static')

if __name__ == '__main__':
    import os
    import uvicorn
    port = int(os.environ.get('WEBUI_PORT', '3094'))
    uvicorn.run(app, host='0.0.0.0', port=port, workers=1, log_level='info')
