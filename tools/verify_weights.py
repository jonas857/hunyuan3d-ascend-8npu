#!/usr/bin/env python3
import hashlib
import json
import os

BASE = os.path.join(os.environ.get('HUNYUAN3D_HOME', '/opt/hunyuan3d-ascend-8npu'), 'models')
EXPECTED = {
    'Hunyuan3D-2/hunyuan3d-dit-v2-0/model.fp16.safetensors': (4928151562, '360bc281fc956d4acac0c3d36d5ec0ebf8cdddbf4b8892e894d12419388d479b'),
    'Hunyuan3D-2mv/hunyuan3d-dit-v2-mv/model.fp16.safetensors': (4928151562, 'd36f5881bcdc56726b73e517cd444c13c60732431622da7268145355c8d38e9c'),
    'Hunyuan3D-2/hunyuan3d-paint-v2-0/unet/diffusion_pytorch_model.safetensors': (3662636472, '1c5ce434ba976b30bbb51a080917ecd39f8d8761691887b5df3be765ef4bd9e9'),
    'Hunyuan3D-2/hunyuan3d-paint-v2-0/text_encoder/pytorch_model.bin': (1361671895, 'c3e254d7b61353497ea0be2c4013df4ea8f739ee88cffa0ba58cd085459ed565'),
    'Hunyuan3D-2/hunyuan3d-paint-v2-0/vae/diffusion_pytorch_model.safetensors': (167335310, 'abcec86e499e1ce9f05d1630725d386dc533b61fe0947ab034f07f89042e7a61'),
    'Hunyuan3D-2/hunyuan3d-delight-v2-0/text_encoder/model.safetensors': (680820392, 'bc1827c465450322616f06dea41596eac7d493f4e95904dcb51f0fc745c4e13f'),
    'Hunyuan3D-2/hunyuan3d-delight-v2-0/unet/diffusion_pytorch_model.safetensors': (3463772592, '0ce61d15a43d11ba19079ab8f24dfce78b876d3f5291470079ef64b17e08ca58'),
    'Hunyuan3D-2/hunyuan3d-delight-v2-0/vae/diffusion_pytorch_model.safetensors': (167335342, '3e4c08995484ee61270175e9e7a072b66a6e4eeb5f0c266667fe1f45b90daf9a'),
}
results = []
for rel, (size, expected_sha) in EXPECTED.items():
    path = os.path.join(BASE, rel)
    item = {'path': rel, 'expected_bytes': size, 'expected_sha256': expected_sha}
    if not os.path.isfile(path):
        item['status'] = 'missing'
    else:
        actual_size = os.path.getsize(path)
        item['actual_bytes'] = actual_size
        if actual_size != size:
            item['status'] = 'size_mismatch'
        else:
            h = hashlib.sha256()
            with open(path, 'rb') as f:
                for chunk in iter(lambda: f.read(16 * 1024 * 1024), b''):
                    h.update(chunk)
            item['actual_sha256'] = h.hexdigest()
            item['status'] = 'ok' if item['actual_sha256'] == expected_sha else 'sha_mismatch'
    results.append(item)
print('WEIGHT_VERIFICATION=' + json.dumps(results, ensure_ascii=False))
failed = [r for r in results if r['status'] != 'ok']
if failed:
    raise SystemExit(2)
