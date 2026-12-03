# Contributing

欢迎提交 issue 和 pull request，尤其是其他 Atlas A2 配置、CANN 版本和性能数据。

## 提交前检查

```bash
python tests/static_checks.py
find scripts -type f -name '*.sh' -print0 | xargs -0 -n1 bash -n
```

如果已有项目依赖，可额外运行：

```bash
python tests/runtime_smoke.py
python tests/webui_state_smoke.py
```

## 数据和隐私

不要提交：

- 模型权重、CANN 安装包或完整上游源码；
- 用户上传图片、生成 GLB/STL、任务历史或日志；
- 内网 IP、主机别名、token、cookie、私钥或账号信息；
- 无权公开的数据集、品牌素材或人物图片。

提交 benchmark 时请附硬件、驱动、CANN、上游 commit、参数、并发数、成功率和原始匿名化 JSON。不要把不同步数、冷启动/常驻或单阶段/完整流水线的数据直接混合比较。

## 代码约定

- 运行路径通过 `HUNYUAN3D_HOME` 配置，不新增硬编码服务器路径；
- 默认目标为 8 个双能力 Worker，修改调度行为时同时更新文档和验收；
- 上游代码通过固定 commit 拉取，不直接复制进本仓库；
- 新增第三方文件必须附许可证和 NOTICE。
