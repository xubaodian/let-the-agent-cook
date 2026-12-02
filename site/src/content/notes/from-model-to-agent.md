---
title: 从一次模型调用到 Agent Loop
description: 从一条系统提示词开始，走过 AI 工作流、规划与执行，再看一个 Agent 怎样根据工具反馈不断行动。
date: 2026-12-02
topic: Agent 入门
hasDemos: true
---

模型能解释白雾从哪儿来，财务系统能借它从照片里认出金额，报表遇到故障时，Agent 还能自己找原因。这些应用都在调用模型，差别在于它们把多少**决定下一步**的权力交给了模型。下面用四个例子看看这个变化。

<nav class="toc" aria-label="文章目录">
  <a href="#model-call">模型调用</a>
  <a href="#workflow">AI Workflow</a>
  <a href="#plan-execute">Plan + Execution</a>
  <a href="#agent-loop">Agent Loop</a>
</nav>

<h2 id="model-call">模型调用带上指令和问题</h2>

以 GPT、Claude 和 DeepSeek 这类语言模型为例，模型生成文本时会根据已有内容预测下一个 token，再把生成的 token 加进输入继续预测。Token 可能是一段字词、一个符号或词的一部分。一次 API 请求可以生成许多 token，应用通常拿到的是一段可用的回答。

最早从这类接口做应用时，常见写法是传入**系统提示词**和**用户消息**。前者交代任务和表达方式，后者提供要处理的问题或材料。试着给同一个问题换一条系统提示词，再看模型返回。 [OpenAI 模型原理介绍](https://openai.com/index/better-language-models/) · [Claude Messages](https://platform.claude.com/docs/en/api/messages) · [DeepSeek 对话接口](https://api-docs.deepseek.com/guides/multi_round_chat/)

<div data-learning-demo="model-call">
  <p>示例把「水壶嘴为什么会冒白气」分别交给小学科普和实验记录两种系统提示词。一次请求返回对应的文本。</p>
</div>

应用可以接收输出并结束，也可以把这一步做成聊天。下一次收到「那白雾和水蒸气有什么区别？」时，Chatbot 会把前一轮问答和新问题一并交给模型，或者通过接口引用上一轮响应。这给简单问答加上了连续性，每次用户发消息，应用仍按设定方式调用模型。 [OpenAI 对话状态](https://developers.openai.com/api/docs/guides/conversation-state) · [DeepSeek 多轮示例](https://api-docs.deepseek.com/guides/multi_round_chat/)

<h2 id="workflow">AI Workflow 给已有流程加上模型节点</h2>

报销系统早就可以做到提交、校验、审批。原来的金额由员工填写。接入模型后，可以把一张车票交给模型提取金额与类别，再把结构化字段交给原有程序。字段缺失就转人工，合法金额就进入审批。这两条分支依旧由代码控制。

<div data-learning-demo="workflow">
  <p>报销流程从提交开始，经字段读取与程序校验。照片缺少金额时，走人工补录分支。</p>
</div>

传统流程常能保留大部分。先把难以用规则覆盖的识别、归类或摘要做成 AI 节点，在节点边界约定输入和输出。结构合法只代表程序能读取，比如「86」确实是数字。金额是否来自票面、是否满足财务规则，还需要节点的证据和业务校验。对于任务路径稳定、处理量大的场景，这样可以把重试、人工复核和运行日志落到具体节点。 [Anthropic《Building effective agents》](https://www.anthropic.com/research/building-effective-agents)

<h2 id="plan-execute">Plan + Execution 先针对任务列出计划</h2>

「做一份周末亲子展览路线」的步骤依赖城市、日期和候选场馆。与其预先写好每一步查什么，应用可以先让规划器产出一份**本次任务的计划**，写明要查哪些来源、哪些步骤依赖前一步、怎样验收。执行器拿到计划后执行。如遇到场馆闭馆，保留已经核实的内容，只替换受影响的步骤。

<div data-learning-demo="plan-execute">
  <p>规划器先确定「核对开放时段 → 验证路线 → 交付」。闭馆公告会让规划器为受影响的步骤增加备选馆。</p>
</div>

计划可以用 JSON 表达，包括步骤 ID、依赖、状态和验收条件。它让用户能看到工作范围，也给执行器一个可以检查的目标。执行器可以是函数、固定 Workflow，也可以是另一个 Agent。需要几次查证就能回答的问题，通常用不上完整的计划。得提前协调多个来源和交付物时，显式计划更容易调整。 [LangChain《Plan-and-Execute Agents》](https://www.langchain.com/blog/planning-agents)

<h2 id="agent-loop">Agent Loop 每次行动后重新看现场</h2>

用户只说「让昨天的报表重新跑起来」，应用还不知道报错会是什么。它先把任务和可用工具放进请求。模型请求运行报表，运行时把执行结果送回去。如果文件缺失，模型可以先列目录。如果列名变了，它可以读表头、查导出说明。下一步来自刚刚收到的证据。

<div data-learning-demo="agent-loop">
  <p>运行报表后，缺文件和缺字段会返回不同的结果。模型收到反馈，再选合适的检查工具，然后重跑并验收。</p>
</div>

这样的运行时会反复执行**组装输入 → 调用模型 → 校验并运行工具 → 回写结果**，直到满足结束条件。实际系统通常还会检查权限、预算和交付要求。模型可以在循环里写计划，计划也可以把整个步骤委托给一个 Loop。二者关注的粒度不同，前者安排大块工作，后者根据每次行动的反馈决定下一步。 [OpenAI《Unrolling the Codex agent loop》](https://openai.com/index/unrolling-the-codex-agent-loop/) · [ReAct 论文](https://arxiv.org/abs/2210.03629)

| 方式 | 下一步主要由谁决定 | 适合的场景 |
| --- | --- | --- |
| 模型调用 | 应用发请求、处理返回 | 问答、改写、抽取 |
| AI Workflow | 程序按预设节点和分支调度 | 重复执行，流程清楚 |
| Plan + Execution | 规划器安排本次任务，执行器按计划产出 | 有依赖、要协调多个交付物 |
| Agent Loop | 模型根据每轮观察选择行动，运行时管执行与验收 | 执行前不知道会遇到什么，得边做边查 |

在复杂任务里，四种做法经常同时出现。例如，一项修复任务由 Loop 推进，校验文件的步骤用固定 Workflow，解释故障的一段话用一次模型调用即可。接下来可以拆开看[工具是怎么接进模型请求的](../tool-call/)。
