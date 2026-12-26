# HTTP Server

`agent-cook serve` 运行一个 FastAPI 服务进程。客户端提交任务后取得 Run ID。后台按会话调度，并把排队状态、附件和事件存入数据目录的 SQLite，产物存入同一目录的 `artifacts/`。

## 启动

用 `./install` 或 `install.cmd` 准备环境，在系统用户目录的 `agent-cook.json` 填写 `api_keys.openrouter`、`models.chat` 和独立的 `server.token`。同一文件可配置 Exa、E2B、生图模型和服务默认值。[配置位置](install.md#配置) · [配置示例](../agent-cook.example.json)

```bash
./cook serve --host 127.0.0.1 --port 8000
```

默认允许独立会话同时运行，`--concurrency 0` 表示不设并发上限。独立部署可以显式设置正整数限制，命令行优先于 `server.concurrency`。桌面内置服务启动时固定传入 `--concurrency 0`，不受旧配置文件中单任务默认值的影响。同一会话内的补充要求使用 `steer`。模型配额和机器资源仍可能影响实际速度。

加入 `--sandbox docker` 或 `--sandbox e2b` 可接收文件、运行脚本和交付产物。用 `server.data_dir` 或 `--data-dir` 指定持久化目录。每个数据目录由一个服务进程使用。用 `--config` 指定配置文件，或用 `--request` 加载部署者维护的任务和扩展选项。请求里的任务、附件 ID 与模型选项通过 HTTP 提交。

## API

请求携带 `Authorization: Bearer <service-token>`。部署服务时由反向代理提供 HTTPS，并允许 SSE 流式响应。

| 接口 | 用途 |
|---|---|
| `GET /healthz` | 检查进程和认证 |
| `GET /v1/models` | 查询可选的对话和生图模型 |
| `POST /v1/files?name=sales.csv` | 请求体是文件原始字节。返回 `file_id` |
| `POST /v1/runs` | JSON 包含 `task`、可选 `file_ids`、`model` 和 `image_model`。传 `disable_image: true` 可跳过默认生图模型，不能同时指定模型。返回 `202` 以及 `run_id` |
| `GET /v1/runs/{id}` | 查询任务状态、答复和产物 |
| `GET /v1/runs/{id}/events` | 获取 SSE 事件流。设置 `Last-Event-ID` 从指定序号之后续接。加 `?follow=false` 只读取当前可用的至多 128 条事件并立即返回 |
| `POST /v1/runs/{id}/cancel` | 请求取消排队中或执行中的任务 |
| `GET /v1/runs/{id}/artifacts/{artifact_id}` | 下载产物 |

`POST /v1/runs` 可带 `Idempotency-Key`。相同请求可重试并读到同一 Run ID。断开 SSE 后任务继续执行。服务重启会恢复排队任务，之前执行中的任务会标记为 `interrupted`。

## 连续对话

个人电脑上可以运行 `./cook serve --local --data-dir ~/.agent-cook/service`。该模式将主机强制设为 127.0.0.1，使用本地原生沙箱。服务仍要求独立 token。只有可信任的单人客户端可以连接。模型记录、上传的文件和结果保存在服务端，注意保护和备份数据目录。

1. 可选地 POST `/v1/projects`，正文包含 `name` 和 `instructions`。POST `/v1/sessions`，传入 `name` 和可选的 `project_id`。两个集合都可 GET 列表，PATCH 对应 ID 可以改名和归档。
2. POST `/v1/runs` 时带上 `session_id`。同一会话只允许一个活动任务。上传的文件支持相对目录，重名路径由新附件覆盖。后续轮次会恢复成功任务的对话、检查点和可容纳的附件及交付文件，超出传输预算时告知模型。普通会话的任务如果失败、被取消或者服务中断，下一条消息会接上已保存的进度。
3. GET `/v1/sessions/{id}` 获取会话中的任务。订阅每次运行的 SSE，按序号去重。每次 `model.started` 后累积 `message.delta`，以最终运行记录为准。中途退出客户端不影响服务。
4. POST `/v1/runs/{id}/steer` 提交 `{"text":"请改用中文"}`，在完整的工具调用与结果之后注入。POST 同路径下的 `pause` 和 `resume` 可在模型或工具边界等待和恢复。正在运行的工具会先完成，显式配置并发上限时，暂停期间仍占用一个名额。要立即结束请用 `cancel`。
5. GET `/v1/capabilities` 查看服务启用的工作区、扩展和搜索能力。客户端无法提交任意插件路径。

### 继续中断的任务

普通会话的下一条消息会接续已保存的问答、工具调用和结果。任务结束不会触发摘要。预计输入超过 360,000 token 时，较早的上下文会被压缩，后续请求使用原始任务、压缩记录和未覆盖的消息。

查看 `GET /v1/sessions/{id}`。可继续的任务带有 `recovery`，包括来源 `source`、已完成的模型轮数 `rounds`、保存的新增或变动工作文件数 `files`、不完整标记 `partial`。在同一会话提交新消息即可继续。也可以显式提交 `{"session_id":"…","task":"继续","resume_from":"…"}`，使用 `recovery.source` 指定恢复点。已恢复的运行带有 `restored`，事件流提供 `context.restored`。恢复未结束的调用时，缺少工具结果的位置会标为结果未知，运行时不会重放旧调用。

`legacy` 表示从旧版记录找回任务。如果旧版中断后又成功发送过其他消息，请显式指定上次失败的来源。只能使用仍保留的请求、补充要求、附件、摘要和已导出的文件。旧版没有完整的工具结果或外部请求记录，继续前应确认外部操作是否完成。

每个有效会话在服务的 SQLite 中单独记录未完成的任务。每次调用前保存模型给出的工具批次，工具结果及文件变更在同一事务提交。成功时写入正式会话并清理恢复数据。退出或取消不会自动发起新模型请求。定时任务、工作流、受限审阅和无会话请求不进入此流程。CLI 在本机的会话数据库中独立记录未完成的任务。


## 定时任务和收件箱

独立运行的服务每 5 秒检查一次 SQLite。客户端关闭后调度继续。若电脑休眠或服务停机，恢复后每个过期计划只补一次。每次触发使用独立会话，关联项目指令，采用服务的默认模型。同一计划已有任务执行或排队时，新的定时触发会等待。归档所属项目会使计划在下次触发时暂停。单次计划执行后停用。

`POST /v1/schedules` 示例

```json
{"name":"模型动态","task":"整理推理框架的更新，注明来源。","frequency":"weekdays","clock":"09:00","timezone":"Asia/Shanghai","budget":40}
```

- 支持 once（加 day，格式 YYYY-MM-DD）、daily、weekdays（周一至周五）、weekly（加 weekday，周一为 0）。当地夏令时跳过不存在的时刻，重复的时刻只取第一次。
- budget 限制单次主循环的模型轮数，默认 40，最多 300，并服从服务设置的更低上限。它无法限制总费用或子任务的消耗。
- GET 列表包括最近 10 次运行。PUT `/v1/schedules/{id}` 替换配置，enabled 设为 false 可暂停。DELETE 删除计划，历史保留。POST 其下的 `/run` 可立即执行一次。
- GET `/v1/inbox` 查看最多 200 条通知，未读优先。POST `/v1/inbox/{id}/read` 标记已读。桌面提醒需在「账号与连接」或「收件箱」显式开启，客户端未运行时请在下次连接时查看记录。
- 定时任务使用你配置的工具权限。请只给无人值守的服务安装可信且必要的只读扩展。调度会消耗模型额度。

## 容器部署

在仓库的 `agent/` 目录构建服务镜像。使用命名卷保留数据。可将配置文件提供给容器用户，并在镜像名之后添加 `--config /data/agent-cook.json`。也可以复制 `.env.example` 为 `.env`、填入配置，再用下面的 `--env-file` 启动。

```bash
docker build -f Dockerfile.server -t agent-cook-server:local .
docker run --rm --env-file .env -p 127.0.0.1:8000:8000 \
  -v agent-cook-data:/data agent-cook-server:local --sandbox none
```

服务镜像也支持配置 `E2B_API_KEY` 和 `E2B_TEMPLATE` 后传入 `--sandbox e2b`。使用宿主 Docker 作为任务后端时，可用 `./cook docker` 准备任务镜像，再运行 `./cook serve --sandbox docker`。

### 在桌面和终端间续接

桌面应用使用与 CLI 相同的用户工作区。打开或重新聚焦窗口即可看到 CLI 会话。
点击会话标题旁的「复制续接命令」，在任意目录运行 `agent-cook resume <ID>` 可接着做。
`resume --last` 仍按终端当前目录查找，新会话的附件也从该目录选择。

本地服务按版本读取快照，显示已保存的问答及最新文件。早期 CLI 快照没有逐条执行事件，界面会标明来源。
桌面侧的项目指令和服务端事件仅用于该服务。两端同时修改会话时，后写的一方需要刷新后重试。
个人助理的外部材料审阅会话保持隔离。普通 `serve` 不接入本机 CLI 会话。
