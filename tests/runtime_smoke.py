#!/usr/bin/env python3
"""Optional dependency-based smoke test; no NPU or model weights required."""
import importlib.util
import os
import struct
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RUNTIME = Path(tempfile.mkdtemp(prefix='hunyuan3d-runtime-smoke-'))
os.environ['HUNYUAN3D_HOME'] = str(RUNTIME)


def load(name, relative):
    spec = importlib.util.spec_from_file_location(name, ROOT / relative)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


webui = load('webui_server_smoke', 'webui/server.py')
assert webui.BASE == RUNTIME
assert webui.STATIC == RUNTIME / 'webui' / 'static'

import trimesh
mesh = trimesh.creation.box()
glb_path = RUNTIME / 'box.glb'
mesh.export(str(glb_path))
stl_path = webui.ensure_stl(glb_path)
data = stl_path.read_bytes()
triangles = struct.unpack_from('<I', data, 80)[0]
assert triangles == 12
assert len(data) == 84 + 50 * triangles
assert webui.ensure_stl(glb_path) == stl_path

supervisor = load('supervisor_smoke', 'service/supervisor.py')
assert supervisor.BASE == RUNTIME
router = load('router_smoke', 'service/router.py')
assert router.BASE == RUNTIME
print(f'RUNTIME_SMOKE_OK base={RUNTIME} stl_triangles={triangles}')
