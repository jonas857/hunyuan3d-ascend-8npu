#!/usr/bin/env bash
set -Eeuo pipefail
BASE=${HUNYUAN3D_HOME:-/opt/hunyuan3d-ascend-8npu}
export HUNYUAN3D_HOME="$BASE"
export HUNYUAN3D_ROUTER_URL=${HUNYUAN3D_ROUTER_URL:-http://127.0.0.1:18080}
export WEBUI_PORT=${WEBUI_PORT:-9011}
export PYTHONUNBUFFERED=1
cd "$BASE/webui"
exec "$BASE/venv/bin/python" "$BASE/webui/server.py"
