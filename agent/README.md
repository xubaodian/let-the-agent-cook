# Let the Agent Cook

Agent Cook 是一个支持 OpenRouter、OpenAI API 和 ChatGPT 套餐的终端助手。你可以用它对话、整理本地文件、生成报告和制作网页。本地 CLI 无需 Docker。

**想直接用桌面客户端？** [下载 Mac、Windows 或 Ubuntu 安装包](../README.md#下载-agent-cook-桌面版)。首次启动即可在窗口内连接模型，下面的命令仅供 CLI 用户使用。

## 安装与启动

解压或克隆源码后，进入仓库里的 `agent/` 安装。

| 系统 | 首次安装 | 再次启动 |
| --- | --- | --- |
| macOS / Linux | `./install` | `./cook` |
| Windows | 双击 `install.cmd` | 双击 `cook.cmd`，或运行 `.\cook.cmd` |

安装脚本会准备 Python、Node.js、npm、Chromium 和 LibreOffice，以及处理 Excel、Word、PPT、PDF、图片和表格数据的常用库。LibreOffice 用于渲染 PPT 预览。Ubuntu 源码安装需要 Bubblewrap（`sudo apt install bubblewrap`）。 [安装指南](docs/install.md) · [GitHub Releases](https://github.com/xubaodian/let-the-agent-cook/releases)

需要从任意终端目录运行 `agent-cook` 时，用 `./install --global`（macOS / Linux）或 `.\install.cmd --global`（Windows）安装到当前用户，再打开一个新终端。全局源码版在 CLI 中输入 `/update` 即可更新，下次启动生效。 [安装与更新](docs/install.md#全局安装与更新)

首次启动默认连接 OpenRouter。可运行 `agent-cook --provider chatgpt` 在本机浏览器中授权使用套餐，或使用 `agent-cook --provider openai` 输入项目密钥。也可设置 `OPENAI_API_KEY` 和 `OPENAI_MODEL` 后运行 `agent-cook exec --provider openai "你好"`。桌面版和本机 CLI 共用已保存的接入方式。

使用 OpenRouter 时，在浏览器授权 OpenRouter 或粘贴已有的 API Key，再选择支持工具调用的模型。Exa 用于网页检索，可按 Enter 跳过。 [配置说明](docs/install.md#配置)

### 复制给 Agent

把下面这段发给在你电脑上运行的 Codex、Claude Code 或其他终端 Agent。

```text
请在这台机器上为当前用户全局安装 Agent Cook。

1. 检查 agent-cook --help。如果命令可用，报告它的路径并结束。
2. 首次安装时，下载 https://github.com/xubaodian/let-the-agent-cook/archive/refs/heads/main.zip 并解压到临时目录。
3. 进入解压后的 agent/ 目录。在 macOS 或 Linux 执行 bash ./install --global。在 Windows 执行 .\install.cmd --global。
4. 安装后回到原目录，运行 agent-cook --list-plugins 验证。若当前终端还未加载新的 PATH，用新安装入口的绝对路径运行同一检查。
5. 告诉我怎样从新终端启动 Agent Cook。首次启动时由我完成 OpenRouter 授权。
```

## CLI 用法

在源码目录运行时，把下列命令中的 `agent-cook` 换成 `./cook`（macOS / Linux）或 `.\cook.cmd`（Windows）。

| 命令 | 用途 |
| --- | --- |
| `agent-cook` | 打开交互会话，直接输入任务。 |
| `agent-cook exec "任务"` | 执行一次任务。用 `--input "路径"` 添加文件或文件夹，可重复传入。 |
| `agent-cook resume --last` | 继续当前工作目录的最近一次会话，包括断线、停止或退出前已保存的进度。 |
| `agent-cook update` | 更新全局源码版，等同于交互模式的 `/update`。 |
| `agent-cook publish 作品.publish.zip --dry-run` | 检查发布内容、目标和历史版本。[发布作品与收录](docs/publishing.md) |
| `agent-cook doctor` | 检查模型配置和本机沙箱。 |
| `agent-cook --list-plugins` | 查看两个 Studio 及其引用的 Skill。 |

交互时从启动目录用 `@路径` 或 `@"带空格的路径"` 选择文件或文件夹。Agent 处理副本，默认把交付归档到 `~/Agent Cook/workspace/日期/会话 ID/`。用 `/open` 打开当前会话的结果，`/model` 查看或切换模型，`/help` 查看其他命令。 [输入路径与结果归档](docs/install.md#输入路径与结果归档)

每个任务默认最多 **300 轮模型调用**，一次模型响应计一轮。用 `agent-cook --max-turns 500` 或 `agent-cook exec --max-turns 500 "任务"` 调整，也可在 `agent-cook.json` 中设置 `run.max_turns`，命令行参数优先。任务没有总执行时限。 [单次调用时限](docs/workspace-tools.md#输出与上限)

默认可用 PPT、网站构建、数据分析、汇报材料、资料调研、视觉素材、技能创建、3D 网页制作和作品发布 9 个 Skill。需要 Studio 的工作流程时，可用 `agent-cook --plugin reporting-studio` 或 `agent-cook --plugin project-reporting-studio` 启动。 [Skill 和 Plugin 用法](docs/plugins.md)

需要额外的 Python 或 Node.js 库时，Agent 可以用 `install_dependencies` 安装到当前任务环境。本机普通会话可以在后续任务中复用这些依赖。 [预装库和按需安装](docs/workspace-tools.md#办公与数据处理依赖)

## 使用示例

### 写一封邮件

```sh
agent-cook exec "用英文写一封简短邮件，邀请同事参加周五的项目复盘，附上三项议程。"
```

### 整理本地销售数据

在交互 CLI 中输入 `/example`，生成包含销售 CSV 的样例目录。把终端打印的整条任务粘贴回 CLI，完成后输入 `/open` 查看提交的销售简报。

### 生成网页并截图

在交互 CLI 中输入下面的任务。完成后用 `/open` 查看 `index.html` 和 `proof.png`。

```text
做一个自包含的活动介绍页 index.html。用 Playwright 检查页面标题并保存 proof.png，交付网页和截图。
```

[核心实现](docs/architecture.md) · [站点与案例回放](../site/README.md) · [更多示例](examples/README.md) · [工作区工具](docs/workspace-tools.md) · [插件扩展](docs/plugins.md) · [HTTP 服务](docs/server.md)

### 创建和管理技能

内置 skill-creator 可以根据任务经验生成并测试一个独立的技能草稿。提交的 `.skill.zip` 可在本地桌面交付卡中送审，也可从插件的技能页提交新版。校验脚本改编自 anthropics/skills 的 skill-creator，目录包含 Apache-2.0 许可。沙箱只制作交付包，不能持有宿主的安装令牌。

以下命令在宿主终端使用。管理目录跟随配置文件，指定配置时把 `--config PATH` 放在 skill 之后、子命令之前。

```sh
agent-cook skill list
agent-cook skill install ./notes
agent-cook skill enable notes
agent-cook skill update notes ./revised/notes
agent-cook skill history notes
agent-cook skill diff notes v1 v2
agent-cook skill approve notes v2
agent-cook skill rollback notes v1
agent-cook skill disable notes
agent-cook skill remove notes
```

install 是用户直接安装，不自动启用。propose 可接收新技能或更新，update 要求已安装同名技能。支持本地目录、Markdown、ZIP 或公开 GitHub 目录。用 v0 做空白基线。审批可用 reject 拒绝。批准和回滚会切换所有已经选择该技能的交互范围，定时任务仍绑定授权版本。内置技能请换新名字派生。删除扩展包会清理所有历史版本。远程服务仍由部署者安装。

### 规划与多 Agent 协作

```sh
agent-cook exec --swarm "分别检查需求和测试覆盖，汇总冲突并交付检查清单"
```

协作按需开启。主助理用 `team` 建立依赖关系、执行自己的步骤、发消息、重试失败的步骤并检查交付结果。每次运行最多 24 步，同时最多 5 个子助理，每步至多尝试 3 次。子助理每次最多 16 轮，总计不超过 60 轮和主任务配置轮数中较小的值。主助理另计。模型调用会产生额外费用。

子助理只能使用授权范围内的工作区文件和命令工具，以及团队状态和消息。可选已启用 Plugin 中的子助理配置。子助理不能递归分派或提交最终成果。每个子助理使用独立工作区，能读取本次初始输入以及直接前置步骤声明的输出。返回的文件放在主工作区的 `team-results/<步骤>/<尝试次数>/`，最终由主助理提交。主助理记录的验收依据仍需人工复核。

项目看板、整理记忆和多任务连续执行从[工作台](../client/README.md#目标与协作)使用。
