#!/usr/bin/env bash
set -Eeuo pipefail
BASE=${HUNYUAN3D_HOME:-/opt/hunyuan3d-ascend-8npu}
CANN_COMMIT=869356f6e33275dcd36e3260b1d72bfc980da4e8
UPSTREAM_COMMIT=f8db63096c8282cb27354314d896feba5ba6ff8a
RECIPE=$BASE/src/cann-recipes-embodied-ai
UPSTREAM=$BASE/src/Hunyuan3D-2-upstream
WORK=$RECIPE/3d_vision/Hunyuan3D
mkdir -p "$BASE/src" "$BASE/logs" "$BASE/tmp"

if [[ ! -d "$RECIPE/.git" ]]; then
  git clone https://gitcode.com/cann/cann-recipes-embodied-ai.git "$RECIPE"
fi
git -C "$RECIPE" checkout "$CANN_COMMIT"
if [[ ! -d "$UPSTREAM/.git" ]]; then
  git clone https://github.com/Tencent-Hunyuan/Hunyuan3D-2.git "$UPSTREAM"
fi
git -C "$UPSTREAM" checkout "$UPSTREAM_COMMIT"

# Keep the CANN NPU-specific files and copy only missing upstream files.
# Exclude VCS metadata, user assets, outputs and local caches.
mkdir -p "$WORK"
for item in "$UPSTREAM"/* "$UPSTREAM"/.[!.]* "$UPSTREAM"/..?*; do
  [[ -e "$item" ]] || continue
  [[ "$item" == "$UPSTREAM/.git" ]] && continue
  cp -rn "$item" "$WORK"/
done

test -f "$WORK/minimal_demo_npu.py"
test -f "$WORK/hy3dgen/shapegen/pipelines.py"
echo "CANN recipe: $(git -C "$RECIPE" rev-parse HEAD)"
echo "Tencent upstream: $(git -C "$UPSTREAM" rev-parse HEAD)"
echo "Combined work tree: $WORK"
