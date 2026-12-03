#!/usr/bin/env bash
set -Eeuo pipefail
BASE=${HUNYUAN3D_HOME:-/opt/hunyuan3d-ascend-8npu}
WORK="$BASE/src/cann-recipes-embodied-ai/3d_vision/Hunyuan3D"
export TMPDIR="$BASE/tmp"
export TORCH_EXTENSIONS_DIR="$BASE/packages/torch-extensions"
export HF_HOME="$BASE/packages/huggingface"
export ASCEND_RT_VISIBLE_DEVICES=0
export PATH="$BASE/venv/bin:$PATH"
export LD_LIBRARY_PATH="${LD_LIBRARY_PATH:-}"
export PYTHONPATH="${PYTHONPATH:-}"
source "$BASE/cann/ascend-toolkit/set_env.sh"
cd "$WORK"
source set_env.sh
cd hy3dgen/texgen/differentiable_renderer
"$BASE/venv/bin/python" setup.py install
cd "$WORK"
"$BASE/venv/bin/python" "$BASE/tools/precompile_rasterizer.py"
"$BASE/venv/bin/python" - <<'PY'
import json
import torch
import torch_npu
import torchair
import hy3dgen
info = {
    'torch': torch.__version__,
    'torch_npu': torch_npu.__version__,
    'npu_available': torch.npu.is_available(),
    'npu_count_visible': torch.npu.device_count(),
    'torchair': getattr(torchair, '__version__', 'unknown'),
}
print('VERIFY=' + json.dumps(info))
assert info['npu_available'], 'NPU is not available'
assert info['npu_count_visible'] >= 1, 'No visible NPU'
PY
