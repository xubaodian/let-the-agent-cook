---
title: Agent 的上下文怎么压缩
description: 模型快装不下旧消息时，哪些内容要保留，哪些可以放到文件里，需要时再读。
date: 2026-12-02
readingOrder: 3
topic: Agent Harness
hasDemos: true
sourcePath: agent/src/agent_cook/context/compaction.py
sourceFiles:
  - path: agent/src/agent_cook/context/policy.py
    label: 360,000 输入与 50,000 输出上限
  - path: agent/src/agent_cook/context/budget.py
    label: 用模型 usage 估算下次请求
  - path: agent/src/agent_cook/context/builder.py
    label: 用检查点重组模型请求
  - path: agent/tests/test_context_compaction.py
    label: 压缩、修复和失败的测试
---

让 Agent 改一个网页，往往要先读文件，再改代码、开浏览器、看报错。你只发了一句需求，程序可能已经把几十条工具结果送给模型。每次请求能带多少内容有上限。什么时候该缩短历史，缩短之后又靠什么继续做？

<nav class="toc" aria-label="文章目录">
  <a href="#why-compact">为什么要压缩</a>
  <a href="#what-to-keep">应该留下什么</a>
  <a href="#designs">几种做法</a>
  <a href="#agent-cook">Agent Cook 的实现</a>
</nav>

<h2 id="why-compact">为什么要压缩</h2>

模型每次调用收到的输入是有限的。除了用户的问题，还要放系统指令、工具定义、对话历史，以及工具查回来的资料。一个工作了几十轮的 Agent，追加的内容可能是一整份网页、几次命令的日志或大量重复的表格行。上下文快满时，应用可以先缩短旧消息，再腾出空间给新的输入和结果。 [Codex 的循环与压缩说明](https://openai.com/index/unrolling-the-codex-agent-loop/) · [Claude Code 的上下文说明](https://code.claude.com/docs/en/how-claude-code-works#when-context-fills-up)

<div class="context-layers" aria-label="一次任务里的三种记录">
  <div><strong>模型请求</strong><code>指令 · 消息 · 工具结果</code><p>模型这一次能看到的内容。</p></div>
  <div><strong>工作区</strong><code>out/index.html</code><p>脚本和文件的当前版本。</p></div>
  <div><strong>运行记录</strong><code>tool.started → tool.finished</code><p>每一步当时执行的操作和结果。</p></div>
</div>

压缩改的是下一次模型请求里的历史。文件还可以按路径再读，运行记录也可以继续用来回放。有时不用等到压缩。Manus 的工程文章里有个例子，把大段原文留在文件里，上下文只保留恢复它需要的信息。对长网页和大日志来说，保留路径再按需读，比把整段内容反复放进每次请求更省输入。 [Manus《Context Engineering for AI Agents》](https://manus.im/blog/Context-Engineering-for-AI-Agents-Lessons-from-Building-Manus)

<h2 id="what-to-keep">应该留下什么</h2>

假设一份活动报告已经做完桌面端检查，后来又改了报名按钮。摘要只写「网页已验证」，下一轮很可能以为可以直接交付。一句能继续干活的记录是「`out/index.html` 改过按钮。桌面截图在修改之前拍的，窄屏和新按钮都要再测。」

压缩时，最值得留的是会影响下一步的信息。

- **目标和要求**。比如要交 6 页、数据用原材料、金额保留两位小数。
- **文件和进度**。写清产物在哪个路径，最后一次改了什么，哪次检查对应哪个版本。
- **没做完的事**。明确下一步要测什么或补什么，遇到证据不足也直接记下来。
- **最近的工具消息**。把工具请求和对应的结果一起留下。否则看到了错误，也可能不知道是哪次操作出的错。

假设当前输入有 88,000 tokens，下一份工具结果又增加了 13,000 tokens，而可用输入预算是 96,000。应用可以先把较早的记录换成短检查点，再决定哪些近期消息能原样带上。

<h2 id="designs">Claude Code、Codex、Pi 的几种做法</h2>

| 实现 | 怎么触发 | 下一次请求用什么 |
| --- | --- | --- |
| Claude Code | 接近自动压缩窗口。也可以执行 `/compact` 并告诉它重点保留什么 | 对话摘要保留用户要求和关键代码。长期规则可以放在 `CLAUDE.md`，也能在那里写压缩指令 |
| Codex | 按模型和配置的 token 阈值触发。源码另有可选的回合结束压缩阈值 | OpenAI 介绍的 Responses 路径调用 `/responses/compact`，把返回的压缩内容放进后续请求，其中可以包含加密压缩项 |
| Pi coding agent | 随模型上下文窗口计算，默认预留 16,384 tokens。也可以手动执行 `/compact` | 结构化摘要加近期原始消息，近期保留目标默认 20,000 tokens，同时记录读过和改过的文件 |

[Claude Code 文档](https://code.claude.com/docs/en/how-claude-code-works#when-context-fills-up) · [Codex 实现说明](https://openai.com/index/unrolling-the-codex-agent-loop/) · [Codex 配置源码](https://github.com/openai/codex/blob/main/codex-rs/config/src/config_toml.rs) · [Pi 压缩参考](https://docs.pi.dev/latest/compaction)

可以把两个选择分开看。截断点决定多少旧消息仍按原样发送，替代内容决定这些历史怎么保存、能否直接读出来。

完成一次任务也会触发压缩吗？以开源 Codex 为例，回合结束的阈值要单独启用，没配时仍按常规阈值处理。所以工具刚读过的内容可能还在上下文里。又读了一遍，可能是因为文件改过了，或者上次只抓了部分内容。 [Codex 配置源码](https://github.com/openai/codex/blob/main/codex-rs/config/src/config_toml.rs)

<h2 id="agent-cook">用 Agent Cook 的检查点举例</h2>

1. **估算下一次输入量。** 首次按序列化后的消息和工具定义大小估算。有上一次的 `prompt_tokens`，而且已有消息没变，就在实际用量上加新增部分的估算。正常模型调用另有 **50,000 tokens** 的输出上限。
2. **找截断点。** 输入超过 **360,000 tokens** 时，尝试保留最近两轮的模型响应和对应工具结果。如果加上检查点还是放不下，就多压缩几轮。
3. **请模型写检查点。** 单独调用一次模型，提供任务、已有检查点、选中的旧消息和能查到的工作区文件、提交路径。默认用六个固定小节，预算是 1,600 个估算 tokens。
4. **通过检查后再继续。** 检查摘要格式、新输入长度和模型返回状态。通过后再用系统指令、首条用户消息、检查点和近期消息重组请求。格式或长度有问题会尝试修复，失败会留下原因。

下面用一份活动报告试一下 Agent Cook 的固定阈值。把估算输入切换到 360,000 以上，再查看检查点里保留了哪些文件、进度和待验收的内容。

<div id="compaction-demo" data-learning-demo="compaction">
  <p>超过 Agent Cook 的输入预算时，较早的消息换成一份检查点。首条用户消息和能放下的近期工具消息继续带入下一次请求。</p>
</div>

实际的梗科普会话里，开始做视频时，模型的第一条请求里带了前四个阶段的 **191 条工具结果**。那次输入峰值是 **224,440 tokens**，没有触发压缩。打开视频阶段第一轮的模型请求，可以看见这些消息是怎么组成输入的。 [看视频阶段的调用](../../cases/nigerundayo/?step=video#calls)

源码里的回归测试会构造超预算的工具结果，检查是否产生 `context.compacted`、下一次请求是否用上检查点，以及压缩失败时有没有报出原因。
