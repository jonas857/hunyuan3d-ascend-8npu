#!/usr/bin/env python3
"""Hunyuan3D worker process: one role, one NPU, one resident generation pipeline.

Roles
-----
single    : Hunyuan3D-2    (dit-v2-0)              -> POST /generate
multiview : Hunyuan3D-2mv  (dit-v2-mv)             -> POST /generate_mv
any       : both DiTs resident                     -> both endpoints

Measured resident HBM on a 910B4 32GB card:
    single only      5.16 GB  (shape) + 7.18 GB (paint) = 12.3 GB
    multiview only   5.16 GB  (mv)    + 7.18 GB (paint) = 12.3 GB
    both (any)                                         = 17.5 GB
`any` buys a uniform pool (any card takes any job) at the cost of ~5.2 GB of
headroom, because an mv request then runs with the single-view DiT still
resident. Use MV_WORKERS to split cards, or DUAL_ROLE=1 to load both everywhere.

Both roles share the same texture stage (hunyuan3d-paint-v2-0 + delight).

View convention for the multiview role (fixed by MVImageProcessorV2):
    front = 0 deg, left = front rotated 90 deg clockwise, back = 180, right = 270.
The angle is taken from the *slot*, never from the file, so images must be
supplied at those nominal angles. Any subset of the four slots is accepted.
"""
import asyncio
import gc
import hashlib
import json
import logging
import os
import time
import uuid
from datetime import datetime, timezone
from io import BytesIO
from pathlib import Path

BASE = Path(os.environ.get('HUNYUAN3D_HOME', '/opt/hunyuan3d-ascend-8npu'))
RECIPE = BASE / 'src/cann-recipes-embodied-ai/3d_vision/Hunyuan3D'
WORKER_ID = int(os.environ.get('WORKER_ID', '1'))
ROLE = os.environ.get('WORKER_ROLE', 'any').strip().lower()
NPU_ID = int(os.environ.get('NPU_ID', str(WORKER_ID - 1)))
PORT = int(os.environ.get('WORKER_PORT', str(18200 + WORKER_ID)))
OUTPUT_DIR = BASE / 'outputs' / 'service' / f'worker-{WORKER_ID}'
OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

VIEW_KEYS = ('front', 'left', 'back', 'right')

import torch
import torch_npu  # noqa: F401
import torchair  # noqa: F401
import uvicorn
from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from PIL import Image
from starlette.concurrency import run_in_threadpool
from torch_npu.contrib import transfer_to_npu  # noqa: F401

from hy3dgen.rembg import BackgroundRemover
from hy3dgen.shapegen import Hunyuan3DDiTFlowMatchingPipeline
from hy3dgen.texgen import Hunyuan3DPaintPipeline
from hy3dgen.cache import first_block_forward
import hy3dgen.cache.cache_block  # noqa: F401
from module.dit_cache.cache_method import cache_manager

logging.basicConfig(level=logging.INFO, format='%(asctime)s %(levelname)s %(message)s')
logger = logging.getLogger(f'worker-{WORKER_ID}-{ROLE}')
torch.npu.set_compile_mode(jit_compile=False)
torch.npu.config.allow_internal_format = False
os.environ['MULTI_THREAD'] = 'true'
os.environ['USE_RENDER_NPU'] = 'false'
os.environ['SAVE_RENDER'] = 'false'

app = FastAPI(title=f'Hunyuan3D Worker {WORKER_ID} ({ROLE})', version='1.1')
generation_lock = asyncio.Lock()
shape_single = None   # dit-v2-0, present for role single|any
shape_mv = None       # dit-v2-mv, present for role multiview|any
paint = None
remover = None
model_ready = False
loaded_at = None
total_generated = 0
total_failed = 0


def supports(kind):
    return kind == 'single' and shape_single is not None or kind == 'multiview' and shape_mv is not None


def apply_dit_cache(pipeline, num_steps=100):
    """Wire the compiled DiT cache into the first double block (upstream recipe behaviour)."""
    cache_params = {
        'num_steps': num_steps,
        'double_stream_layers': len(pipeline.model.double_blocks),
        'single_stream_layers': len(pipeline.model.single_blocks),
    }
    cache_manager.from_config(str(RECIPE / 'hy3dgen/cache/cache_config.json'), cache_params=cache_params)
    cache_block = pipeline.model.double_blocks[0]
    cache_block.forward = first_block_forward.__get__(cache_block, type(cache_block))
    return pipeline


def initialize_models():
    global shape_single, shape_mv, paint, model_ready, loaded_at
    started = time.time()

    if ROLE in ('single', 'any'):
        logger.info('Loading SINGLE-VIEW shape pipeline (dit-v2-0) on NPU %s', NPU_ID)
        shape_single = apply_dit_cache(Hunyuan3DDiTFlowMatchingPipeline.from_pretrained(
            str(BASE / 'models/Hunyuan3D-2')))
        logger.info('single-view DiT resident: %.1f MB', torch.npu.memory_allocated() / 1e6)

    if ROLE in ('multiview', 'any'):
        logger.info('Loading MULTIVIEW shape pipeline (dit-v2-mv) on NPU %s', NPU_ID)
        shape_mv = apply_dit_cache(Hunyuan3DDiTFlowMatchingPipeline.from_pretrained(
            str(BASE / 'models/Hunyuan3D-2mv'),
            subfolder='hunyuan3d-dit-v2-mv',
            variant='fp16',
        ))
        logger.info('multiview DiT resident: %.1f MB', torch.npu.memory_allocated() / 1e6)

    logger.info('Loading paint pipeline on NPU %s', NPU_ID)
    paint = Hunyuan3DPaintPipeline.from_pretrained(
        str(BASE / 'models/Hunyuan3D-2'), subfolder='hunyuan3d-paint-v2-0'
    )
    model_ready = True
    loaded_at = datetime.now(timezone.utc).isoformat()
    logger.info('Worker %s is ready on NPU %s (role=%s, load %.0fs, resident %.1f MB)',
                WORKER_ID, NPU_ID, ROLE, time.time() - started,
                torch.npu.memory_allocated() / 1e6)


@app.on_event('startup')
async def startup():
    await run_in_threadpool(initialize_models)


@app.on_event('shutdown')
async def shutdown():
    torch.npu.empty_cache()


@app.get('/health')
async def health():
    return {
        'worker_id': WORKER_ID,
        'npu_id': NPU_ID,
        'role': ROLE,
        'capabilities': [k for k in ('single', 'multiview') if supports(k)],
        'model_ready': model_ready,
        'loaded_at': loaded_at,
        'busy': generation_lock.locked(),
        'resident_mb': round(torch.npu.memory_allocated() / 1e6, 1),
        'total_generated': total_generated,
        'total_failed': total_failed,
        'max_concurrency': 1,
    }


def load_image(data):
    global remover
    source = Image.open(BytesIO(data))
    if source.mode == 'RGBA':
        return source
    if remover is None:
        remover = BackgroundRemover()
    return remover(source.convert('RGB'))


def _finish(mesh, meta):
    """Export GLB, compute sha256, write sidecar json."""
    global total_generated
    asset_id = uuid.uuid4().hex
    output_path = OUTPUT_DIR / f'{asset_id}.glb'
    mesh.export(str(output_path))
    sha256 = hashlib.sha256(output_path.read_bytes()).hexdigest()
    report = {
        'asset_id': asset_id,
        'worker_id': WORKER_ID,
        'npu_id': NPU_ID,
        'role': ROLE,
        'triangles': len(mesh.faces),
        'npu_max_memory_allocated_mb': round(torch.npu.max_memory_allocated() / 1e6, 1),
        'sha256': sha256,
        'glb_url': f'/assets/worker-{WORKER_ID}/{asset_id}.glb',
        'output_path': str(output_path),
    }
    report.update(meta)
    (OUTPUT_DIR / f'{asset_id}.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    total_generated += 1
    logger.info('Generated %s (%s) in %.3fs', asset_id, meta.get('mode'), report['elapsed_seconds'])
    gc.collect()
    torch.npu.empty_cache()
    return report


def generate_single_sync(data, steps, seed, face_count):
    started = time.time()
    image = load_image(data)
    shape_start = time.time()
    mesh = shape_single(
        image=image,
        num_inference_steps=steps,
        octree_resolution=380,
        num_chunks=20000,
        generator=torch.manual_seed(seed),
        output_type='trimesh',
    )[0]
    torch.npu.synchronize()
    shape_end = time.time()
    if face_count > 0:
        mesh = mesh.simplify_quadric_decimation(face_count=face_count)
    tex_start = time.time()
    mesh = paint(mesh, image=image)
    torch.npu.synchronize()
    tex_end = time.time()
    return _finish(mesh, {
        'mode': 'single',
        'seed': seed,
        'steps': steps,
        'face_count': face_count,
        'dit_seconds': round(shape_single.last_step_time, 3),
        'vae_seconds': round(shape_single.vae.volume_decoder.last_step_time_vae, 3),
        'shape_call_seconds': round(shape_end - shape_start, 3),
        'texgen_seconds': round(tex_end - tex_start, 3),
        'elapsed_seconds': round(time.time() - started, 3),
    })


def generate_mv_sync(views_payload, steps, seed, face_count):
    """views_payload: ordered list of (view_key, bytes), at least one entry."""
    started = time.time()
    images = {}
    for key, data in views_payload:
        images[key] = load_image(data)

    shape_start = time.time()
    mesh = shape_mv(
        image=images,                       # dict -> MVImageProcessorV2 -> view_idxs
        num_inference_steps=steps,
        octree_resolution=380,
        num_chunks=20000,
        generator=torch.manual_seed(seed),
        output_type='trimesh',
    )[0]
    torch.npu.synchronize()
    shape_end = time.time()
    if face_count > 0:
        mesh = mesh.simplify_quadric_decimation(face_count=face_count)
    tex_start = time.time()
    # texture stage takes all supplied views as reference prompts
    mesh = paint(mesh, image=list(images.values()))
    torch.npu.synchronize()
    tex_end = time.time()
    return _finish(mesh, {
        'mode': 'multiview',
        'views': list(images.keys()),
        'seed': seed,
        'steps': steps,
        'face_count': face_count,
        'dit_seconds': round(shape_mv.last_step_time, 3),
        'vae_seconds': round(shape_mv.vae.volume_decoder.last_step_time_vae, 3),
        'shape_call_seconds': round(shape_end - shape_start, 3),
        'texgen_seconds': round(tex_end - tex_start, 3),
        'elapsed_seconds': round(time.time() - started, 3),
    })


def _check_common(steps, face_count):
    if not model_ready:
        raise HTTPException(status_code=503, detail='Model is still loading')
    if not 1 <= steps <= 200:
        raise HTTPException(status_code=400, detail='steps must be between 1 and 200')
    if not 1000 <= face_count <= 100000:
        raise HTTPException(status_code=400, detail='face_count must be between 1000 and 100000')


@app.post('/generate')
async def generate(
    file: UploadFile = File(...),
    steps: int = Form(100),
    seed: int = Form(12345),
    face_count: int = Form(20000),
):
    global total_failed
    _check_common(steps, face_count)
    if not supports('single'):
        raise HTTPException(status_code=409, detail=f'worker role {ROLE} cannot serve single-view jobs')
    data = await file.read()
    async with generation_lock:
        try:
            return await run_in_threadpool(generate_single_sync, data, steps, seed, face_count)
        except HTTPException:
            raise
        except Exception as exc:
            total_failed += 1
            logger.exception('Generation failed')
            raise HTTPException(status_code=500, detail=f'{type(exc).__name__}: {exc}') from exc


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
    global total_failed
    _check_common(steps, face_count)
    if not supports('multiview'):
        raise HTTPException(status_code=409, detail=f'worker role {ROLE} cannot serve multiview jobs')

    supplied = {'front': front, 'left': left, 'back': back, 'right': right}
    payload = []
    for key in VIEW_KEYS:
        upload = supplied[key]
        if upload is None:
            continue
        payload.append((key, await upload.read()))
    if not payload:
        raise HTTPException(status_code=400, detail='At least one view is required')

    async with generation_lock:
        try:
            return await run_in_threadpool(generate_mv_sync, payload, steps, seed, face_count)
        except HTTPException:
            raise
        except Exception as exc:
            total_failed += 1
            logger.exception('Multiview generation failed')
            raise HTTPException(status_code=500, detail=f'{type(exc).__name__}: {exc}') from exc


if __name__ == '__main__':
    uvicorn.run(app, host='127.0.0.1', port=PORT, workers=1, log_level='info')
