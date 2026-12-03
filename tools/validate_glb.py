#!/usr/bin/env python3
import hashlib
import json
import os
import struct
import sys

path = os.path.abspath(sys.argv[1])
with open(path, 'rb') as f:
    data = f.read()
if len(data) < 20:
    raise SystemExit('GLB too small')
magic, version, declared_length = struct.unpack_from('<4sII', data, 0)
assert magic == b'glTF', f'Not GLB: {magic!r}'
assert version == 2, f'Unexpected GLB version: {version}'
assert declared_length == len(data), (declared_length, len(data))
json_len, json_type = struct.unpack_from('<II', data, 12)
assert json_type == 0x4E4F534A, f'First chunk is not JSON: {json_type:#x}'
doc = json.loads(data[20:20 + json_len].decode('utf-8'))
primitives = [p for m in doc.get('meshes', []) for p in m.get('primitives', [])]
accessors = doc.get('accessors', [])
vertices = sum(accessors[p['attributes']['POSITION']]['count'] for p in primitives if 'POSITION' in p.get('attributes', {}))
triangles = sum(accessors[p['indices']]['count'] // 3 for p in primitives if 'indices' in p)
images = doc.get('images', [])
external_images = [i.get('uri') for i in images if 'uri' in i]
missing_external = [uri for uri in external_images if not os.path.exists(os.path.join(os.path.dirname(path), uri))]
report = {
    'path': path,
    'bytes': len(data),
    'sha256': hashlib.sha256(data).hexdigest(),
    'nodes': len(doc.get('nodes', [])),
    'meshes': len(doc.get('meshes', [])),
    'primitives': len(primitives),
    'vertices': vertices,
    'triangles': triangles,
    'primitives_with_position': sum('POSITION' in p.get('attributes', {}) for p in primitives),
    'primitives_with_uv': sum('TEXCOORD_0' in p.get('attributes', {}) for p in primitives),
    'materials': len(doc.get('materials', [])),
    'textures': len(doc.get('textures', [])),
    'images': len(images),
    'embedded_images': sum('bufferView' in i for i in images),
    'external_images': external_images,
    'missing_external_images': missing_external,
}
report['passed'] = bool(
    vertices > 0 and triangles > 0 and
    report['primitives_with_uv'] == len(primitives) and
    report['materials'] > 0 and report['textures'] > 0 and
    report['embedded_images'] > 0 and not missing_external
)
print('GLB_VALIDATION=' + json.dumps(report, ensure_ascii=False))
if not report['passed']:
    raise SystemExit(2)
