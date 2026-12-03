#!/usr/bin/env bash
set -Eeuo pipefail
BASE=${HUNYUAN3D_HOME:-/opt/hunyuan3d-ascend-8npu}
if [[ ${EUID:-$(id -u)} -ne 0 ]]; then
  echo 'Run as root to install systemd units, or use scripts/run_dev.sh for a local test.' >&2
  exit 1
fi
for path in service/supervisor.py service/worker_npu.py service/router.py webui/server.py venv/bin/python; do
  test -e "$BASE/$path" || { echo "Missing $BASE/$path" >&2; exit 1; }
done
for path in models/Hunyuan3D-2 models/Hunyuan3D-2mv cann/ascend-toolkit/set_env.sh; do
  test -e "$BASE/$path" || { echo "Missing $BASE/$path" >&2; exit 1; }
done
mkdir -p "$BASE/logs" "$BASE/outputs/service" "$BASE/tmp" "$BASE/webui/uploads" "$BASE/webui/thumbs"

sed "s|__BASE__|$BASE|g" "$BASE/systemd/hunyuan3d.service.template" > /etc/systemd/system/hunyuan3d.service
sed "s|__BASE__|$BASE|g" "$BASE/systemd/webui-workbench@.service.template" > /etc/systemd/system/webui-workbench@.service
systemctl daemon-reload
systemctl enable hunyuan3d webui-workbench@3094 webui-workbench@8110 webui-workbench@9011
if [[ "${SKIP_SERVICE_START:-0}" != "1" ]]; then
  systemctl restart hunyuan3d
  systemctl restart webui-workbench@3094 webui-workbench@8110 webui-workbench@9011
fi

cat <<EOF
Installed:
  Router: http://127.0.0.1:18080
  WebUI:  http://127.0.0.1:3094
          http://127.0.0.1:8110
          http://127.0.0.1:9011
The router binds 0.0.0.0. Restrict it to a trusted network or place it behind authentication.
Check readiness with: curl http://127.0.0.1:18080/ready
EOF
