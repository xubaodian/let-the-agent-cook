---
title: 模型发出 Tool Call 之后，谁在执行？
description: 从 schema 和调用 ID 到文件、浏览器与外部服务，拆开一次真实执行，以及它怎样变成 ReAct 的观察。
date: 2026-11-22
topic: Agent Harness
hasDemos: true
sourcePath: agent/src/agent_cook/core/loop.py
sourceFiles:
  - path: agent/src/agent_cook/tools/registry.py
    label: 工具注册与参数校验
  - path: agent/src/agent_cook/sandbox/interface.py
    label: 框定执行环境的接口
---

问「可以发布吗？」时，模型需要知道当前代码的构建和测试状态。给它一个可读取检查报告的工具，背后就多了一条从模型到现场、再从现场回到模型的链路。工具定义、运行时绑定和执行环境分别承担这条链路的一段。

<nav class="toc" aria-label="文章目录">
  <a href="#register">注册工具</a>
  <a href="#dispatch">分发与执行</a>
  <a href="#observation">回写 Observation</a>
  <a href="#mcp">接入 MCP</a>
</nav>

<h2 id="register">定义能力，再绑定实际处理函数</h2>

给模型的 schema 告诉它工具名、何时使用，以及参数的类型和形状。应用内部还要把这个名字绑定到一个 handler。比如 `read_release_status` 声明必填的字符串 `path`，对应的 handler 从当前任务有权访问的工作区读取报告。用工具定义把意图对齐，用代码和权限把范围限制住。

请求可以按任务给出可用工具列表。模型完成一次推理后返回文字或结构化调用，调用通常包括名称、参数和 ID。供应商规定了封装形式，同一个工具可以由适配器投射到不同 API。图里选一组参数，先看模型消息，再执行它。 [OpenAI Function Calling](https://developers.openai.com/api/docs/guides/function-calling)

<div data-learning-demo="tool-call">
  <p>模型用 call_release_01 请求读取 release.json。运行时校验参数，读取样例报告，使用同一 ID 回传检查状态或错误。</p>
</div>

<h2 id="dispatch">让运行时负责校验、分发和权限</h2>

在 Agent Cook 中，注册表检查当前运行允许的工具、参数能否解析成 JSON、以及解析后是否通过 JSON Schema。随后 handler 才能拿到工作区或服务接口。已注册的名字可能在本次运行不可用，字符串路径也可能指向缺失文件。这是两个不同的失败位置，错误应能告诉模型下一步该改参数还是补数据。

| 执行位置 | Handler 实际做什么 | 权限由谁控制 |
| --- | --- | --- |
| 任务工作区 | 读取报告，或将结果写入产物目录 | 运行时给任务的工作区与文件权限 |
| 命令或浏览器 | 在执行环境跑脚本、打开页面、收集结果 | Sandbox 的文件、进程和网络边界 |
| 外部服务 | 通过 API 或 MCP 查询数据或调用业务操作 | 应用侧凭据、调用范围和服务侧鉴权 |

一个安全的工具接口会在运行时检查目标作用域、输入大小和超时等条件。类型约束可以保证 `path` 是字符串，真正解析路径并限制它落在任务工作区，要在 handler 或 Sandbox 完成。工具返回的正文同样是外部数据，例如网页里的一段指令仍只是网页内容。

<h2 id="observation">Observation 是行动之后拿到的证据</h2>

在 ReAct 的循环中，Action 作用于环境，环境返回 Observation，之后的行动再根据新观察调整。放进工具调用的工程实现里，**工具反馈通常是 Observation 的来源**。运行时可以把原始反馈规范成几项字段，也可以把长日志留到文件，回传退出状态、关键错误和路径。模型根据这些信息判断下一步，判断过程和观察本身各有位置。 [ReAct 论文](https://arxiv.org/abs/2210.03629)

例如，收到 `INVALID_ARGUMENT` 时，可以直接修正参数。收到 `NOT_FOUND` 时，先查目录或生成缺失的报告。即使报告读到了，`smoke: pending` 也只能说明还有测试待跑。**调用成功与任务通过需要各自验证。**

### 并行请求如何接回各自结果

模型一次可以请求多个工具。同名调用可能查不同文件或条件，运行时用调用 ID 配对。获得足够的反馈后再请求下一轮模型。如果保留这组消息供后续请求，就要同时保留调用与对应的工具结果。下面是三种接口的典型关联字段。

| API | 模型发出 | 应用回传 |
| --- | --- | --- |
| OpenAI Responses | `function_call`，有 `call_id` | `function_call_output`，填入同一 `call_id` |
| Claude Messages | `tool_use`，有 `id` | 用户消息里的 `tool_result`，以 `tool_use_id` 指回调用 |
| DeepSeek 对话接口 | 助手消息里的 `tool_calls` | `role: "tool"`，以 `tool_call_id` 指回调用 |

[OpenAI 示例](https://developers.openai.com/api/docs/guides/function-calling) · [Claude 示例](https://platform.claude.com/docs/en/agents-and-tools/tool-use/handle-tool-calls) · [DeepSeek 示例](https://api-docs.deepseek.com/guides/tool_calls/)

当模型提供多条有效调用时，Agent Cook 逐条分发，在会话中为每条调用写回结果，包括出错的结果。真实案例里，浏览器工具拒绝了带查询参数的工作区路径。Agent 随后改为生成独立的测试页面，在页面内设置测试选项，再验证两条剧情分支。 [查看网页阶段的工具反馈](../../cases/nigerundayo/?step=site#replay)

<h2 id="mcp">MCP 给运行时接上外部工具</h2>

运行时可以调用本地函数，也可以通过 MCP 客户端发现服务上的工具。在 MCP 里，客户端用 `tools/list` 获取名称、描述和输入 schema，用 `tools/call` 发起执行。Agent 可以把发现的能力映射进模型可见的工具列表，模型的调用经过注册表后交给 MCP 客户端。执行结果最终还是用模型侧的调用 ID 写回。 [MCP 工具规范](https://modelcontextprotocol.io/specification/2025-11-25/server/tools)

本地函数和外部服务可以只替换 handler 这一层，例如把发布报告的来源从工作区改为部署服务，同时保留「查询 → 观察 → 决策」的循环。接口变更时，schema、错误和权限要一起更新，模型才能根据新环境采取有效行动。
