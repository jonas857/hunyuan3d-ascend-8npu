# v1.0.1 — WebUI job-state reliability fix

## 修复

修复多实例 WebUI 共享 `jobs.json` 时，已完成的模型仍显示 `queued/running`，导致 GLB/STL 下载返回 404 的问题。

根因是旧逻辑在 `save_jobs()` 中无条件用磁盘记录替换内存对象，使 `run_job` 持有的任务对象与 `jobs` 字典脱钩，后续 `done` 更新没有写入正确记录。多个进程还共享同一个临时文件，缺少跨进程写锁。

## 改动

- 为任务增加 `updated_at`，按版本合并而非无条件覆盖；
- 合并时保留 `run_job` 持有的对象引用；
- 使用 `fcntl.flock` 进行跨进程写锁；
- 每次写入使用唯一临时文件并通过 `os.replace` 原子替换；
- 新任务记录 `owner_pid`，启动恢复时识别仍在运行的 WebUI 进程；
- `owner_pid` 不通过公共 API 暴露；
- 新增 `tools/reconcile_jobs.py`，按 seed 和 GLB/SHA256 恢复历史任务，无需重新生成；
- 轮询或下载时自动核对 Worker 产物，跨 WebUI 重启后才完成的任务也会自动恢复为 `done`；
- 新增 `tests/webui_state_smoke.py`，覆盖 queued→running→done、新旧状态合并、第二进程写入和跨重启自动恢复；
- CI 同时运行 runtime 与 WebUI 状态回归测试。

## 验证

- 6 条历史异常记录全部恢复为 `done`；
- 三个 WebUI 实例的任务状态一致；
- 三个实例的 GLB 和 STL 下载均通过；
- 作品墙可显示全部恢复任务；
- NPU Worker 无需重启，模型产物无需重新生成。
