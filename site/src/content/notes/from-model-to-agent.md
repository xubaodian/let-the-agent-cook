---
title: 从一次模型调用到 Agent Loop
description: 从调用模型回答一个问题开始，看看 AI 工作流、规划与执行、Agent Loop 分别适合哪些任务。
date: 2026-11-30
readingOrder: 1
topic: Agent 入门
hasDemos: true
---

回答一个资料里就能查到的问题，通常一次模型调用就够了。做报销审批，可以往现有流程里加一个模型节点。遇到「昨天的报表跑不起来，帮我修一下」这种需求，程序在开始前甚至不知道该查什么。把这几类任务放在一起看，最明显的区别是**下一步由谁决定**。

<nav class="toc" aria-label="文章目录">
  <a href="#model-call">模型调用</a>
  <a href="#workflow">AI Workflow</a>
  <a href="#plan-execute">Plan + Execution</a>
  <a href="#agent-loop">Agent Loop</a>
</nav>

<h2 id="model-call">一次模型调用</h2>

调用模型就跟调其他 API 一样，发请求，拿响应。请求里可以放两类消息。**系统提示词**告诉模型要做什么、怎么回答。**用户消息**放这次的问题或材料。

模型生成文字时，会根据已有内容预测下一个 token，再把生成的 token 加进去继续预测。一个 token 可能是一个字、一段词或一个符号。一次 API 请求能生成很多个 token，最后返回一段回答。 [OpenAI 的语言模型介绍](https://openai.com/index/better-language-models/) · [Claude Messages](https://platform.claude.com/docs/en/api/messages)

<div data-learning-demo="model-call">
  <p>对同一个水壶问题换一条系统提示词，看看小学科普和实验记录各会怎么答。</p>
</div>

Chatbot 在这个基础上多了会话历史。问完「为什么会冒白气」，再追问「它和水蒸气有区别吗」，应用需要把上文带上，模型才知道「它」指什么。有的接口接收完整消息列表，有的接口可以引用上一次响应。 [OpenAI 对话状态](https://developers.openai.com/api/docs/guides/conversation-state) · [DeepSeek 多轮对话](https://api-docs.deepseek.com/guides/multi_round_chat/)

<h2 id="workflow">给工作流加一个 AI 节点</h2>

拿报销举例。原来的顺序是员工上传票据、填金额，系统校验后送审批。接入模型时，可以把「填金额」换成「从照片里读金额」。程序拿到读出的字段，照旧判断是去审批还是找人补录。

<div data-learning-demo="workflow">
  <p>试试传统录入、清晰票据和裁切票据。读不到金额的票据会转人工补录。</p>
</div>

这就是 AI Workflow 的常见用法。步骤和分支事先写好，把文字分类、字段提取、摘要这类任务交给模型。节点返回结构化结果，后面的程序继续跑。格式对了也要校验业务规则，例如金额是不是正数、凭证是不是齐全。 [Anthropic《Building effective agents》](https://www.anthropic.com/research/building-effective-agents)

<h2 id="plan-execute">先列计划，再执行</h2>

如果需求是「给家里人排一个周末的亲子展览路线」，每次查的场馆、时间和交通都可能变。可以先让规划器为这次请求列个计划。比如先查开放时间，再算跨馆路程，最后排路线并把信息出处附上。执行到一半发现天文馆闭馆，就把它换成候补场馆，前面查过的两家照样能用。

<div data-learning-demo="plan-execute">
  <p>切换到场馆闭馆，看看原来的计划里哪些步骤能保留，哪些要重排。</p>
</div>

有依赖的复杂任务适合把计划存起来。给步骤加个 ID，记下它要等谁、做到什么算完成，就能看到现在卡在哪里。执行器可以是一段代码、一个已有的工作流，也可以是另一个 Agent。 [LangChain《Plan-and-Execute Agents》](https://www.langchain.com/blog/planning-agents)

<h2 id="agent-loop">Agent Loop 根据结果决定下一步</h2>

回到报表的例子。知道报表跑不起来，还不知道是文件不见了，还是导出的格式变了。模型可以先让工具跑一次。缺文件就列目录，缺列就读表头。它拿到一次结果，再决定要查什么、改什么。

<div data-learning-demo="agent-loop">
  <p>让报表工具分别返回「找不到文件」和「缺少列」，对照模型下一步会用哪个工具。</p>
</div>

Agent Loop 就是把这几件事反复做下去。应用调用模型、执行它请求的工具、把结果发回去，直到任务完成，或者触发退出条件。需要交付文件的任务，还可以要求先验收和提交成果。Agent 可以在循环里写计划，计划中的某一步也可以交给 Agent 去跑。 [OpenAI《Unrolling the Codex agent loop》](https://openai.com/index/unrolling-the-codex-agent-loop/)

| 做法 | 谁决定下一步 | 常见任务 |
| --- | --- | --- |
| 模型调用 | 应用发一次请求，处理返回 | 问答、改写、抽取 |
| AI Workflow | 程序按预设流程走 | 报销、审批、批量处理 |
| Plan + Execution | 规划器为当前任务拆步骤，执行器负责完成 | 要协调多个来源或交付物 |
| Agent Loop | 模型根据工具反馈选下一步，应用执行和验收 | 排查故障、探索资料、反复验证 |

如果想知道模型怎么请求读表头，以及读到的内容如何回到模型，可以接着看[工具调用](../tool-call/)。
