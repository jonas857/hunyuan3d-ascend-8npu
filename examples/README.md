# 测试图片

本仓库不包含用户上传图片或实验输入资产。请在此目录或自己的数据目录准备图片。

多视图验收需要：

- `front.png`：0° 正面；
- `left.png`：正面顺时针 90°；
- `back.png`：180° 背面；
- `right.png`：270° 右侧，可选。

建议主体清晰、背景简单、视图方向一致。RGBA 图片可直接使用，RGB 图片会通过本地 U2Net 去背景。

运行验收时显式传入图片路径：

```bash
"$HUNYUAN3D_HOME/venv/bin/python" \
  "$HUNYUAN3D_HOME/tools/dual8_acceptance.py" \
  --front /absolute/path/front.png \
  --left /absolute/path/left.png \
  --back /absolute/path/back.png \
  --steps 100
```

可选 `--single /absolute/path/single.png` 指定另一张单图冒烟输入；未提供时使用 `--front`。

公开提交 issue 或 benchmark 前，请确认你有权分享相应图片和生成资产。
