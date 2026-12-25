# Agent Cook Python SDK

Python 3.11 及以上版本可通过 GitHub Release 下载独立的 wheel。安装后只需 httpx，无需安装完整的桌面端。使用你自己运行的 Agent Cook 服务地址和服务令牌。服务端先完成应用授权，SDK 不需要任何第三方令牌。

```bash
python -m pip install ./agent_cook_sdk-0.1.0.dev11-py3-none-any.whl
```

```python
import os
from agent_cook_sdk import AgentCook

with AgentCook(os.environ["AGENT_COOK_URL"], os.environ["AGENT_COOK_SERVER_TOKEN"]) as cook:
    sources = cook.connectors()
    print(list(sources))
    if "github" in sources:
        print(cook.read("github", "review_requested", limit=5))
    print(cook.models())
    print(cook.usage())
```

服务地址使用 HTTPS 或回环地址，省略末尾的 `/v1`。桌面内部服务使用临时令牌，无需提取。单独运行服务时参考 [部署说明](../../deploy/README.md)。下列示例将新建会话并发起一次模型任务，消耗所选服务额度。

```python
with AgentCook(os.environ["AGENT_COOK_URL"], os.environ["AGENT_COOK_SERVER_TOKEN"]) as cook:
    session = cook.session("今日计划")
    job = cook.submit("查看未来一周的 Google 日程，列出会议冲突。", session_id=session)
    print(cook.run(job["run_id"]))
```

`read` 只读，默认返回 8 条，最多 20 条。可用来源以 `connectors()` 的结果为准。Gmail 支持查询表达式，日历读取未来 7 天，GitHub 查询未读通知或所选仓库的开放 Issue 和 PR。Drive 只读取文件元数据，Tasks 读取默认清单中的待办。Cloudflare 返回发布连接状态。公开发布与收录作品仍需在客户端确认。

可传入 `cook.usage(session_id=session, since="2026-12-01T00:00:00+08:00")`。结果按模型、渠道和接口分组。生图记录的 `api` 为 `images`，`calls` 表示生成张数。统计对话时应排除这组数据。缓存命中率为所有分组的 `cached` 之和除以 `cacheInput` 之和，分母为零时没有可用比率。未提供的计数为 `None`。当部分调用缺少总量时，`partial` 记录它们已知的输入或输出，可与完整调用的 `total` 相加得到下限。通过 `totalCalls`、`cacheCalls` 与 `calls` 比较上报覆盖率。

从 0.1.0.dev11 起，可以在 `submit` 中传 `image_model`，值取自 `cook.models()["image"]["available"]`。若希望单次任务禁用生图，改传 `disable_image=True`。两项参数互斥，均省略时使用服务默认配置。
