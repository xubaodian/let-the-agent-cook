---
title: 工具调用（Tool Calling）
description: 工具是什么，模型返回什么，代码在哪里跑。把一次工具调用从定义到结果走一遍。
date: 2026-12-01
readingOrder: 2
topic: Agent Harness
hasDemos: true
sourcePath: agent/src/agent_cook/core/loop.py
sourceFiles:
  - path: agent/src/agent_cook/tools/registry.py
    label: 工具注册表和参数校验
  - path: agent/src/agent_cook/sandbox/interface.py
    label: 沙箱提供的执行接口
---

应用可以给模型一组工具，让它查数据、读文件或操作浏览器。模型返回想用的工具和参数，应用执行，再把结果发回模型。这个过程就是 **工具调用（Tool Calling）**。

<nav class="toc" aria-label="文章目录">
  <a href="#register">工具是什么</a>
  <a href="#model-response">模型返回什么</a>
  <a href="#dispatch">谁来执行</a>
  <a href="#observation">结果怎么回去</a>
  <a href="#example">查书示例</a>
  <a href="#mcp">接入 MCP</a>
  <a href="#agent-cook">看一次真实调用</a>
</nav>

<h2 id="register">工具是什么</h2>

用函数作为工具时，需要准备两样东西。

- **给模型看的工具定义**。包含工具名、用途和参数。参数通常用 JSON Schema 描述，说明哪些字段必填、各是什么类型。应用发起模型请求时把可用的定义放进 `tools`。
- **负责执行的函数**。应用用工具名把它注册到代码里，实际完成读取、查询或写入。比如一个读取文件的工具，定义里有 `path`，代码里有读文件的函数。

工具描述写清何时用、参数从哪里来、会返回什么。像路径权限和输入大小这样的检查，放在执行代码里。 [Anthropic《Writing effective tools for AI agents》](https://www.anthropic.com/research/writing-tools-for-agents)

<h2 id="model-response">模型返回什么</h2>

模型可以直接回答，也可以返回一条或多条调用请求。每条请求通常有工具名、参数和调用 ID。工具名用来找到函数，参数传给函数，ID 用来把结果和这一次调用对上。即使两条请求调用同一个工具，ID 也各不相同。

例如在 OpenAI Responses 里，应用从响应中取出 `function_call`，解析 `arguments` 后再执行。这个时候拿到的是模型选的参数，工具结果要等应用跑完才有。 [OpenAI Function Calling](https://developers.openai.com/api/docs/guides/function-calling)

<h2 id="dispatch">谁来执行</h2>

对于应用自己提供的工具，**执行的是应用的代码**。常见做法是建一个工具注册表，按名称找到对应的函数。运行时先检查这个工具能不能用，再解析 JSON 参数、按 schema 校验，通过后才调用处理函数（handler）。

走到这里才真正碰到文件、浏览器或外部服务。像运行命令、访问工作区这类操作，可以交给沙箱。校验 `path` 是字符串之后，还要检查它实际指向哪里。参数格式和访问权限是两次不同的检查，报错时也该告诉模型是哪一步失败了。

<h2 id="observation">工具结果怎么回到模型</h2>

应用会用原来的调用 ID 带回执行结果，再发起一次模型请求。结果可能是一段文本、一份数据，也可能是「文件不存在」或「参数类型错误」。不同 API 的包装不一样，都是靠 ID 配对。

这也解释了 ReAct 里的 **Observation（观察）**。Action 是 Agent 对环境发起的操作，Observation 是操作后从环境拿到的反馈。在工具调用里，Observation 可以直接来自工具结果，也可以是应用整理过的退出状态、错误和日志路径。下一轮模型根据这些信息决定要补查、修参数，还是已经可以回答。 [ReAct 论文](https://arxiv.org/abs/2210.03629)

<h2 id="example">这本书现在能借到吗？</h2>

假设有人问「《三体》现在能借到吗？」模型需要查当前馆藏。应用提供一个按书名查询的工具。模型把「三体」作为参数，应用查到结果后交回去，模型再给读者一个回答。

<div data-learning-demo="tool-call">
  <p>样例馆藏可以切换为有书可借、全部借出或未收录。应用把查询结果用原来的调用 ID 送回模型。</p>
</div>

先点「查询馆藏」，直接看回答。再回到「请求查书」和「回答读者」，展开「查看 JSON」，可以看到模型送出的书名、应用回传的可借数量，以及两条消息里相同的 `call_id`。已经借完和馆藏没收录都可以返回有效结果，模型根据它们给出不同回答。这个例子借鉴了 OpenAI 用日常问题演示工具调用的方式。 [OpenAI Function Calling](https://developers.openai.com/api/docs/guides/function-calling)

### 不同 API 怎么写这两条消息

| API | 模型返回 | 应用回传 |
| --- | --- | --- |
| OpenAI Responses | `function_call`，带 `call_id` | `function_call_output`，带同一个 `call_id` |
| Claude Messages | `tool_use`，带 `id` | `tool_result`，用 `tool_use_id` 指回调用 |
| DeepSeek 对话接口 | 助手消息里的 `tool_calls` | `role: "tool"` 的消息，带 `tool_call_id` |

[OpenAI 示例](https://developers.openai.com/api/docs/guides/function-calling) · [Claude 示例](https://platform.claude.com/docs/en/agents-and-tools/tool-use/handle-tool-calls) · [DeepSeek 示例](https://api-docs.deepseek.com/guides/tool_calls/)

<h2 id="mcp">MCP 接在哪一层</h2>

同一个 Agent 可以调用本地函数，也可以用 MCP 接外部服务。应用用 MCP 的 `tools/list` 发现工具，将工具定义交给模型。模型返回调用后，应用用 `tools/call` 请求 MCP 服务，再把结果按模型 API 的格式回传。 [MCP 工具规范](https://modelcontextprotocol.io/specification/2025-11-25/server/tools)

以刚才的查书为例，馆藏信息也可以来自图书馆的服务。工具的实现换成请求这个服务，模型仍然按工具定义传书名，再根据返回结果回答。

保留在会话里的工具结果会占用下一次请求的输入。任务很长时，可以接着看[上下文为什么需要压缩](../context-compaction/#why-compact)。

<h2 id="agent-cook">Agent Cook 里的一次真实调用</h2>

做梗科普网页时，模型请求 `playwright` 打开 `site/index.html?fast=1&probe=1`。Agent Cook 的工具注册表把参数交给浏览器工具。后者要求 `path` 是工作区里的文件，带查询参数的路径被拒绝。这个错误带着原来的调用 ID 回到模型。后来 Agent 把测试选项写进独立 HTML，重新跑过网页的两个分支。

进入网页阶段，选「文件路径报错，改用测试页」。第 10 轮可以查看模型请求、`playwright` 的实际参数，以及工具返回的错误。接着看后几轮，就能对照它怎么改。 [看网页阶段的调用](../../cases/nigerundayo/?step=site#calls)
