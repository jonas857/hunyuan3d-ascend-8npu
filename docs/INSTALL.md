# 部署指南：Hunyuan3D-2.0 × 8 Ascend 910B

本文给出与公开实验数据对应的部署顺序。默认所有组件位于 `HUNYUAN3D_HOME`，不覆盖系统已有 CANN。

## 1. 已验证环境

| 项目 | 版本/配置 |
|---|---|
| OS | Ubuntu 22.04 aarch64 |
| NPU | 8×Ascend 910B4，单卡 32768MB |
| 驱动 | 25.5.1 |
| CANN | 8.2.RC1，项目目录独立安装 |
| Python | 3.10.12 |
| PyTorch | 2.6.0 |
| torch_npu | 2.6.0.post3 |
| diffusers / transformers | 0.31.0 / 4.46.3 |
| FastAPI / Uvicorn | 0.162.5 / 0.54.0 |
| CANN Recipes | `869356f6e33275dcd36e3260b1d72bfc980da4e8` |
| Tencent Hunyuan3D-2 | `f8db63096c8282cb27354314d896feba5ba6ff8a` |

其他 aarch64 Atlas A2 环境可以尝试，但公开实验数据只代表上述配置。

## 2. 系统准备

安装基础工具：

```bash
sudo apt-get update
sudo apt-get install -y git python3 python3-venv python3-dev build-essential ninja-build libgl1 curl
```

检查驱动：

```bash
npu-smi info
```

应看到 8 张健康 NPU。先处理驱动问题，再继续安装模型环境。

设置运行目录并克隆本仓库：

```bash
export HUNYUAN3D_HOME=/opt/hunyuan3d-ascend-8npu
sudo mkdir -p "$HUNYUAN3D_HOME"
sudo chown "$USER":"$USER" "$HUNYUAN3D_HOME"
git clone https://github.com/jonas857/hunyuan3d-ascend-8npu.git "$HUNYUAN3D_HOME"
cd "$HUNYUAN3D_HOME"
```

如需其他目录，后续所有命令都使用同一个 `HUNYUAN3D_HOME`。

## 3. 准备上游代码

```bash
bash scripts/prepare_upstream.sh
```

脚本执行以下操作：

1. 克隆并固定 CANN Recipes commit；
2. 克隆并固定 Tencent Hunyuan3D-2 commit；
3. 按官方方法，将腾讯源码以非覆盖方式补充到 CANN 的 NPU 适配目录；
4. 排除 VCS 元数据，不把上游历史复制为本项目历史。

权重在此步骤不会下载。

## 4. 安装独立 CANN 8.2.RC1

从昇腾官网下载并放入 `packages/`：

```text
Ascend-cann-toolkit_8.2.RC1_linux-aarch64.run
Ascend-cann-kernels-910b_8.2.RC1_linux-aarch64.run
```

然后执行：

```bash
bash scripts/install_cann.sh
```

CANN 安装到 `$HUNYUAN3D_HOME/cann`，不会主动降级系统原有 CANN。安装器可能按自身流程更新 `/etc/Ascend/ascend_cann_install.info`，生产机器上执行前请备份该注册信息。

## 5. 安装 Python 与固定依赖

```bash
bash scripts/install_python_deps.sh
```

脚本会创建 `venv`、安装 ModelScope、PyTorch/torch_npu、项目依赖和兼容版本。默认 PyPI 镜像为腾讯云，可覆盖：

```bash
export PIP_INDEX_URL=https://pypi.org/simple
bash scripts/install_python_deps.sh
```

固定依赖可避免以下已遇到的问题：

- transformers 5.x 与旧管线不兼容；
- OpenCV 5 的兼容问题；
- 新版 setuptools 移除 TorchAir 所需的 `pkg_resources`；
- FastAPI/Starlette 接口变化；
- 多线程首次 JIT 编译竞争。

安装结束会执行一次 NPU 矩阵乘法验证。

## 6. 下载并校验模型权重

```bash
bash scripts/download_models.sh
```

下载内容约 19GiB：

- `Hunyuan3D-2/hunyuan3d-dit-v2-0`
- `Hunyuan3D-2/hunyuan3d-paint-v2-0`
- `Hunyuan3D-2/hunyuan3d-delight-v2-0`
- `Hunyuan3D-2mv/hunyuan3d-dit-v2-mv`

脚本最后使用 `tools/verify_weights.py` 校验 8 个关键权重的文件大小和 SHA256。权重不随本开源仓库分发；请遵守上游模型许可证。

如果网络中断，可重新执行相同命令。运行时通过以下变量强制离线加载：

```bash
HF_HUB_OFFLINE=1
TRANSFORMERS_OFFLINE=1
```

## 7. 编译扩展并验证

```bash
bash scripts/compile_and_verify.sh
```

该步骤编译 differentiable renderer，并预编译 `rasterize_image` 到项目独立缓存，避免 8 个 Worker 首次启动时同时 JIT 竞争。

随后可再次验证：

```bash
"$HUNYUAN3D_HOME/venv/bin/python" "$HUNYUAN3D_HOME/tools/verify_npu.py"
"$HUNYUAN3D_HOME/venv/bin/python" "$HUNYUAN3D_HOME/tools/verify_weights.py"
```

## 8. 安装 8 卡服务

```bash
sudo -E bash scripts/install_services.sh
```

脚本会：

- 创建日志、输出、上传目录；
- 根据 `HUNYUAN3D_HOME` 生成两个 systemd unit；
- 安装主服务和 3094/8110/9011 三个 WebUI；
- 设置开机自启并启动服务。

只安装配置、暂不启动：

```bash
sudo -E env SKIP_SERVICE_START=1 bash scripts/install_services.sh
```

systemd 中显式设置了 `HOME=/root`。这是必要的：部分 CANN TBE/GE 版本在没有 `HOME` 时会触发 `KeyError → InitCannKB failed → GEInitialize failed`。

### 启动与就绪

```bash
systemctl status hunyuan3d
journalctl -u hunyuan3d -f
curl http://127.0.0.1:18080/health | python3 -m json.tool
curl http://127.0.0.1:18080/ready | python3 -m json.tool
```

8 卡同时加载可能需要数分钟。`/health` 可用但 `/ready` 返回 503 时，通常表示部分 Worker 仍在加载。最终应看到：

```json
{
  "status": "ok",
  "ready_workers": 8,
  "capacity": {"single": 8, "multiview": 8}
}
```

### 端口

| 服务 | 地址 |
|---|---|
| Router | `0.0.0.0:18080` |
| Worker 1–8 | `127.0.0.1:18201–18208` |
| WebUI | `0.0.0.0:3094, :8110, :9011` |

Router 和 WebUI 默认无鉴权，请限制在可信网络。

## 9. 不使用 systemd 的开发模式

终端 1：

```bash
bash scripts/run_dev.sh
```

终端 2：

```bash
WEBUI_PORT=9011 bash scripts/run_webui.sh
```

开发模式仍然启动 8 个 Worker，注意端口和已有 systemd 服务不能重复占用。

## 10. 运行验收

准备自己的前/左/后三张图片：

```bash
"$HUNYUAN3D_HOME/venv/bin/python" \
  "$HUNYUAN3D_HOME/tools/dual8_acceptance.py" \
  --front /absolute/path/front.png \
  --left /absolute/path/left.png \
  --back /absolute/path/back.png \
  --steps 100
```

输出目录：

```text
$HUNYUAN3D_HOME/outputs/dual8-validation
```

验收会真正消耗全部 8 张 NPU 的计算资源，不应在其他重要任务运行期间执行。

## 11. 更新与回退

- 更新本仓库代码后，需要重新执行 `sudo -E bash scripts/install_services.sh` 或重启相关服务；
- 修改 `HUNYUAN3D_HOME` 后必须重新生成 systemd unit；
- 停止大量 CANN/TBE 子进程可能较慢，不能只检查主 PID；应同时检查 `/ready` 和残留 Worker 进程；
- 模型输出、上传图片和 `webui/jobs.json` 不属于代码更新内容，备份后再清理；
- 公开上传、日志或 benchmark 时，先移除内网地址、用户图片、任务记录和凭据。

故障排查见 [TROUBLESHOOTING.md](TROUBLESHOOTING.md)。
