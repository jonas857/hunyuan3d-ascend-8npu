#!/usr/bin/env bash
set -Eeuo pipefail
BASE=${HUNYUAN3D_HOME:-/opt/hunyuan3d-ascend-8npu}
INSTALL_ROOT="$BASE/cann"
mkdir -p "$INSTALL_ROOT" "$BASE/tmp"
export TMPDIR="$BASE/tmp"
chmod +x "$BASE"/packages/Ascend-cann-*.run
"$BASE/packages/Ascend-cann-toolkit_8.2.RC1_linux-aarch64.run" --full --quiet --install-path="$INSTALL_ROOT"
"$BASE/packages/Ascend-cann-kernels-910b_8.2.RC1_linux-aarch64.run" --install --quiet --install-path="$INSTALL_ROOT"
echo '=== CANN installation ==='
ls -l "$INSTALL_ROOT"
ls -l "$INSTALL_ROOT/ascend-toolkit" 2>/dev/null || true
