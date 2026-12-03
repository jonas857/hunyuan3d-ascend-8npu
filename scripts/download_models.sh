#!/usr/bin/env bash
set -Eeuo pipefail
BASE=${HUNYUAN3D_HOME:-/opt/hunyuan3d-ascend-8npu}
export TMPDIR=$BASE/tmp
export MODELSCOPE_CACHE=$BASE/packages/modelscope-cache
export HF_HOME=$BASE/packages/huggingface
mkdir -p "$BASE/models" "$BASE/tmp" "$MODELSCOPE_CACHE" "$HF_HOME"

# Downloads are approximately 19 GiB. Rerun the same commands to resume/retry.
"$BASE/venv/bin/modelscope" download AI-ModelScope/Hunyuan3D-2 \
  --local-dir "$BASE/models/Hunyuan3D-2" \
  --max-workers "${MODEL_DOWNLOAD_WORKERS:-16}" \
  --include \
    'hunyuan3d-dit-v2-0/*' \
    'hunyuan3d-paint-v2-0/*' \
    'hunyuan3d-delight-v2-0/*' \
  --exclude \
    '*.ckpt' \
    'hunyuan3d-dit-v2-0/model.safetensors' \
    'hunyuan3d-paint-v2-0/unet/*.bin' \
    'hunyuan3d-paint-v2-0/vae/*.bin' \
    'hunyuan3d-delight-v2-0/unet/*.bin' \
    'hunyuan3d-delight-v2-0/vae/*.bin'

"$BASE/venv/bin/modelscope" download AI-ModelScope/Hunyuan3D-2mv \
  --local-dir "$BASE/models/Hunyuan3D-2mv" \
  --max-workers "${MODEL_DOWNLOAD_WORKERS:-16}" \
  --include 'hunyuan3d-dit-v2-mv/*'

"$BASE/venv/bin/python" "$BASE/tools/verify_weights.py"
du -sh "$BASE/models/Hunyuan3D-2"/* "$BASE/models/Hunyuan3D-2mv"/* | sort -h
