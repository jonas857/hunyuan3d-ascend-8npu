# Notices and third-party licenses

Copyright 2026 Hunyuan3D Ascend 8NPU contributors.

The original service orchestration, deployment scripts, WebUI, acceptance tooling and documentation in this repository are licensed under Apache-2.0. See `LICENSE`.

This repository does **not** redistribute Hunyuan3D model weights or the complete upstream source trees. They are fetched by `scripts/prepare_upstream.sh` and `scripts/download_models.sh` at their pinned revisions and remain subject to their own licenses.

## Upstream components

- Tencent Hunyuan3D-2, revision `f8db63096c8282cb27354314d896feba5ba6ff8a`:
  https://github.com/Tencent-Hunyuan/Hunyuan3D-2
- CANN Recipes for Embodied AI, revision `869356f6e33275dcd36e3260b1d72bfc980da4e8`:
  https://gitcode.com/cann/cann-recipes-embodied-ai
- CANN Hunyuan3D single-NPU adaptation guide:
  https://gitcode.com/cann/cann-recipes-embodied-ai/blob/master/3d_vision/Hunyuan3D/README.md

Review the LICENSE and NOTICE files in those repositories before use or redistribution. In particular, the Hunyuan3D model weights and some model code have their own Tencent Hunyuan license terms; they are not relicensed by this repository's Apache-2.0 license.

## Three.js

The WebUI includes unmodified Three.js r160 modules:

- `three.module.js`
- `addons/controls/OrbitControls.js`
- `addons/loaders/GLTFLoader.js`
- `addons/utils/BufferGeometryUtils.js`

Three.js is licensed under the MIT License. See `webui/static/vendor/LICENSE` and https://github.com/mrdoob/three.js/tree/r160.

## Experiment data

The JSON and NPU text files under `benchmarks/raw/` contain benchmark reports only. They do not include model weights, uploaded images, generated 3D assets, logs containing user requests, or access credentials.
