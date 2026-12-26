# Baodian Xu

这里是我的个人站点和项目仓库。「想明白」写原理，「做出来」记录实现过程和可复现的案例，「作品展」可以直接体验 Agent 生成的作品。

[从 Agent Cook 发布作品](agent/docs/publishing.md) · [部署个人站点](site/README.md#使用-github-pages-发布)

## 下载 Agent Cook 桌面版

在本机和 AI 一起处理文件、制作演示文稿、搭建网页。**选择系统下载安装包，打开后可选 ChatGPT、OpenAI API 或 OpenRouter。** 无需克隆代码、安装 Python 或启动服务器。

| 系统 | 直接下载 · 0.1.0-preview.14 | 安装方式 |
| --- | --- | --- |
| macOS · Apple Silicon | [**下载 Mac 版 ↓**](https://github.com/xubaodian/let-the-agent-cook/releases/download/desktop-v0.1.0-preview.14/AgentCook-Desktop-macos-arm64.dmg) | 打开 DMG，将 Agent Cook Desktop 拖到「应用程序」 |
| Windows 11 · x64 | [**下载 Windows 版 ↓**](https://github.com/xubaodian/let-the-agent-cook/releases/download/desktop-v0.1.0-preview.14/AgentCook-Desktop-windows-x64.exe) | 双击 EXE，安装后从开始菜单打开 |
| Ubuntu 24.04 · x64 | [**下载 Ubuntu 版 ↓**](https://github.com/xubaodian/let-the-agent-cook/releases/download/desktop-v0.1.0-preview.14/AgentCook-Desktop-ubuntu-amd64.deb) | 用系统软件安装器打开 DEB，点击「安装」 |

> [!IMPORTANT]
> Mac 预览版使用临时签名（Ad Hoc），未使用 Developer ID，未通过 Apple 公证。Windows 预览版未签名。系统仍可能阻止打开。遇到「已损坏」请停止安装，参阅[安装说明](client/README.md#mac-预览版)。

首次打开时可使用 ChatGPT 登录并授权套餐用量，粘贴 OpenAI 项目密钥，或继续使用 OpenRouter。选择支持工具调用的模型，点击「进入工作台」。三种连接分别保存，达到用量上限后不会自动切换到其他计费方式。文件处理组件首次准备时需要联网。

在本地桌面端打开 HTML 或网页作品包，点击「交互预览」即可操作网页。制作 3D 场景时可选用 [Blender](agent/docs/workspace-tools.md#可选的-blender-环境)，在「插件 → 更多设置 → 本地运行环境」检查 GLB 导出。

在「插件」连接 Cloudflare 和 GitHub。对话中可以发起作品发布，确认后上线，收录到作品展需要单独选择。

多个会话可以同时运行，切换时会接着显示各自的进度。网络中断、停止任务或重启后，回到原会话输入「继续」或直接补充要求。普通会话可恢复对话、工具结果和已保存的工作文件。同一会话可复用本地已安装的 Python 和 Node.js 依赖。旧版本只能找回部分记录。

任务成功后执行记录自动收起，点击可查看各轮工具调用。OpenAI API 支持当前项目可用的 GPT Image 模型，OpenRouter 保留原有生图配置。ChatGPT 套餐模式不启用生图。

后台学习默认开启，会调用模型并产生额外费用，可在「个人助理 → 记忆」中关闭。跨项目记忆需确认后才会生效。

[安装与使用](client/README.md) · [校验下载文件](https://github.com/xubaodian/let-the-agent-cook/releases/download/desktop-v0.1.0-preview.14/SHA256SUMS.txt) · [所有版本](https://github.com/xubaodian/let-the-agent-cook/releases) · [配置常驻助理](deploy/README.md)

## 插件、技能和模型

普通对话和个人助理共用 Gmail、Google Calendar、GitHub、Cloudflare、Google Drive、Google Tasks 授权。在「插件」右上角点「添加」即可接入 MCP 服务或导入技能。Google 个人模式可自动检测刚下载的凭据，确认后直接授权。

在「个人助理 → 记忆」描述想收到的提醒。保存后仅检查当前已连接的邮件、日历和 GitHub 通知。[首次连接与消息偏好](agent/docs/personal.md#桌面版连接与提醒)

右上角「用量」按模型统计输入、输出、推理和缓存命中率。点开每次回复下的用量可核对任务数据。左下角「模型设置」管理账号、模型与默认推理强度。聊天框支持按模型切换推理档位，选择默认时由服务商决定。

[Python SDK 使用指南](agent/sdk/README.md) · [下载 SDK wheel](https://github.com/xubaodian/let-the-agent-cook/releases/download/desktop-v0.1.0-preview.14/agent_cook_sdk-0.1.0.dev11-py3-none-any.whl)

## 项目与开发文档

| 目录 | 内容 |
| --- | --- |
| [site/](site/README.md) | 个人站点、文章、案例、可交互回放和自动发布 |
| [agent/](agent/README.md) | Python Harness、命令行安装、服务端和测试 |
| [client/](client/README.md) | 桌面和浏览器工作台、项目、会话和产物预览 |
| [deploy/](deploy/README.md) | 可选的常驻服务，关机后继续运行定时任务和关注规则 |

[复制 CLI 安装指令给 Agent](agent/README.md#复制给-agent) · [配置个人助理](agent/docs/personal.md)
