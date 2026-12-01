---
title: 从一次模型调用到 Agent Loop
description: 用一家虚构商店的售后问题，理解 Chatbot、Workflow、Plan-and-Execute 和 Agent 各自多做了哪一步。
date: 2026-12-02
topic: Agent 入门
patternDemo: true
---

顾客问「我拆了包装还能退吗？」给模型一句提示，它能写出一段解释。让它查看订单、核对商品类别的条款，发现信息不够时再补查，应用要做的事就多了。区分这些设计，可以问 **下一步由谁决定？**

<nav class="toc" aria-label="文章目录">
  <a href="#model-call">模型和单次调用</a>
  <a href="#chatbot">Chatbot</a>
  <a href="#workflow">Workflow</a>
  <a href="#plan-execute">Plan-and-Execute</a>
  <a href="#agent-loop">Agent Loop</a>
</nav>

<h2 id="model-call">模型先预测下一个 token</h2>

以 GPT 这类自回归语言模型为例，模型根据已有 token 预测下一个 token 的概率。选出一个 token 后，把它加到序列末尾，再继续预测。Token 可以是一个字、词的一部分或标点，具体怎么切由 tokenizer 决定。训练得到模型参数，使用时的每一次推理则把当前输入交给这些参数计算。 [OpenAI 对 GPT-2 的介绍](https://openai.com/index/better-language-models/)

应用的一次 API 调用可以生成很多 token。「预测下一个 token」是模型生成的一步，「调用一次模型」是应用发出的一次请求。请求可以包含指令、文本资料和用户问题，返回一段文字或符合约定的结构。例如，给模型一段已知退货条款，让它改写成两句话。这种任务的材料和结束条件都明确，一次调用就可以完成。

Claude、GPT 和 DeepSeek 都可以通过接口用于这类任务。接口各有消息格式、模型能力和输出约定。应用选择具体模型之前，可以先确定要给它什么输入，以及拿到输出后要做什么。 [Claude Messages](https://platform.claude.com/docs/en/api/messages) · [OpenAI Responses](https://developers.openai.com/api/reference/resources/responses/) · [DeepSeek 对话接口](https://api-docs.deepseek.com/guides/multi_round_chat/)

<h2 id="chatbot">Chatbot 把前面的对话带进下一次调用</h2>

顾客先问退货期限，接着只说「拆了呢？」后一句少了主语。应用把之前的用户消息和助手回复放进新的模型请求，模型才有机会把「拆了」和这次退货咨询联系起来。DeepSeek 的多轮对话示例先把前一轮回复追加到消息数组，再追加新的用户消息。 [DeepSeek 多轮对话示例](https://api-docs.deepseek.com/guides/multi_round_chat/)

对话历史是模型当前能参考的材料。应用还可以从订单系统取数据、把用户偏好存进数据库，或在续接时读回过去的消息。这些状态都有各自的生命周期。对话框里显示了整段聊天，模型请求到底带了什么，要看应用组装输入的方式。

<h2 id="workflow">Workflow 由程序安排路径</h2>

商店可以把常见售后流程写清楚。先查订单，再根据商品类别选条款，最后用模型把规则解释给顾客。缺少订单号时先问订单号，命中例外类目时转人工。应用可以在其中几个节点调用模型，也可以用普通代码读取系统、判断条件和校验输出。

这类 Workflow 的流程和分支由开发者预先定义。模型可以在节点里生成文本，甚至给出供程序判断的分类。这个结构适合经常重复的任务，工程师可以为每个分支写测试。规则需要更新时，也能找到负责那条规则的节点。 [Anthropic《Building effective agents》](https://www.anthropic.com/research/building-effective-agents)

<h2 id="plan-execute">Plan-and-Execute 先生成一份可执行的计划</h2>

遇到「比较三个渠道的售后规则，给运营一份汇总」时，步骤会因渠道和资料而变。可以先让规划器输出任务清单，例如确定有效条款、提取时间与例外、标出差异。执行器逐项产出结果。如果其中一个渠道只有旧版资料，规划器可以根据已经完成的工作改写剩余计划。

这时计划是可以存储和检查的数据。可以给步骤编号，记录依赖、完成条件和结果，并展示给用户。一个步骤内部仍可以是固定 Workflow，也可以让一个 Agent 搜索、读取和核对资料。计划粒度越大，执行器越需要自己处理细节。 [LangChain《Plan-and-Execute Agents》](https://www.langchain.com/blog/planning-agents)

<h2 id="agent-loop">Agent Loop 让执行结果参与下一步决策</h2>

假设查到订单里有两件不同类别的商品。模型收到结果后，可以分别查询适用条款，也可以先问顾客想退哪一件。工具调用把模型的请求交给运行时处理。运行时负责校验、执行、把结果写回上下文，然后再调用模型。只要还有工作，循环就能继续。 [OpenAI《Unrolling the Codex agent loop》](https://openai.com/index/unrolling-the-codex-agent-loop/) · [Claude Tool Use](https://platform.claude.com/docs/en/agents-and-tools/tool-use/overview) · [DeepSeek Tool Calls](https://api-docs.deepseek.com/guides/tool_calls/)

ReAct 是理解这类循环的一种经典方式。它把推理和行动交替起来，让新观察影响后续行为。一轮模型输出可以请求多个工具，运行时收集结果后再送回模型。有没有明确计划、是否并行，以及什么条件下结束，都由应用设计。 [Yao 等《ReAct》](https://arxiv.org/abs/2210.03629)

选择架构时，先看哪一部分有不确定性。写一句已知政策的摘要，一次调用够用。需要承接追问时加会话状态。处理固定的售后流程时用明确的节点和分支。遇到需要查多个来源、根据结果调整动作的任务，再给模型一个有权限和预算边界的循环。
