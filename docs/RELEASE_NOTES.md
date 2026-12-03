# v1.0.0 — 8-NPU dual-capability serving

首个公开版本，提供 Hunyuan3D-2.0 在 8×Ascend 910B 32GB 上的可复现部署与实验数据。

## 内容

- 8 个独立双能力 Worker，每卡同时常驻单图、多视图和 Paint；
- 统一 Router 与排队，单图/多视图均可使用全部 8 卡；
- systemd 部署、健康检查、异常重启和开发模式；
- 多图片批量选择与拖放，支持 front/left/back/right 分配和单卡片替换；
- Three.js GLB 预览、默认 STL 下载、保留含贴图 GLB；
- 固定上游 commit、依赖版本和 8 个关键权重 SHA256；
- 完整安装、API、故障排查与 benchmark 文档；
- 无 NPU 静态检查与临时目录 runtime smoke test。

## 实验结果

在 8×Ascend 910B4 32GB 上，同时提交 8 个 100-step 三视图任务：

- 8/8 成功，0 失败；
- 使用全部 Worker 1–8、NPU 0–7；
- 整批 157.253 秒；
- 实测 183.14 个模型/小时；
- 单任务 148.994–154.809 秒；
- 最高 PyTorch NPU 内存 22,805.5MB；
- 8 个 GLB 均为 20,000 三角面，UV、材质、内嵌贴图和 SHA256 校验通过。

原始数据位于 `benchmarks/raw/`，详见 `docs/BENCHMARKS.md`。

## 发布边界

- 不包含模型权重、用户图片、生成模型、任务历史、内网凭据；
- 自研代码和文档采用 Apache-2.0；
- Three.js 采用 MIT；
- 模型权重和上游代码遵循各自许可证；
- STL 不保证水密或可打印，生成网格仍需后处理。
