#!/usr/bin/env python3
import asyncio
import importlib.util
import json
import os
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MODULE_PATH = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / 'webui' / 'server.py'
BASE = Path(tempfile.mkdtemp(prefix='webui-state-fix-'))
os.environ['HUNYUAN3D_HOME'] = str(BASE)


def load(name):
    spec = importlib.util.spec_from_file_location(name, MODULE_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


async def main():
    module = load('webui_state_under_test')
    job_id = 'state-test'
    now = time.time()
    module.jobs = {job_id: {
        'id': job_id, 'status': 'queued', 'created_at': now,
        'updated_at': now, 'seed': 123,
    }}
    await module.save_jobs()

    module.jobs[job_id]['status'] = 'running'
    module.jobs[job_id]['started_at'] = time.time()
    module.jobs[job_id]['updated_at'] = module.jobs[job_id]['started_at']
    await module.save_jobs()
    disk = json.loads((BASE / 'webui/jobs.json').read_text(encoding='utf-8'))
    assert disk[0]['status'] == 'running', f"running was overwritten: {disk[0]['status']}"

    module.jobs[job_id]['status'] = 'done'
    module.jobs[job_id]['finished_at'] = time.time()
    module.jobs[job_id]['updated_at'] = module.jobs[job_id]['finished_at']
    module.jobs[job_id]['glb_path'] = '/tmp/example.glb'
    await module.save_jobs()
    disk = json.loads((BASE / 'webui/jobs.json').read_text(encoding='utf-8'))
    assert disk[0]['status'] == 'done', f"done was overwritten: {disk[0]['status']}"

    # An older local record must not replace the newer terminal disk state.
    module.jobs[job_id]['status'] = 'queued'
    module.jobs[job_id]['updated_at'] = now
    module.sync_jobs_from_disk()
    assert module.jobs[job_id]['status'] == 'done'

    # A second process sees the terminal state and can add an independent job.
    other = load('webui_state_second_process')
    other.sync_jobs_from_disk()
    assert other.jobs[job_id]['status'] == 'done'
    other_id = 'other-process-job'
    other.jobs[other_id] = {
        'id': other_id, 'status': 'queued',
        'created_at': time.time(), 'updated_at': time.time(), 'seed': 456,
    }
    await other.save_jobs()
    disk = json.loads((BASE / 'webui/jobs.json').read_text(encoding='utf-8'))
    by_id = {job['id']: job for job in disk}
    assert by_id[job_id]['status'] == 'done'
    assert by_id[other_id]['status'] == 'queued'

    # A completed worker report heals a job left queued by a WebUI restart.
    import hashlib
    import trimesh
    recover_id = 'recover-after-restart'
    report_dir = BASE / 'outputs/service/worker-1'
    report_dir.mkdir(parents=True, exist_ok=True)
    glb_path = report_dir / 'recovered.glb'
    trimesh.creation.box().export(str(glb_path))
    digest = hashlib.sha256(glb_path.read_bytes()).hexdigest()
    report = {
        'seed': 999, 'asset_id': 'recovered', 'output_path': str(glb_path),
        'sha256': digest, 'triangles': 12, 'elapsed_seconds': 1.0,
        'worker_id': 1, 'npu_id': 0,
    }
    (report_dir / 'recovered.json').write_text(json.dumps(report), encoding='utf-8')
    module.jobs[recover_id] = {
        'id': recover_id, 'status': 'queued', 'created_at': time.time() - 1,
        'updated_at': time.time() - 1, 'seed': 999,
    }
    module.report_index_started = 0.0
    assert await module.reconcile_job_from_outputs(module.jobs[recover_id])
    assert module.jobs[recover_id]['status'] == 'done'
    module.jobs['future-job'] = {
        'id': 'future-job', 'status': 'queued', 'created_at': time.time() + 60,
        'updated_at': time.time(), 'seed': 999,
    }
    assert not await module.reconcile_job_from_outputs(module.jobs['future-job'])
    print(f'STATE_FIX_OK {MODULE_PATH} jobs={BASE / "webui/jobs.json"}')


asyncio.run(main())
