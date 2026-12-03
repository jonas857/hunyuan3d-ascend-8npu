#!/usr/bin/env bash
set -Eeuo pipefail
BASE=${HUNYUAN3D_HOME:-/opt/hunyuan3d-ascend-8npu}
export PIP_INDEX_URL=${PIP_INDEX_URL:-https://mirrors.cloud.tencent.com/pypi/simple/}
export PIP_CACHE_DIR="$BASE/packages/pip-cache"
export TMPDIR="$BASE/tmp"
mkdir -p "$PIP_CACHE_DIR" "$TMPDIR"
cd "$BASE"
if [[ ! -x "$BASE/venv/bin/python" ]]; then
  python3 -m venv "$BASE/venv"
fi
venv/bin/pip install --upgrade pip
venv/bin/pip install modelscope
venv/bin/pip install torch==2.6.0 torchvision==0.21.0 torch-npu==2.6.0.post3 decorator==5.2.1 ninja
RECIPE="$BASE/src/cann-recipes-embodied-ai"
WORK="$RECIPE/3d_vision/Hunyuan3D"
test -f "$WORK/requirements.txt" || { echo 'Run scripts/prepare_upstream.sh first.' >&2; exit 1; }
venv/bin/pip install -r "$WORK/requirements.txt"
venv/bin/pip install pymeshlab==2025.7.post1 pygltflib==1.16.5
bash "$BASE/scripts/pin_compatible_deps.sh"
echo '=== Python dependency installation complete ==='
