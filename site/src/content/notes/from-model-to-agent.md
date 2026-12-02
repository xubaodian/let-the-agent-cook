---
title: 从一次模型调用到 Agent Loop
description: 从调用模型回答一个问题开始，看看 AI 工作流、规划与执行、Agent Loop 分别适合哪些任务。
date: 2026-11-30
readingOrder: 1
topic: Agent 入门
hasDemos: true
---

回答一个资料里就能查到的问题，通常一次模型调用就够了。一批商品说明要翻译和审校，可以交给预先设计好的工作流。遇到「昨天的报表跑不起来，帮我修一下」这种需求，程序在开始前甚至不知道该查什么。把这几类任务放在一起看，最明显的区别是**下一步由谁决定**。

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

<h2 id="workflow">AI Workflow 按预设流程处理任务</h2>

假设一个电商团队每天都要把新的英文商品说明翻成印尼语。开发者可以把原来靠人工重复操作的过程写成工作流。第一步提取原文中的商品事实，第二步按术语表翻译，第三步审校译文。审校通过就保存草稿，发现数值或术语不一致就转人工。

<div data-learning-demo="workflow">
  <p>提取、翻译和审校都是模型节点。审校通过时保存草稿，发现译文改了商品数值时交给人工校对。</p>
</div>

这三个节点都可以调用模型。开发者事先定义流程和分支，程序按节点的结果决定走哪条路。比如第二个模型把电源线的 1.5 米误译成 15 米，第三个模型指出差异，程序照已有规则把译稿交给校对员。这样的流程适合反复处理同一类任务。这个例子参考了 Anthropic 的文案生成与翻译串联方式。 [Anthropic《Building effective agents》](https://www.anthropic.com/research/building-effective-agents)

<h2 id="plan-execute">Plan + Execution 为本次目标生成计划</h2>

假设要给一个文档站加搜索。「能按标题找到文档」和「能搜到正文并跳到命中的段落」是两个不同的目标。前一个只需要标题和链接。后一个要了解正文在构建产物里长什么样，还要有段落索引、结果摘要和跳转地址。规划器先看目标和项目现状，再为这次交付列出任务、依赖和验收条件。执行器按这份计划推进。

<div data-learning-demo="plan-execute">
  <p>比较标题搜索和正文搜索的计划。正文场景中，执行器发现缺少段落锚点，规划器会补上一个上游任务，再继续建索引。</p>
</div>

执行中发现部分页面缺少段落锚点时，可以保留已经完成的文档盘点，在建索引之前补一个生成锚点的步骤。计划是运行时生成的任务清单，执行器也可以把清单中的一步交给已有 Workflow。这个示例借用了先理解代码和形成计划、再执行的方式，以及根据执行结果重排任务的做法。 [Claude Code 的计划与迁移示例](https://code.claude.com/docs/en/claude-code-on-the-web) · [LangChain《Plan-and-Execute Agents》](https://www.langchain.com/blog/planning-agents)

<h2 id="agent-loop">Agent Loop 根据结果决定下一步</h2>

回到报表的例子。知道报表跑不起来，还不知道是文件不见了，还是导出的格式变了。模型可以先让工具跑一次。缺文件就列目录，缺列就读表头。它拿到一次结果，再决定要查什么、改什么。

<div data-learning-demo="agent-loop">
  <p>让报表工具分别返回「找不到文件」和「缺少列」，对照模型下一步会用哪个工具。</p>
</div>

Agent Loop 就是把这几件事反复做下去。应用调用模型、执行它请求的工具、把结果发回去，直到任务完成，或者触发退出条件。需要交付文件的任务，还可以要求先验收和提交成果。Agent 可以在循环里写计划，计划中的某一步也可以交给 Agent 去跑。 [OpenAI《Unrolling the Codex agent loop》](https://openai.com/index/unrolling-the-codex-agent-loop/)

| 做法 | 谁决定下一步 | 常见任务 |
| --- | --- | --- |
| 模型调用 | 应用发一次请求，处理返回 | 问答、改写、抽取 |
| AI Workflow | 开发者预设步骤和分支，程序按节点结果流转 | 批量翻译、内容审校 |
| Plan + Execution | 规划器为当前目标生成任务和依赖 | 跨多个组件的功能开发、项目迁移 |
| Agent Loop | 模型根据工具反馈选下一步，应用执行和验收 | 排查故障、探索资料、反复验证 |

如果想知道模型怎么请求读表头，以及读到的内容如何回到模型，可以接着看[工具调用](../tool-call/)。
