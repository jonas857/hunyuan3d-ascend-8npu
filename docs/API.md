# API 与前端使用

## 服务地址

- Router：`http://<server-ip>:18080`
- WebUI：`http://<server-ip>:3094`、`:8110`、`:9011`

Router 和 WebUI 默认没有内置鉴权，不应直接暴露到不可信网络。

## 健康检查

```http
GET /health
GET /ready
```

`/health` 返回 Worker 能力、忙闲、累计成功/失败、常驻内存和队列状态。`/ready` 仅在 8 个 Worker 全部就绪时返回 200，否则返回 503。

目标状态：

```json
{
  "status": "ok",
  "max_concurrency": 8,
  "ready_workers": 8,
  "capacity": {"single": 8, "multiview": 8}
}
```

每个 Worker 的 `role` 为 `any`，`capabilities` 同时包含 `single` 和 `multiview`。

## 单图生成

```http
POST /generate
Content-Type: multipart/form-data
```

字段：

| 字段 | 必需 | 默认 | 说明 |
|---|---|---:|---|
| `file` | 是 | - | PNG/JPEG/WebP 等图片，最大 25MiB |
| `steps` | 否 | 100 | 1–200 |
| `seed` | 否 | 12345 | 整数随机种子 |
| `face_count` | 否 | 20000 | 1000–100000 |

```bash
curl -X POST \
  -F "file=@/path/input.png" \
  -F "steps=100" \
  -F "seed=12345" \
  -F "face_count=20000" \
  http://127.0.0.1:18080/generate
```

## 多视图生成

```http
POST /generate_mv
Content-Type: multipart/form-data
```

字段：

| 字段 | 角度/用途 | 必需 |
|---|---|---|
| `front` | 0° 正面 | 是 |
| `left` | 正面顺时针 90° | 否 |
| `back` | 180° 背面 | 否 |
| `right` | 270° 右侧 | 否 |

`steps`、`seed`、`face_count` 与单图相同，每个视图文件最大 25MiB。

```bash
curl -X POST \
  -F "front=@/path/front.png" \
  -F "left=@/path/left.png" \
  -F "back=@/path/back.png" \
  -F "steps=100" \
  -F "seed=12345" \
  -F "face_count=20000" \
  http://127.0.0.1:18080/generate_mv
```

视图由字段名而不是图片文件名决定。RGBA 直接使用，RGB 图片通过本地 U2Net 去背景。

## 响应与 GLB 下载

成功响应示例字段：

```json
{
  "asset_id": "...",
  "worker_id": 1,
  "npu_id": 0,
  "role": "any",
  "mode": "multiview",
  "views": ["front", "left", "back"],
  "triangles": 20000,
  "elapsed_seconds": 150.0,
  "queue_wait_seconds": 0.0,
  "npu_max_memory_allocated_mb": 22000.0,
  "sha256": "...",
  "glb_url": "/assets/worker-1/<asset_id>.glb",
  "max_concurrency": 8
}
```

下载：

```bash
curl -o result.glb \
  "http://127.0.0.1:18080/assets/worker-1/<asset_id>.glb"
```

Router 的两个生成接口是同步长请求；WebUI 在其外提供异步 job id 和轮询。

## WebUI 异步接口

### 提交任务

```http
POST /api/generate
POST /api/generate_mv
```

字段名与 Router 相同。WebUI 每张图片最大 15MiB，`steps` 限制为 20–200，`face_count` 限制为 5000–50000。

返回：

```json
{"job_id": "...", "seed": 12345}
```

### 查询任务

```http
GET /api/jobs/{job_id}
```

状态包括 `queued`、`running`、`done`、`failed`。后端暂时不可用时，WebUI 会对部分瞬时错误自动重试。

多个 WebUI 实例通过 `jobs.json` 共享状态。当前版本使用 `updated_at` 比较记录新旧，并通过跨进程文件锁和原子替换防止旧状态覆盖终态。轮询任务或下载模型时还会自动核对 Worker 产物，跨 WebUI 重启后才完成的任务可自动恢复为 `done`。若历史版本出现任务已完成但仍显示排队，也可用 `tools/reconcile_jobs.py` 按 seed 校验 Worker 产物并批量恢复，详见故障排查文档。

### 下载模型

```http
GET /api/models/{job_id}.stl
GET /api/models/{job_id}.glb
```

- STL：默认下载格式；首次请求从 GLB 转换并在同目录缓存，返回 `model/stl`；
- GLB：保留材质和内嵌贴图，返回 `model/gltf-binary`，也是 Three.js 预览输入。

### 输入图片

```http
GET /api/uploads/{job_id}?view=front
GET /api/uploads/{job_id}?view=left
GET /api/uploads/{job_id}?view=back
GET /api/uploads/{job_id}?view=right
```

## 前端操作

1. 选择“单图生成”或“多视图生成”；
2. 多视图可一次选择或拖入最多 4 张图片；
3. 文件名包含 `front/left/back/right` 或 `正面/左侧/背面/右侧` 时自动识别，否则按顺序分配；
4. 可将图片拖到单个视图卡片进行替换，或单独移除；
5. 正面必须存在，然后点击生成；
6. 完成后可旋转、缩放、自动旋转或查看线框；
7. 默认下载 STL，也可以下载含贴图 GLB。

即使 WebGL 预览失败，STL/GLB 下载按钮仍保留可用。
