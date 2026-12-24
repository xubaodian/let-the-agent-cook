# Baodian Xu

这里是我的个人站点和项目仓库。「想明白」写原理，「做出来」记录实现过程和可复现的案例，「作品展」可以直接体验 Agent 生成的作品。

[从 Agent Cook 发布作品](agent/docs/publishing.md) · [部署个人站点](site/README.md#使用-github-pages-发布)

## 下载 Agent Cook 桌面版

在本机和 AI 一起处理文件、制作演示文稿、搭建网页。**选择系统下载安装包，打开后可选 ChatGPT、OpenAI API 或 OpenRouter。** 无需克隆代码、安装 Python 或启动服务器。

| 系统 | 直接下载 · 0.1.0-preview.8 | 安装方式 |
| --- | --- | --- |
| macOS · Apple Silicon | [**下载 Mac 版 ↓**](https://github.com/xubaodian/let-the-agent-cook/releases/download/desktop-v0.1.0-preview.8/AgentCook-Desktop-macos-arm64.dmg) | 打开 DMG，将 Agent Cook Desktop 拖到「应用程序」 |
| Windows 11 · x64 | [**下载 Windows 版 ↓**](https://github.com/xubaodian/let-the-agent-cook/releases/download/desktop-v0.1.0-preview.8/AgentCook-Desktop-windows-x64.exe) | 双击 EXE，安装后从开始菜单打开 |
| Ubuntu 24.04 · x64 | [**下载 Ubuntu 版 ↓**](https://github.com/xubaodian/let-the-agent-cook/releases/download/desktop-v0.1.0-preview.8/AgentCook-Desktop-ubuntu-amd64.deb) | 用系统软件安装器打开 DEB，点击「安装」 |

> [!IMPORTANT]
> Mac 预览版使用临时签名（Ad Hoc），未使用 Developer ID，未通过 Apple 公证。Windows 预览版未签名。系统仍可能阻止打开。遇到「已损坏」请停止安装，参阅[安装说明](client/README.md#mac-预览版)。

首次打开时可使用 ChatGPT 登录并授权套餐用量，粘贴 OpenAI 项目密钥，或继续使用 OpenRouter。选择支持工具调用的模型，点击「进入工作台」。三种连接分别保存，达到用量上限后不会自动切换到其他计费方式。文件处理组件首次准备时需要联网。

在「设置与连接 → 发布与部署」连接 Cloudflare 和 GitHub，即可将网页、演示文稿和小游戏发布并收录到作品展。

本版支持项目看板、从对话生成工作流、多助理协作和技能版本管理。后台学习默认开启，会调用模型并产生额外费用，可在「个人助理 → 记忆」中关闭。跨项目记忆需确认后才会生效。

[安装与使用](client/README.md) · [校验下载文件](https://github.com/xubaodian/let-the-agent-cook/releases/download/desktop-v0.1.0-preview.8/SHA256SUMS.txt) · [所有版本](https://github.com/xubaodian/let-the-agent-cook/releases) · [配置常驻助理](deploy/README.md)

## 推理档位与消息提醒

在聊天框的对话模型旁切换推理档位，或在「设置与连接 → 模型、密钥与运行环境」按模型保存默认值。选择「模型默认」时由服务商决定。

从侧栏「账号与连接」管理 Gmail、Google 日历、GitHub 通知和发布授权。可以每 1 或 2 小时按自定义规则筛选新消息，并在桌面查看摘要。[首次连接与筛选设置](agent/docs/personal.md#桌面版连接与提醒)

## 项目与开发文档

| 目录 | 内容 |
| --- | --- |
| [site/](site/README.md) | 个人站点、文章、案例、可交互回放和自动发布 |
| [agent/](agent/README.md) | Python Harness、命令行安装、服务端和测试 |
| [client/](client/README.md) | 桌面和浏览器工作台、项目、会话和产物预览 |
| [deploy/](deploy/README.md) | 可选的常驻服务，关机后继续运行定时任务和关注规则 |

[复制 CLI 安装指令给 Agent](agent/README.md#复制给-agent) · [配置个人助理](agent/docs/personal.md)
