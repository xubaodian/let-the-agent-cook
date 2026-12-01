---
title: 用 Agent Cook 做完一次梗科普
description: 从一句查梗问题到 PPT、海报、可玩的网页和字幕视频。用真实会话拆开一个 Agent 如何调用工具、根据结果调整、验证并交付。
date: 2026-12-02
topic: Agent Harness
sourcePath: agent/src/agent_cook/core/loop.py
relatedNote: from-model-to-agent
replay: nigerundayo
cover:
  path: replays/nigerundayo/cover.webp
  alt: 案例网页的场景插画，角色在霓虹小巷里回头张望
sourceFiles:
  - path: agent/src/agent_cook/core/loop.py
    label: 模型、工具结果和完成检查
  - path: agent/src/agent_cook/tools/registry.py
    label: 工具注册、权限与参数校验
  - path: agent/src/agent_cook/sandbox/interface.py
    label: 工作区和执行环境接口
  - path: agent/src/agent_cook/extensions/skills.py
    label: Skill 索引与文件装载
  - path: agent/src/agent_cook/context/compaction.py
    label: 上下文预算与 checkpoint
  - path: agent/src/agent_cook/protocol/events.py
    label: 回放依赖的事件结构
  - path: agent/src/agent_cook/tools/artifacts.py
    label: 提交产物和检查文件变化
---

我先问 Agent Cook「泥给路哒油 吗？」是什么意思，再在同一会话里让它做 PPT、海报、二次元风格的展示和视频。用户分几次改变交付目标，Agent 在每次运行中自己决定读什么、跑什么以及怎么检查。回放把这两种节奏放在一起。每个阶段可以查看原始事件序号、工具和用时，四份交付可以直接打开。

<nav class="toc" aria-label="文章目录">
  <a href="#loop">主循环</a>
  <a href="#tools">工具调用</a>
  <a href="#sandbox">沙箱和替代路径</a>
  <a href="#skills">Skill</a>
  <a href="#context">上下文压缩</a>
  <a href="#delivery">验收与交付</a>
</nav>

<h2 id="loop">Agent Loop 把任务推进到可以验收</h2>

开场那轮，模型一次请求了两个搜索。一个查「泥给路哒油」和日语原句，另一个换成「泥给路打油」验证不同写法。运行时执行两个调用，把两份结果写回上下文，模型的下一次响应才给出解释。这轮有 **2 次模型调用、2 次工具调用**。在后来的网页任务里，相同的机制处理了 65 次工具调用，直到提交网页和素材。 [查看开场的两条搜索](?step=research#replay)

把这个过程写成代码，循环至少要承担四件事。组装请求、执行被允许的工具、把观察接回会话，以及检查结束条件。

~~~python
while has_budget():
    turn = model.next_turn(build_context(session), tools=registry.schemas())
    session.append(turn.message)

    if turn.tool_calls:
        for call in turn.tool_calls:
            result = registry.invoke(call)
            session.append(tool_message(call.id, result))
        continue

    if delivery_checks_pass():
        return turn.text
    session.append(completion_feedback())
~~~

这是主循环的简化版。实际实现还要处理调用 ID、模型中断、单次调用超时、工具错误和取消。工具可以回一个可读的失败结果，模型下一轮就能针对现场调整。论文里的 ReAct 强调推理与行动相互影响。工程回放可以只展示可观察的调用、结果和状态变化。 [ReAct 论文](https://arxiv.org/abs/2210.03629) · [Codex 的循环实现说明](https://openai.com/index/unrolling-the-codex-agent-loop/)

接口可以从小做起。模型适配器把供应商返回的文本、调用列表和 usage 统一为同一种响应对象。会话保存消息和工作区交付快照，工具注册表提供 schema 和实现，运行时发出生命周期事件。这样可以换模型、换执行环境，或者用固定响应测试循环里的一个分支。

<h2 id="tools">Tool Call 是带参数的执行请求</h2>

模型发出类似 `web_search({query, limit})` 的调用，运行时按工具名找到实现，检查本轮允许的工具和参数是否符合 schema。它执行后为这一条调用写回结果，使用原来的调用 ID 配对。一次模型响应可以带多条调用，模型调用数和工具调用数因此不同。工程师可以分别观察这两个指标。 [OpenAI Function Calling](https://developers.openai.com/api/docs/guides/function-calling)

网页阶段提供了一个具体的反馈回路。模型先把 `?fast=1&probe=1` 拼进 `playwright` 的 `path`，工具按工作区文件路径校验并拒绝。后面它为测试生成独立的 HTML，把测试选项放进页面，再验证「跟上去」和「先问清楚」两条剧情。 [查看浏览器检查事件](?step=site#replay) · [体验成品网页](?output=story#outputs)

一个 Agent 可以同时接本地函数和 MCP 工具。MCP 负责让应用发现和调用服务提供的工具，模型仍通过工具调用表达意图。无论工具在哪执行，结果都可以进入同一个循环。 [MCP 架构说明](https://modelcontextprotocol.io/docs/learn/architecture)

<h2 id="sandbox">Sandbox 给工具一个受控的工作区</h2>

制作海报时，环境中缺少 ReportLab，后续安装超时。运行记录最终交付了由 Matplotlib 写出的 A3 PDF。制作视频时，安装 `imageio-ffmpeg` 同样超时，最后交付的是一段约 31 秒的 MJPEG MOV，文字解说在画面里。站内把这份视频转码为 MP4 供播放，保留了原画面和时长。

Sandbox 给命令和浏览器一套受限的文件、网络和进程能力。运行时在外面接收任务、调用模型、持有工具权限和管理交付。某个依赖不可用时，模型可以根据错误选现有依赖、改交付形式，或把缺失条件反馈给用户。工具的能力描述应尽量贴近实际环境。

<h2 id="skills">Skill 为具体任务提供做法和检查项</h2>

PPT 那轮先读了 `pptx/SKILL.md` 和 `image-assets/SKILL.md`。切到网页时，第一条工具调用换成了 `static-site/SKILL.md`。Agent Cook 先把名称、描述和入口提供给模型。用到哪项技能时，模型再读取正文和辅助文件。这能让演示结构、素材选择、移动端验收等要求落到具体环节。 [Agent Skills 格式规范](https://agentskills.io/specification)

Skill 负责说明如何使用现有能力，工具注册表决定哪些调用可用，Sandbox 负责执行边界。想新增一种交付时，可以先写清楚应如何生成、检查和提交文件，再判断现有的 Python、Node 和浏览器工具是否已经够用。

<h2 id="context">上下文决定哪些信息能带进下一步</h2>

同一会话后续任务可以沿用此前的用户请求、助手消息和工具结果。生成视频的**第一条模型请求**已有 **191 条工具结果**，正好对应之前查梗、做 PPT、做海报和做网页的工具调用总数。工具记录承接了先前的观察，工作区则让后续工具检查文件的当前状态。 [查看视频阶段](?step=video#replay)

这次日志的峰值输入是 **224,440 tokens**，没有记录上下文压缩事件。Agent Cook 的运行时把 360,000 tokens 设为输入预算。预测下一次请求会超过预算时，它选择一段较早的消息生成结构化 checkpoint，再带上近期完整的调用与结果继续。检查点里可以写目标、关键结论、文件路径、验收状态和未完成项。仓库里有一份实际触发了压缩的回归回放，可以点开查看 `context.compacted` 对应的步骤。 [查看店铺周报的压缩步骤](../weekly-review/?step=checkpoint#replay)

上下文、工作区和运行事件各有用途。上下文让模型做下一步决策。文件让后面的工具读到当前产物。事件记录让读者定位什么时候调用、何时返回以及哪里出错。本页公开回放选取了实际事件和少量经过核对的参数，保留每次运行自己的事件序号。

<h2 id="delivery">用可打开的产物验收任务</h2>

一条「做完了」可以用文件交付来验证。PPT 要能打开和翻页，A3 海报要能看清重点，网页要走通剧本里的两个选择，视频要能播放和跳到对应段落。Agent Cook 用 `submit_results` 显式提交产物，需要交付的任务会在结束前检查提交状态。如果文件在提交后又改了，运行时可以要求重新提交。

在本地复现时，在同一场 Agent Cook 会话里先问梗的含义，再依次要求制作 PPT、简洁海报、可互动网页和解说视频。用回放对照实际证据和交付结果。素材、模型选择和本地依赖会影响走过的路径，可以把这些条件写进验收记录。 [Agent Cook 仓库](https://github.com/xubaodian/let-the-agent-cook)
