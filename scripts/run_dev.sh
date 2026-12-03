#!/usr/bin/env bash
set -Eeuo pipefail
BASE=${HUNYUAN3D_HOME:-/opt/hunyuan3d-ascend-8npu}
export HOME=${HOME:-/root}
export PYTHONUNBUFFERED=1
export HUNYUAN3D_HOME="$BASE"
export ROUTER_PORT=${ROUTER_PORT:-18080}
export TOTAL_WORKERS=${TOTAL_WORKERS:-8}
export DUAL_ROLE=${DUAL_ROLE:-1}
export STARTUP_DEADLINE=${STARTUP_DEADLINE:-1800}
source "$BASE/cann/ascend-toolkit/set_env.sh"
source "$BASE/src/cann-recipes-embodied-ai/3d_vision/Hunyuan3D/set_env.sh"
cd "$BASE"
exec "$BASE/venv/bin/python" "$BASE/service/supervisor.py"
