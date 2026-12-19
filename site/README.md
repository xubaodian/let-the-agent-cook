# 个人站点

「想明白」写原理和设计取舍，「做出来」记录案例、源码和运行结果。浏览回放、操作示例和下载文件都可以在静态站完成。

## 本地运行

使用 Node.js 24，从仓库根目录运行。

~~~bash
cd site
npm ci
npm run dev
~~~

打开终端显示的地址。修改 Markdown 后刷新即可预览。

## 新增一篇文章或案例

在 **site/** 运行一个命令，按提示填写内容类型、文件名、标题、简介和主题。案例再提供相对于仓库根目录的源码路径。

~~~bash
npm run new
~~~

脚本会填写日期和 frontmatter，并打印生成的文件。支持用参数录入已有资料。以下示例从 **site/** 目录运行。

~~~bash
npm run new -- note tool-call-basics
npm run new -- case shop-review-notes --source-path agent/examples/combined-review/run.json
~~~

类型、标题、简介和主题也可以用参数一次传齐。用 **--body** 导入已有的 Markdown 正文。

~~~bash
npm run new -- note tool-call-draft \
  --title "一次工具调用如何完成" --description "从工具意图到结果回写" \
  --topic "Agent Harness" --body /path/to/draft.md
~~~

写完后提交 PR。Actions 会校验内容字段和源码链接、运行测试并保留构建产物。合并后发布到站点。

## 写内容

| 目标 | 位置 |
| --- | --- |
| 原理文章 | src/content/notes/ |
| 案例精讲 | src/content/cases/ |
| 回放步骤和产物清单 | src/data/replays/ |
| 可公开的静态产物 | public/replays/ |

每篇文章或案例用 Markdown frontmatter 填写标题、简介、时间和主题。入门系列用 **readingOrder** 固定阅读顺序，日期仍可单独调整。案例可以用 **sourcePath** 指向同仓库的文件或目录。目录路径以斜杠结尾。**setupPath** 和 **command** 提供运行说明，**relatedNote** 用文章的文件名关联原理文章，**replay** 用回放的文件名关联步骤和产物。

长会话可以按运行阶段整理到回放 JSON。**trace** 记录实际用时、模型和工具调用次数、报错数及选取的事件序号，**provenance** 描述材料来源。先检查参数、路径和返回内容，再把适合公开的摘录写入回放。浏览器用 **?step=阶段 ID#replay** 和 **?output=产物 ID#outputs** 打开对应内容。回放步骤可以用 **principle.note** 和 **principle.anchor** 指向一篇原理文章的具体段落。未填写 **principle.note** 时使用案例的 **relatedNote**。

梗科普的公开调用记录在 **public/replays/nigerundayo/calls/**。每个文件对应一个阶段，**rounds** 按模型轮次排列。每轮的 **label** 说明这一步做了什么，工具条目保留调用 ID、已核对的参数和结果摘要，以及事件序号。案例 JSON 的 **trace.chapters** 用连续的起止轮次分段，**trace.callsPath** 指向对应文件。整理新回放时可以根据本地会话日志和模型诊断文件配对。案例页把每个阶段的讲解、模型轮次和精选事件放在同一个回放面板中，交付产物紧接在下方。

「从一次模型调用到 Agent Loop」用四个独立示例演示不同架构。文章打开 `hasDemos` 后，通过正文中的 `data-learning-demo` 容器插入交互演示。「用 Agent Cook 做完一次梗科普」的回放和预览来自真实会话。原文、事件摘录和可打开的交付物分别放在上表对应目录。

例如，开始做 vLLM 服务实验后，在仓库根目录添加 **vllm-serving/**，与 **agent/** 和 **site/** 同级。原理笔记放进文章目录，实验记录放进案例目录，案例的 **sourcePath** 指向该项目。

## 收录到作品展

作品由站点所有者主动收录。生成素材、添加案例回放或单独发布网址都不会自动进入作品展。没有收录记录时，作品展保留导航和空白提示，首页隐藏精选区。

「作品展」位于 `/works/`，每个作品在 `src/content/works/<短名>.json` 有一条记录。复用现有案例时，填写 replay 和 output 对应的回放与产物 ID，封面相对 public/。构建时校验回放、类型和封面。可用 featured 指定首页精选，order 控制顺序。

客户端仅在勾选「收录到作品展」时为该作品提交[收录 PR](../agent/docs/publishing.md)。手动维护目录时，可将多件作品的记录和封面放在同一个 PR 中。以游戏为例，提交包含一张 `public/covers/maze.png` 与下列目录记录。示例域名需换成实际 Worker 地址。每个新作品使用独立的短名。主站在新标签页打开作品。

~~~json
{
  "kind": "game",
  "title": "迷宫",
  "summary": "用方向键或触控移动，找到出口。",
  "cover": "covers/maze.png",
  "launchUrl": "https://cook-maze-example.owner.workers.dev/"
}
~~~

自动提交还会写入 revision。合并前检查封面与公开内容，打开独立链接验证页面、键盘和触屏交互。仅移除目录记录不会关闭独立网址。

## 使用 GitHub Pages 发布

1. 在 [仓库 Pages 设置](https://github.com/xubaodian/let-the-agent-cook/settings/pages) 的 **Build and deployment → Source** 选择 **GitHub Actions**。
2. 合并含站点改动的 PR。**Personal site** 工作流会构建和测试，再把通过检查的站点发布到 Pages。若先合并再启用 Pages，在 **Actions → Personal site → Run workflow** 选择 **main** 即可完成首次发布。
3. 发布成功后，从工作流的 **github-pages** 环境打开站点。默认发布地址为 [xubaodian.github.io/let-the-agent-cook/](https://xubaodian.github.io/let-the-agent-cook/)。

PR 检查也会生成 **personal-site-preview**，便于下载产物。站点中的源码链接指向本次构建对应的提交。

需要在本地验证生产构建时，可以从 **site/** 运行以下命令。

~~~bash
npm ci
npm run test:content
npm run check
npm run build
npx playwright install chromium
npm test
~~~
