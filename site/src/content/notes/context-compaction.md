---
title: 上下文压缩时，Agent 应该记住什么？
description: 长任务为什么需要压缩，下一轮靠哪些证据才能继续，以及 Claude Code、Codex、Pi 和 Agent Cook 的不同取舍。
date: 2026-11-21
topic: Agent Harness
hasDemos: true
sourcePath: agent/src/agent_cook/context/compaction.py
sourceFiles:
  - path: agent/src/agent_cook/context/policy.py
    label: 360,000 输入与 50,000 输出上限
  - path: agent/src/agent_cook/context/budget.py
    label: usage 和增量估算
  - path: agent/src/agent_cook/context/builder.py
    label: 用检查点重组模型请求
  - path: agent/tests/test_context_compaction.py
    label: 压缩、修复和失败的回归验证
---

一份活动报告已经生成 PDF 和网页。Agent 读过数据、改过按钮，又多次打开浏览器。现在还剩移动端检查。为了继续工作，模型得知道刚改过哪里、上一次检查覆盖了什么，以及该打开哪个文件。先前每一次命令的完整输出，价值往往低于这几条足以接续的事实。

<nav class="toc" aria-label="文章目录">
  <a href="#why-compact">为什么要压缩</a>
  <a href="#what-to-keep">怎么保留有用信息</a>
  <a href="#designs">四种实现</a>
  <a href="#agent-cook">Agent Cook 如何实现</a>
</nav>

<h2 id="why-compact">先弄清楚有什么在增长</h2>

一次模型调用的输入可以包含运行指令、用户消息、工具定义、上一次的工具调用和执行结果。在循环里读一个文件、执行一次脚本、检查一次网页，就可能再追加两条以上的消息。用户看起来只发了一个需求，Agent 也可能在内部发出数十次模型请求。留到下一轮的观察越来越多，最终会挤占新输入和后续生成的空间。 [OpenAI 的 Codex 循环说明](https://openai.com/index/unrolling-the-codex-agent-loop/) · [Claude Code 的上下文说明](https://code.claude.com/docs/en/how-claude-code-works#work-with-the-context-window)

<div class="context-layers" aria-label="同一任务的三种状态">
  <div><strong>模型请求</strong><code>指令 · 消息 · 工具结果</code><p>本次推理的输入。压缩在这里替换一段早期历史。</p></div>
  <div><strong>任务工作区</strong><code>out/index.html</code><p>文件的当前版本。下一次可以按路径重读。</p></div>
  <div><strong>会话与运行记录</strong><code>tool.started → tool.finished</code><p>当时做了什么。供查看、回放和排查。</p></div>
</div>

应用可以先减轻增长速度，例如让一次读操作只返回相关行，把完整日志写入工作区，按需读 Skill 的具体做法。到了预算附近，再把一段旧消息换成摘要或由服务端生成的压缩项。这样可以降低输入长度，也要承担一次压缩调用和丢失细节的代价。用时和费用还会受供应商的计价、缓存和请求方式影响。

<h2 id="what-to-keep">好检查点能告诉下一轮怎么开工</h2>

压缩目标是能接续任务。一句「网页已完成」容易让下一轮错过复验。更可执行的记录是「`out/index.html` 已改按钮，桌面截图比按钮改动早，窄屏和改过的按钮都要检查，然后提交最新文件」。它把已经确认的事实、文件位置、版本关系和下一步放到了一起。

- **把目标和约束写准确。** 例如 6 页、使用原材料、保留两位小数。规则会影响下一步，可访问的文件路径、口径和决定过的取舍值得原样留下。
- **用证据区分已完成、已提交和已验证。** 写明何种检查覆盖了哪个版本、哪些故障仍未排除。若清单不全，明确记为待确认。
- **把近期工具调用和结果一起保留。** 运行时的截断点应落在可重建消息序列的位置。复制半个调用轮次容易丢掉关联 ID 或最新观察。
- **让工作区存放可复查的原文。** 详细日志、数据和脚本都可以按路径再读。检查点写下一步需要的线索和来源。

下面的活动报告示例可以试三种输入量。对比等于阈值和超过阈值时的行为，再查看压缩后哪些消息还会出现在下一次请求里。

<div data-learning-demo="compaction">
  <p>示例按 360,000 tokens 的输入预算处理，超过时把较早历史换成检查点，保留原始任务和近期完整工具轮次。</p>
</div>

<h2 id="designs">Claude Code、Codex、Pi 怎么取舍</h2>

| 实现 | 何时压缩 | 下一轮拿到什么 |
| --- | --- | --- |
| Claude Code | 接近自动压缩窗口，也可以运行 `/compact` 并指定重点 | 对话摘要保留用户需求和关键代码片段。可以用 `CLAUDE.md` 里的压缩指令控制重点 |
| Codex | 按模型或配置的 token 阈值自动压缩。开源配置另有轮次结束后的阈值开关，省略或为 0 时该开关关闭 | OpenAI 描述的 Responses 路径调用 `/responses/compact`，用服务返回的替代输入继续，包括可回传的加密压缩项 |
| Pi coding agent | 通常随模型窗口调整，默认预留 16,384 tokens，也支持 `/compact` | 结构化摘要、从保留边界起的逐条消息，默认近期保留目标是 20,000 tokens，还会跟踪读过和修改过的文件 |
| Agent Cook | 下一次预估输入超过固定的 360,000 tokens | 运行指令、原始任务、六段 Markdown 检查点，以及能放进预算的近期完整轮次 |

[Claude Code 文档](https://code.claude.com/docs/en/how-claude-code-works#when-context-fills-up) · [Codex 实现说明](https://openai.com/index/unrolling-the-codex-agent-loop/) · [Codex 配置源码](https://github.com/openai/codex/blob/main/codex-rs/config/src/config_toml.rs) · [Pi 压缩参考](https://docs.pi.dev/latest/compaction)

**选截止点和写摘要是两个独立的决定。** Pi 从近期 token 预算反推保留边界，并把摘要和保留起点存成会话条目。Claude Code 让用户指定压缩关注点，适合从一段广泛探索切换到正在做的修改。Codex 的 Responses 压缩项由服务生成，应用可以原样把它带回去。Agent Cook 用明文 Markdown，便于检查进度和定位路径，也要自己约束摘要质量并处理格式失败。

正常完成任务和达到压缩阈值也各有条件。开源 Codex 的轮次结束压缩阈值需要单独启用。会话继续时，上一轮留下的旧读取结果可能还在模型输入里，但那份结果代表当时的磁盘状态。后来如果改了文件，按路径读取当前版本仍有必要。 [Codex 配置参考](https://learn.chatgpt.com/docs/config-file/config-reference)

<h2 id="agent-cook">Agent Cook 如何计算预算、压缩和接续</h2>

1. **先预算下一次请求。** 首次用消息和工具定义序列化后的 UTF-8 字节数估算 token。相同消息前缀有可用的模型 `prompt_tokens` 时，从上次的实际输入量加上新增部分估算。前缀变化后重新估算。这个估算用于提前触发，供应商负责最终计量。
2. **选择较早的完整轮次。** 超过 360,000 时，尽量留下最近两轮模型响应和配对的工具结果。为了让检查点与剩余消息一起放得下，必要时扩大覆盖范围。每次模型调用的输出上限单独设为 50,000 tokens。
3. **单独调用模型写检查点。** 输入包含原始任务、已有检查点、待替换的历史，以及可获取的工作区文件和提交路径。结果要按六段 Markdown 标题组织，默认上限为 1,600 个估算 tokens。
4. **校验后再替换。** 检查标题、输出状态和新请求长度，再用运行指令、原始任务、检查点和保留的近期消息重组请求。摘要格式或长度不合格时尝试修复，仍无法接续会记录失败并说明原因。完整会话消息与工作区文件仍可用于回看。

真实的梗科普会话跑过查资料、PPT、海报、网页和视频。**开始做视频时，首个模型请求带有前四个阶段的 191 条工具结果**。整段记录的峰值输入是 **224,440 tokens**，没有触发 `context.compacted`。这正好可以和上面的模拟对照：在阈值内，旧工具消息随着会话继续。下一次请求预计超预算时，才会替换早期历史。 [查看视频阶段的真实回放](../../cases/nigerundayo/?step=video#replay)

做压缩回归时，可以用一个足够长的工具结果触发预算检查，然后验证三个可观测结果：日志中出现 `context.compacted`，模型拿到重组后的输入，且后续能依据真实工作区路径继续。下方的回归测试还覆盖了摘要无法通过校验时的处理。
