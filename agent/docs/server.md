# HTTP Server

`agent-cook serve` 运行一个 FastAPI 服务进程。客户端提交任务后取得 Run ID。后台按并发上限执行，并把排队状态、附件和事件存入数据目录的 SQLite，产物存入同一目录的 `artifacts/`。

## 启动

用 `./install` 或 `install.cmd` 准备环境，在系统用户目录的 `agent-cook.json` 填写 `api_keys.openrouter`、`models.chat` 和独立的 `server.token`。同一文件可配置 Exa、E2B、生图模型和服务默认值。[配置位置](install.md#配置) · [配置示例](../agent-cook.example.json)

```bash
./cook serve --host 127.0.0.1 --port 8000 --concurrency 2
```

加入 `--sandbox docker` 或 `--sandbox e2b` 可接收文件、运行脚本和交付产物。用 `server.data_dir` 或 `--data-dir` 指定持久化目录。每个数据目录由一个服务进程使用。用 `--config` 指定配置文件，或用 `--request` 加载部署者维护的任务和扩展选项。请求里的任务、附件 ID 与模型选项通过 HTTP 提交。

## API

请求携带 `Authorization: Bearer <service-token>`。部署服务时由反向代理提供 HTTPS，并允许 SSE 流式响应。

| 接口 | 用途 |
|---|---|
| `GET /healthz` | 检查进程和认证 |
| `GET /v1/models` | 查询可选的对话和生图模型 |
| `POST /v1/files?name=sales.csv` | 请求体是文件原始字节。返回 `file_id` |
| `POST /v1/runs` | JSON 包含 `task`、可选 `file_ids`、`model` 和 `image_model`。返回 `202` 以及 `run_id` |
| `GET /v1/runs/{id}` | 查询任务状态、答复和产物 |
| `GET /v1/runs/{id}/events` | 获取 SSE 事件流。设置 `Last-Event-ID` 从指定序号之后续接 |
| `POST /v1/runs/{id}/cancel` | 请求取消排队中或执行中的任务 |
| `GET /v1/runs/{id}/artifacts/{artifact_id}` | 下载产物 |

`POST /v1/runs` 可带 `Idempotency-Key`。相同请求可重试并读到同一 Run ID。断开 SSE 后任务继续执行。服务重启会恢复排队任务，之前执行中的任务会标记为 `interrupted`。

## 连续对话

个人电脑上可以运行 `./cook serve --local --data-dir ~/.agent-cook/service`。该模式将主机强制设为 127.0.0.1，使用本地原生沙箱。服务仍要求独立 token。只有可信任的单人客户端可以连接。模型记录、上传的文件和结果保存在服务端，注意保护和备份数据目录。

1. 可选地 POST `/v1/projects`，正文包含 `name` 和 `instructions`。POST `/v1/sessions`，传入 `name` 和可选的 `project_id`。两个集合都可 GET 列表，PATCH 对应 ID 可以改名和归档。
2. POST `/v1/runs` 时带上 `session_id`。同一会话只允许一个活动任务。上传的文件支持相对目录，重名路径由新附件覆盖。后续轮次会恢复成功任务的对话、检查点和可容纳的附件及交付文件，超出传输预算时告知模型。失败或取消的任务仍可查阅，历史不会写进下一轮提示。
3. GET `/v1/sessions/{id}` 获取会话中的任务。订阅每次运行的 SSE，按序号去重。每次 `model.started` 后累积 `message.delta`，以最终运行记录为准。中途退出客户端不影响服务。
4. POST `/v1/runs/{id}/steer` 提交 `{"text":"请改用中文"}`，在完整的工具调用与结果之后注入。POST 同路径下的 `pause` 和 `resume` 可在模型或工具边界等待和恢复。正在运行的工具会先完成，暂停期间占用一个运行名额。要立即结束请用 `cancel`。
5. GET `/v1/capabilities` 查看服务启用的工作区、扩展和搜索能力。客户端无法提交任意插件路径。

## 容器部署

在仓库的 `agent/` 目录构建服务镜像。使用命名卷保留数据。可将配置文件提供给容器用户，并在镜像名之后添加 `--config /data/agent-cook.json`。也可以复制 `.env.example` 为 `.env`、填入配置，再用下面的 `--env-file` 启动。

```bash
docker build -f Dockerfile.server -t agent-cook-server:local .
docker run --rm --env-file .env -p 127.0.0.1:8000:8000 \
  -v agent-cook-data:/data agent-cook-server:local --sandbox none
```

服务镜像也支持配置 `E2B_API_KEY` 和 `E2B_TEMPLATE` 后传入 `--sandbox e2b`。使用宿主 Docker 作为任务后端时，可用 `./cook docker` 准备任务镜像，再运行 `./cook serve --sandbox docker`。
