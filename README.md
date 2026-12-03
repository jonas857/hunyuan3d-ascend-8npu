# Hunyuan3D-2.0 on 8×Ascend 910B

**Eight independent, dual-capability NPU workers for single-view and multiview image-to-3D generation, with queued APIs, a drag-and-drop WebUI, GLB preview, STL download, systemd deployment and reproducible benchmarks.**

面向 **8×Ascend 910B 32GB** 的 Hunyuan3D-2.0 开源部署方案。每张 NPU 常驻一套完整模型，单图、多视图和 Paint 均可使用全部 8 卡；提供多图片拖拽上传、GLB 在线预览、STL/GLB 下载，以及已验证的 8 卡并发实验数据。

> 这是社区工程化部署项目，不是腾讯或华为的官方仓库。底层 NPU 适配来自 CANN 单卡样例；本仓库补充 8 卡任务级并发、服务化、前端与验收体系。

## 实测摘要

测试日期：2026-12-03。硬件：8×Ascend 910B4 32GB，Kunpeng-920，1TB RAM。

| 指标 | 实测结果 |
|---|---:|
| 同时提交的三视图任务 | 8 个，均为 100 diffusion steps |
| 成功率 | **8/8，0 失败** |
| 实际使用 Worker / NPU | **1–8 / 0–7，全部使用** |
| 最大同时忙 Worker | **8** |
| 整批墙钟时间 | **157.253 秒** |
| 实测吞吐 | **183.14 个模型/小时** |
| 单任务生成耗时 | **148.994–154.809 秒** |
| 最高 PyTorch NPU 内存峰值 | **22,805.5 MB（约 22.3 GiB）** |
| OOM | **0** |
| GLB 校验 | **8/8：20,000 三角面、UV、材质、内嵌贴图、SHA256 全部通过** |

完整数据见 [实验报告](docs/BENCHMARKS.md) 和 [原始 JSON](benchmarks/raw/stress-8mv-summary.json)。

## 核心特性

- **8 卡双能力 Worker**：`DUAL_ROLE=1`，每卡同时加载 single DiT、multiview DiT 和 Paint；
- **任务级并发**：一卡一 Worker、一请求一卡，不使用张量并行，不依赖 HCCL；
- **统一队列**：单图 `/generate` 和多视图 `/generate_mv` 共享 8 卡容量，超额请求排队；
- **多图片上传**：批量拖放、按文件名或顺序分配 front/left/back/right、单卡片替换；
- **在线预览**：Three.js + GLTFLoader，支持旋转、缩放、自动旋转和线框；
- **双格式下载**：默认二进制 STL，保留含贴图 GLB；历史 GLB 也可按需转换；
- **生产化运行**：systemd、常驻模型、健康检查、异常重启、开机自启；
- **可靠任务状态**：版本化合并、跨进程文件锁和原子写入，支持按 seed 恢复历史任务；
- **可重复验收**：WebUI 单图/多视图冒烟 + 8 卡多视图并发 + GLB 结构校验；
- **不包含权重或用户数据**：上游按固定 commit 拉取，权重通过 ModelScope 下载并校验 SHA256。

## 架构

```text
Browser
  │ single or front/left/back/right uploads
  ▼
WebUI :3094 / :8110 / :9011
  │ asynchronous job + polling + preview + STL/GLB download
  ▼
Router :18080 ─────────────── excess requests wait in queue
  │
  ├─ Worker 1 / :18201 → NPU 0 ─ single DiT + multiview DiT + Paint
  ├─ Worker 2 / :18202 → NPU 1 ─ single DiT + multiview DiT + Paint
  ├─ Worker 3 / :18203 → NPU 2 ─ single DiT + multiview DiT + Paint
  ├─ Worker 4 / :18204 → NPU 3 ─ single DiT + multiview DiT + Paint
  ├─ Worker 5 / :18205 → NPU 4 ─ single DiT + multiview DiT + Paint
  ├─ Worker 6 / :18206 → NPU 5 ─ single DiT + multiview DiT + Paint
  ├─ Worker 7 / :18207 → NPU 6 ─ single DiT + multiview DiT + Paint
  └─ Worker 8 / :18208 → NPU 7 ─ single DiT + multiview DiT + Paint
```

每卡常驻约 17.5GB；本批次压测最高 PyTorch NPU 内存峰值约 22.3GiB，32GB 卡仍有约 10GB 余量。

## 快速部署

### 前置条件

- Ubuntu 22.04 aarch64；
- 8×Ascend 910B/910B4 32GB 及已安装的 25.x 驱动；
- Python 3.10、Git、编译工具链和 `libgl1`；
- CANN 8.2.RC1 toolkit 与 910B kernels 安装包；
- 约 19GiB 模型权重下载空间和额外运行空间。

详细说明见 [部署文档](docs/INSTALL.md)。

```bash
export HUNYUAN3D_HOME=/opt/hunyuan3d-ascend-8npu
sudo mkdir -p "$HUNYUAN3D_HOME"
sudo chown "$USER":"$USER" "$HUNYUAN3D_HOME"
git clone https://github.com/jonas857/hunyuan3d-ascend-8npu.git "$HUNYUAN3D_HOME"
cd "$HUNYUAN3D_HOME"

# 1. 拉取固定版本的 CANN 适配与腾讯模型代码
bash scripts/prepare_upstream.sh

# 2. 将 CANN 安装包放入 packages/，然后安装到项目独立目录
#    Ascend-cann-toolkit_8.2.RC1_linux-aarch64.run
#    Ascend-cann-kernels-910b_8.2.RC1_linux-aarch64.run
bash scripts/install_cann.sh

# 3. Python 环境、依赖与模型权重
bash scripts/install_python_deps.sh
bash scripts/download_models.sh

# 4. 编译扩展并验证 NPU
bash scripts/compile_and_verify.sh

# 5. 安装并启动 systemd 服务
sudo -E bash scripts/install_services.sh

# 6. 等待全部 8 个 Worker 就绪
curl http://127.0.0.1:18080/ready | python3 -m json.tool
```

正常结果应包含：

```json
{
  "status": "ok",
  "ready_workers": 8,
  "max_concurrency": 8,
  "capacity": {"single": 8, "multiview": 8}
}
```

WebUI：`http://<server-ip>:3094`、`http://<server-ip>:8110` 或 `http://<server-ip>:9011`。

## API 示例

单图：

```bash
curl -X POST \
  -F "file=@/path/to/input.png" \
  -F "steps=100" \
  -F "seed=12345" \
  -F "face_count=20000" \
  http://127.0.0.1:18080/generate
```

三视图：

```bash
curl -X POST \
  -F "front=@/path/to/front.png" \
  -F "left=@/path/to/left.png" \
  -F "back=@/path/to/back.png" \
  -F "steps=100" \
  -F "seed=12345" \
  -F "face_count=20000" \
  http://127.0.0.1:18080/generate_mv
```

`right` 也可作为第四张可选视图。视图角度按字段识别，请放在正确位置。

WebUI 的下载接口：

```text
GET /api/models/{job_id}.stl   # 默认：二进制 STL，首次请求自动转换并缓存
GET /api/models/{job_id}.glb   # 含材质和内嵌贴图，也用于在线预览
```

更多接口与参数见 [API 文档](docs/API.md)。

## 重复 8 卡验收

准备自己的前/左/后图片，然后运行：

```bash
"$HUNYUAN3D_HOME/venv/bin/python" \
  "$HUNYUAN3D_HOME/tools/dual8_acceptance.py" \
  --front /path/to/front.png \
  --left /path/to/left.png \
  --back /path/to/back.png \
  --steps 100
```

脚本会先通过 WebUI 完成单图和多视图冒烟，再同时提交 8 个三视图任务，检查 8 个不同 Worker/NPU、GLB 下载、UV/材质/内嵌贴图和 SHA256。

## 仓库结构

```text
service/              8-Worker supervisor、dual-capability worker、router
webui/                多视图 WebUI、GLB 预览、STL/GLB 下载
scripts/              上游准备、安装、下载、编译、启动脚本
systemd/              可由 HUNYUAN3D_HOME 生成的服务模板
tools/                权重/NPU/GLB 校验与 8 卡验收脚本
docs/                 安装、架构、API、实验与故障排查文档
benchmarks/raw/       匿名化实验 JSON 与 NPU 状态证据
examples/             测试图片放置说明（不包含用户图片）
tests/                无 NPU 也可执行的静态检查
```

## 安全与质量限制

- Router 和 WebUI 默认未内置鉴权，请仅用于可信内网，或置于已有鉴权网关之后；
- STL 不包含颜色、材质或贴图，也不显式记录单位；
- 生成网格通常仍有非流形/开放边，STL **不等于可直接 3D 打印**，打印前必须检查、补洞和重拓扑；
- 本仓库不包含模型权重、用户上传图片、生成模型、任务历史或内网凭据；
- 模型权重及上游代码遵循各自许可证，详见 [NOTICE](NOTICE.md)。

## 参考项目

- [CANN Recipes：Hunyuan3D 2.0 单机单卡 NPU 样例](https://gitcode.com/cann/cann-recipes-embodied-ai/blob/master/3d_vision/Hunyuan3D/README.md)
- [Tencent Hunyuan3D-2 官方仓库](https://github.com/Tencent-Hunyuan/Hunyuan3D-2)

## License

自研部署代码、WebUI、工具和文档采用 [Apache-2.0](LICENSE)。Three.js 使用 MIT 许可证。模型权重和上游项目不适用本仓库的 Apache-2.0 许可，请分别审阅其条款。
