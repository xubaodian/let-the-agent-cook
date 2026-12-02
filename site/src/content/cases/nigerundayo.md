---
title: 用 Agent Cook 做完一次梗科普
description: 从查一句空耳开始，在同一个会话里做出 PPT、海报、互动网页和字幕视频。可以看回放，也可以打开成品。
date: 2026-12-02
topic: Agent Harness
sourcePath: agent/src/agent_cook/core/loop.py
relatedNote: from-model-to-agent
replay: nigerundayo
cover:
  path: replays/nigerundayo/cover.webp
  alt: 互动网页里的场景插画，角色在霓虹小巷里回头张望
sourceFiles:
  - path: agent/src/agent_cook/core/loop.py
    label: 模型调用、工具结果和结束条件
  - path: agent/src/agent_cook/tools/registry.py
    label: 工具注册表和参数校验
  - path: agent/src/agent_cook/sandbox/interface.py
    label: 工作区和执行环境接口
  - path: agent/src/agent_cook/extensions/skills.py
    label: Skill 索引和读取
  - path: agent/src/agent_cook/context/compaction.py
    label: 上下文预算和检查点
  - path: agent/src/agent_cook/protocol/events.py
    label: 回放用到的事件类型
  - path: agent/src/agent_cook/tools/artifacts.py
    label: 提交产物和检查文件变化
---

我一开始只是想问「泥给路哒油 吗？」是什么意思。查清楚以后，我在同一个会话里陆续让 Agent Cook 做了 PPT、海报、互动网页和视频。回放有五个阶段，共 230 轮对话模型调用和 245 次工具调用。选一个阶段后，可以看每段在做什么，再展开该轮的请求构成、参数和结果摘要。两次生图请求也记录在对应工具下面。手里有原始 Session ZIP 时，可以在回放里打开文件，查看每轮的原始调用。

<nav class="toc" aria-label="文章目录">
  <a href="#loop">Agent Loop</a>
  <a href="#tools">工具调用</a>
  <a href="#sandbox">沙箱</a>
  <a href="#skills">Skill</a>
  <a href="#context">上下文</a>
  <a href="#delivery">验收与交付</a>
</nav>

<h2 id="loop">一条提问为什么要调用两次模型</h2>

查梗那轮，模型先请求了两次搜索，分别查「泥给路哒油」和「泥给路打油」。Agent Cook 把两份结果发回去，模型第二次才根据资料解释原句和空耳。到了网页阶段，还是这套循环，一共跑了 **65 次工具调用**。 [看两条搜索的回放](?step=research#replay)

下面是省略了异常处理的主循环。模型要用工具时，应用执行并保存结果。如果模型给出了回答，应用会检查任务是否已满足交付条件。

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

这几部分可以独立测试。换模型时，由适配器统一文本、工具请求和 token 用量。测循环时，可以用一段固定的模型响应，看看请求的工具有没有执行、结果有没有接回原来的调用 ID。 [OpenAI 的 Codex 循环说明](https://openai.com/index/unrolling-the-codex-agent-loop/)

<h2 id="tools">网页的两个分支是怎么测的</h2>

测试网页时，模型把 `?fast=1&probe=1` 拼到了浏览器工具的 `path` 上。这个参数接收工作区文件路径，工具校验没通过。Agent 收到结果后生成了一份测试 HTML，把选项放进页面里，再分别跑过「跟上去」和「先问清楚」。这就是一次工具反馈改变了后续行动。 [看网页阶段的逐轮调用](?step=site#calls) · [打开互动网页](?output=story#outputs)

工具调用有名字、参数和调用 ID。比如模型请求 `playwright` 打开文件，Agent Cook 找到对应的实现，检查参数再运行。结果用同一个 ID 接回会话。成功结果和报错都能成为下一轮的输入。 [工具调用与发布检查示例](../../notes/tool-call/#example)

<h2 id="sandbox">运行环境里缺了库怎么办</h2>

沙箱是工具跑脚本和写文件的地方。访问哪些文件、能否联网、什么进程能启动，取决于任务的执行环境。应用在外面负责调用模型、分发工具和收集产物。

做海报时，环境里没有 ReportLab，尝试安装也超时了。最后交付的是用 Matplotlib 生成的 A3 PDF。视频那轮安装 `imageio-ffmpeg` 超时，最后交付的是约 31 秒的 MJPEG MOV。这两次都先从工具结果知道哪里走不通，再利用工作区已有的能力继续完成。站内播放器使用由原视频转码的 MP4。 [看海报阶段的报错](?step=poster#replay)

<h2 id="skills">什么时候读 Skill</h2>

PPT 那轮先读了 `pptx/SKILL.md` 和 `image-assets/SKILL.md`。做到网页时，第一条工具调用变成了读取 `static-site/SKILL.md`。Agent Cook 一开始只把 Skill 的名字、简介和入口交给模型。模型判断用得上，再打开对应文件。

Skill 里可以写版式怎么选、移动端怎么验收和有哪些模板。执行操作时，还是用同一套读文件、命令和浏览器工具。 [Agent Skills 格式规范](https://agentskills.io/specification)

<h2 id="context">做到视频时，模型还看得见哪些历史</h2>

视频阶段的第一条模型请求带了 **191 条工具结果**，正好是前面查梗、做 PPT、排海报和搭网页的工具总数。也就是说，前面任务结束后，工具消息随会话保留了下来。做视频需要确认某个文件时，仍然可以重新打开工作区里的当前版本。 [看视频阶段](?step=video#replay)

这次输入峰值是 **224,440 tokens**，低于 Agent Cook 的 360,000 tokens 预算，所以没有压缩。如果下一次请求预计会超过预算，Agent Cook 会把较早的消息整理成检查点，记录任务、文件路径、验证状态和接下来要做的事。 [看压缩前后的输入](../../notes/context-compaction/#compaction-demo)

<h2 id="delivery">交付前怎么知道做完了</h2>

PPT 能打开和翻页，海报有可查看的 PDF，网页能走通两个分支，视频能播放到结尾。代码里的 `submit_results` 用来明确指定要交付的文件。Agent Cook 在返回前还会核对提交的版本，文件提交之后又改过，就需要重新验收和提交。

想自己试一遍，可以在 Agent Cook 里用同一个会话，先问一句梗的意思，再依次要 PPT、海报、网页和视频。模型和本地依赖可能不一样，回放里的工具步骤可以用来对照。 [Agent Cook 源码与使用说明](https://github.com/xubaodian/let-the-agent-cook)
