# 故障排查

## `/health` 可用，但 `/ready` 为 503

表示部分 Worker 尚未加载完成。检查：

```bash
curl http://127.0.0.1:18080/health | python3 -m json.tool
journalctl -u hunyuan3d -n 100 --no-pager
tail -n 80 "$HUNYUAN3D_HOME/logs/worker-1.log"
```

8 卡双管线首次加载可能需要数分钟。

## `KeyError: HOME` / `InitCannKB failed` / `GEInitialize failed`

确认 systemd unit 包含：

```ini
Environment=HOME=/root
Environment=USER=root
Environment=LOGNAME=root
```

然后执行：

```bash
sudo systemctl daemon-reload
sudo systemctl restart hunyuan3d
```

## `libhccl.so` 或 CANN 库找不到

不要只检查 Python 包。确认 CANN 环境在 Worker 启动前加载：

```bash
source "$HUNYUAN3D_HOME/cann/ascend-toolkit/set_env.sh"
source "$HUNYUAN3D_HOME/src/cann-recipes-embodied-ai/3d_vision/Hunyuan3D/set_env.sh"
```

检查 unit 中 `ExecStart` 是否包含两个 `source`，以及 `LD_LIBRARY_PATH` 是否被错误覆盖。

## `NPU out of memory`

- 确认没有旧 Worker、探针或其他模型占用同一物理卡；
- 使用 `npu-smi info` 检查每卡进程与 HBM；
- 当前双能力模式每卡同时保留 single 和 multiview DiT，不能简单按单管线显存估算；
- 已验证峰值为 22.3GiB，但其他模型或不同参数可能超过 32GB；
- 如果必须降低常驻量，可在 unit 中改为 `DUAL_ROLE=0` 并设置 `MV_WORKERS`，改为单图/多视图分池，但这会牺牲两类任务各自的可用卡数。

## 扩展编译竞争或失败

```bash
export TMPDIR="$HUNYUAN3D_HOME/tmp"
export TORCH_EXTENSIONS_DIR="$HUNYUAN3D_HOME/packages/torch-extensions"
bash "$HUNYUAN3D_HOME/scripts/compile_and_verify.sh"
```

先完成预编译，再启动 8 个 Worker。确认 Ninja、编译器、CANN 环境和 `libgl1` 已安装。

## 权重加载失败或频繁访问网络

```bash
"$HUNYUAN3D_HOME/venv/bin/python" "$HUNYUAN3D_HOME/tools/verify_weights.py"
```

8 个关键权重的文件大小和 SHA256 必须全部通过。运行服务时保持：

```bash
HF_HUB_OFFLINE=1
TRANSFORMERS_OFFLINE=1
```

## 多视图报错或结果视角错误

检查上传字段：`front`、`left`、`back`、`right`。角度由字段决定，不是由文件内容自动推断。建议先使用明确命名的前/左/后三张图片进行验收。

## WebUI 显示后端 `down`

```bash
curl http://127.0.0.1:18080/health
systemctl status hunyuan3d
systemctl status webui-workbench@9011
```

WebUI 进程存在并不代表模型就绪。应同时检查 Router、8 个 Worker 和 `/ready`。

## STL 下载成功，但不能直接打印

这是模型网格质量问题，不是 STL 转换问题。STL 仅保存三角面，不修复开放边或非流形结构。请在 Blender、MeshLab 或切片软件中检查并修复。

## WebUI 一直显示 queued/running，但 Router 已空闲

先按 seed 检查 Worker 是否已经产出，不要立即重新生成：

```bash
HUNYUAN3D_HOME=/opt/hunyuan3d-ascend-8npu \
  /opt/hunyuan3d-ascend-8npu/venv/bin/python \
  /opt/hunyuan3d-ascend-8npu/tools/reconcile_jobs.py
```

该命令默认 dry-run，只列出可以恢复的任务。确认后：

```bash
sudo systemctl stop webui-workbench@3094 webui-workbench@8110 webui-workbench@9011
HUNYUAN3D_HOME=/opt/hunyuan3d-ascend-8npu \
  /opt/hunyuan3d-ascend-8npu/venv/bin/python \
  /opt/hunyuan3d-ascend-8npu/tools/reconcile_jobs.py --apply
sudo systemctl start webui-workbench@3094 webui-workbench@8110 webui-workbench@9011
```

恢复脚本只接受唯一 seed 匹配且 GLB/SHA256 均有效的记录，匹配不到的任务保持原状。执行前会备份 `jobs.json`。

当前版本使用 `updated_at` 合并任务状态、跨进程文件锁和唯一临时文件原子替换，避免旧 `queued` 覆盖新的 `running/done`。若只有旧版本出现此问题，请先升级 WebUI 代码。

## 重启缓慢或残留 Worker

CANN/TBE 可能产生较多子进程。检查：

```bash
systemctl status hunyuan3d
ps -ef | grep -E 'worker_npu|supervisor.py|router.py' | grep -v grep
curl http://127.0.0.1:18080/health
```

不要在仍有重要生成任务时强制重启。先等待 `/health` 中 `busy_workers=0`、`pending_requests=0`。
