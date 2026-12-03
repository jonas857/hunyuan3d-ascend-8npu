#!/usr/bin/env python3
import argparse
import asyncio
import hashlib
import json
import os
import struct
import subprocess
import time
from datetime import datetime, timezone
from pathlib import Path

import httpx

BASE = Path(os.environ.get('HUNYUAN3D_HOME', '/opt/hunyuan3d-ascend-8npu'))
OUT = BASE / 'outputs' / 'dual8-validation'
ROUTER = os.environ.get('HUNYUAN3D_ROUTER_URL', 'http://127.0.0.1:18080')
WEBUI = os.environ.get('HUNYUAN3D_WEBUI_URL', 'http://127.0.0.1:9011')
FRONT = None
LEFT = None
BACK = None
SAMPLE = None
OUT.mkdir(parents=True, exist_ok=True)


def now():
    return datetime.now(timezone.utc).isoformat()


def write_json(name, payload):
    path = OUT / name
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding='utf-8')
    return str(path)


def view_file(key):
    return {'front': FRONT, 'left': LEFT, 'back': BACK}[key]


def validate_glb(data):
    if len(data) < 20:
        raise ValueError('GLB too short')
    magic, version, declared = struct.unpack_from('<4sII', data, 0)
    if magic != b'glTF' or version != 2 or declared != len(data):
        raise ValueError(f'Invalid GLB header: magic={magic!r}, version={version}, declared={declared}, actual={len(data)}')
    json_len, json_type = struct.unpack_from('<II', data, 12)
    if json_type != 0x4E4F534A:
        raise ValueError('First GLB chunk is not JSON')
    document = json.loads(data[20:20 + json_len].decode('utf-8'))
    primitives = [p for mesh in document.get('meshes', []) for p in mesh.get('primitives', [])]
    has_position = any('POSITION' in p.get('attributes', {}) for p in primitives)
    has_uv = any('TEXCOORD_0' in p.get('attributes', {}) for p in primitives)
    materials = document.get('materials', [])
    images = document.get('images', [])
    embedded = [image for image in images if 'bufferView' in image]
    triangles = 0
    for primitive in primitives:
        if primitive.get('mode', 4) != 4:
            continue
        if 'indices' in primitive:
            triangles += document['accessors'][primitive['indices']]['count'] // 3
        elif 'POSITION' in primitive.get('attributes', {}):
            triangles += document['accessors'][primitive['attributes']['POSITION']]['count'] // 3
    valid = bool(primitives and has_position and has_uv and materials and embedded and triangles > 0)
    return {
        'valid': valid,
        'bytes': len(data),
        'sha256': hashlib.sha256(data).hexdigest(),
        'triangles': triangles,
        'has_position': has_position,
        'has_uv': has_uv,
        'materials': len(materials),
        'images': len(images),
        'embedded_images': len(embedded),
    }


async def wait_idle(client, label):
    started = time.monotonic()
    last = None
    while time.monotonic() - started < 1800:
        try:
            response = await client.get(f'{ROUTER}/health', timeout=10)
            response.raise_for_status()
            health = response.json()
            state = (health.get('ready_workers'), health.get('busy_workers'), health.get('pending_requests'))
            if state != last:
                print(f'{now()} {label} health ready={state[0]} busy={state[1]} pending={state[2]}', flush=True)
                last = state
            if health.get('status') == 'ok' and state[0] == 8 and state[1] == 0 and state[2] == 0:
                return health
        except Exception as exc:
            print(f'{now()} {label} waiting: {type(exc).__name__}: {exc}', flush=True)
        await asyncio.sleep(5)
    raise TimeoutError(f'{label}: backend did not become idle with 8/8 ready within 1800s')


async def webui_smoke(client, mode, steps):
    if mode == 'single':
        files = {'file': (SAMPLE.name, SAMPLE.read_bytes(), 'image/png')}
        endpoint = '/api/generate'
        seed = 82001
    else:
        files = {
            key: (view_file(key).name, view_file(key).read_bytes(), 'image/png')
            for key in ('front', 'left', 'back')
        }
        endpoint = '/api/generate_mv'
        seed = 82002
    response = await client.post(
        f'{WEBUI}{endpoint}', files=files,
        data={'steps': str(steps), 'seed': str(seed), 'face_count': '20000'}, timeout=30,
    )
    response.raise_for_status()
    job = response.json()
    job_id = job['job_id']
    print(f'{now()} WebUI {mode} job={job_id} steps={steps}', flush=True)
    started = time.monotonic()
    while time.monotonic() - started < 1800:
        await asyncio.sleep(3)
        response = await client.get(f'{WEBUI}/api/jobs/{job_id}', timeout=15)
        response.raise_for_status()
        state = response.json()
        if state.get('status') == 'done':
            download = await client.get(f'{WEBUI}/api/models/{job_id}.glb', timeout=60)
            download.raise_for_status()
            validation = validate_glb(download.content)
            if state.get('sha256') and state['sha256'] != validation['sha256']:
                raise ValueError(f'{mode} WebUI download SHA256 mismatch')
            if not validation['valid']:
                raise ValueError(f'{mode} GLB structural validation failed: {validation}')
            result = {'mode': mode, 'job': state, 'download': validation}
            write_json(f'smoke-{mode}.json', result)
            print(f'{now()} WebUI {mode} SUCCESS {json.dumps(validation)}', flush=True)
            return result
        if state.get('status') == 'failed':
            raise RuntimeError(f'WebUI {mode} failed: {state.get("error")}')
    raise TimeoutError(f'WebUI {mode} job {job_id} timed out')


async def stress_request(client, index, steps):
    started = time.monotonic()
    files = {
        key: (view_file(key).name, view_file(key).read_bytes(), 'image/png')
        for key in ('front', 'left', 'back')
    }
    response = await client.post(
        f'{ROUTER}/generate_mv', files=files,
        data={'steps': str(steps), 'seed': str(83000 + index), 'face_count': '20000'},
    )
    if response.status_code != 200:
        raise RuntimeError(f'HTTP {response.status_code}: {response.text[:1000]}')
    report = response.json()
    download = await client.get(f'{ROUTER}{report["glb_url"]}', timeout=60)
    download.raise_for_status()
    validation = validate_glb(download.content)
    if validation['sha256'] != report.get('sha256'):
        raise ValueError(f'Request {index} download SHA256 mismatch')
    if not validation['valid']:
        raise ValueError(f'Request {index} invalid GLB: {validation}')
    return {
        'request': index,
        'wall_seconds': round(time.monotonic() - started, 3),
        'report': report,
        'download': validation,
    }


async def run(steps):
    limits = httpx.Limits(max_connections=32, max_keepalive_connections=32)
    timeout = httpx.Timeout(1800.0, connect=10.0)
    async with httpx.AsyncClient(limits=limits, timeout=timeout) as client:
        await wait_idle(client, 'startup')
        single = await webui_smoke(client, 'single', 20)
        multiview = await webui_smoke(client, 'multiview', 20)
        write_json('smoke-summary.json', {'single': single, 'multiview': multiview})

        await wait_idle(client, 'before-stress')
        max_busy = 0
        timeline = []
        stop_monitor = asyncio.Event()

        async def monitor():
            nonlocal max_busy
            while not stop_monitor.is_set():
                try:
                    response = await client.get(f'{ROUTER}/health', timeout=10)
                    health = response.json()
                    busy = int(health.get('busy_workers', 0))
                    max_busy = max(max_busy, busy)
                    timeline.append({
                        't': round(time.monotonic() - stress_started, 3),
                        'busy': busy,
                        'pending': health.get('pending_requests'),
                        'ready': health.get('ready_workers'),
                    })
                except Exception as exc:
                    timeline.append({'error': f'{type(exc).__name__}: {exc}'})
                await asyncio.sleep(3)

        stress_started = time.monotonic()
        monitor_task = asyncio.create_task(monitor())
        tasks = [stress_request(client, index, steps) for index in range(1, 9)]
        results = await asyncio.gather(*tasks, return_exceptions=True)
        wall = time.monotonic() - stress_started
        stop_monitor.set()
        await monitor_task

        successes = [result for result in results if not isinstance(result, Exception)]
        failures = [f'{type(result).__name__}: {result}' for result in results if isinstance(result, Exception)]
        workers = sorted({result['report'].get('worker_id') for result in successes})
        npus = sorted({result['report'].get('npu_id') for result in successes})
        summary = {
            'timestamp': now(),
            'steps': steps,
            'requests': 8,
            'successes': len(successes),
            'failures': failures,
            'wall_seconds': round(wall, 3),
            'throughput_models_per_hour': round(len(successes) * 3600 / wall, 2),
            'max_observed_busy_workers': max_busy,
            'unique_workers': workers,
            'unique_npus': npus,
            'all_eight_cards_used': workers == list(range(1, 9)) and npus == list(range(8)),
            'results': successes,
            'timeline': timeline,
        }
        summary_path = write_json('stress-8mv-summary.json', summary)
        npu = subprocess.run(['npu-smi', 'info'], capture_output=True, text=True, check=False)
        (OUT / 'stress-npu-end.txt').write_text(npu.stdout + npu.stderr, encoding='utf-8')
        compact = {key: value for key, value in summary.items() if key not in ('results', 'timeline')}
        compact['summary_path'] = summary_path
        print('DUAL8_RESULT=' + json.dumps(compact, ensure_ascii=False), flush=True)
        if len(successes) != 8 or failures or max_busy != 8 or not summary['all_eight_cards_used']:
            raise SystemExit(2)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description='Run WebUI smoke tests and an eight-NPU multiview concurrency test.')
    parser.add_argument('--front', type=Path, required=True, help='Front-view image')
    parser.add_argument('--left', type=Path, required=True, help='Left-view image')
    parser.add_argument('--back', type=Path, required=True, help='Back-view image')
    parser.add_argument('--single', type=Path, help='Optional separate single-view smoke image; defaults to --front')
    parser.add_argument('--steps', type=int, default=100)
    args = parser.parse_args()
    FRONT, LEFT, BACK = args.front, args.left, args.back
    SAMPLE = args.single or args.front
    for image in (FRONT, LEFT, BACK, SAMPLE):
        if not image.is_file():
            parser.error(f'image not found: {image}')
    asyncio.run(run(args.steps))
