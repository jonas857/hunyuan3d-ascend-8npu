#!/usr/bin/env bash
set -Eeuo pipefail
BASE=${HUNYUAN3D_HOME:-/opt/hunyuan3d-ascend-8npu}
export PIP_INDEX_URL=${PIP_INDEX_URL:-https://mirrors.cloud.tencent.com/pypi/simple/}
export PIP_CACHE_DIR="$BASE/packages/pip-cache"
export TMPDIR="$BASE/tmp"
"$BASE/venv/bin/pip" uninstall -y hf-gradio || true
"$BASE/venv/bin/pip" install \
  setuptools==80.9.0 \
  numpy==1.26.4 \
  opencv-python==4.10.0.84 \
  opencv-python-headless==4.10.0.84 \
  diffusers==0.31.0 \
  transformers==4.46.3 \
  accelerate==1.2.1 \
  huggingface-hub==0.27.1 \
  fastapi==0.162.5 \
  starlette==0.52.1 \
  uvicorn==0.54.0 \
  httpx==0.29.0 \
  python-multipart==0.0.32 \
  trimesh==5.2.2 \
  modelscope==1.40.3 \
  gradio==5.12.0
mkdir -p "$BASE/logs"
"$BASE/venv/bin/python" -m pip freeze > "$BASE/logs/python-freeze.txt"
export PATH="$BASE/venv/bin:$PATH"
export LD_LIBRARY_PATH="${LD_LIBRARY_PATH:-}"
export PYTHONPATH="${PYTHONPATH:-}"
source "$BASE/cann/ascend-toolkit/set_env.sh"
export ASCEND_RT_VISIBLE_DEVICES=0
"$BASE/venv/bin/python" "$BASE/tools/verify_npu.py"
