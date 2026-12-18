# Agent Cook 工作台

[下载桌面安装包](../README.md#下载-agent-cook-桌面版) · [查看所有版本](https://github.com/xubaodian/let-the-agent-cook/releases)

1. 根据系统下载 DMG、EXE 或 DEB。Mac 目前支持 M 系列芯片。可在苹果菜单的「关于本机」查看芯片类型。
2. 安装并打开 Agent Cook Desktop。选择「浏览器授权」或输入 OpenRouter API Key，选择支持工具的对话模型，点击「进入工作台」。
3. 新建会话，选择文件并输入需求。例如「把这份表格整理成 5 页演示，附一页总结」。首次准备文件工具需要联网，可在「设置与连接 → 模型、密钥与运行环境 → 运行环境」查看进度或重试。

## Mac 预览版

从 0.1.0-preview.2 起，Apple Silicon 预览版使用临时签名（Ad Hoc）校验应用内容。它不验证发布者身份，也没有 Apple 公证。Windows 预览版未签名。

- 如果旧版提示「已损坏」，退出应用，下载新版并在「应用程序」中替换旧副本，推出磁盘映像后再打开。
- 若新版仍提示「已损坏」，请停止安装。用 `shasum -a 256` 核对下载的 DMG 与同一版本的 `SHA256SUMS.txt`，再用下面的命令检查应用签名。请勿关闭系统安全功能。
- 若系统提示无法验证开发者，签名完整性检查通过也不代表 Apple 已验证开发者。可[从源码启动](#开发者从源码启动)，或等待 Developer ID 签名和公证版。

```sh
codesign --verify --deep --strict --verbose=2 "/Applications/Agent Cook Desktop.app"
```

## 本机桌面

桌面安装包携带 Python 核心。macOS 选择 DMG，Windows 选择 EXE，Ubuntu 优先使用 DEB 自动安装 Bubblewrap 和 LibreOffice 等系统依赖。AppImage 适合已配好系统环境的机器。启动后可直接用浏览器授权 OpenRouter 或粘贴密钥，选择对话模型，按需设置 Exa 和图像模型。首次准备文件工具需联网。运行环境页可重试下载，或在缺少系统组件时打开 LibreOffice 官方安装器。模型密钥优先写入系统凭据库，不可用时使用用户专属的 agent-cook.json。已有 CLI 用户会复用原来的配置。

在「模型与密钥」中分别获取对话模型和图像模型。按供应商或模型名搜索，用方向键选择并按回车确认。也可以直接填写模型 ID。刷新列表不会修改已保存的设置，清空图像模型并保存可停用默认生图模型。

## 开发者从源码启动

在 `agent/` 完成[安装](../agent/docs/install.md)。使用 Node 24，在 `client/` 执行

```sh
npm install
npm run local
```

开发模式下 Electron 从相邻的 `agent/.venv` 启动只监听本机的原生沙箱服务，分配临时端口和令牌。完全退出桌面程序也会退出它启动的服务。开发时先运行 `node icon.mjs` 生成托盘图标。数据保存在 Electron 用户数据目录下的 service 子目录。持续任务请使用独立服务。

## 浏览器或连接持续运行的服务

在 `client/` 执行 `npm install && npm run build`。设置独立的 `server.token`，然后在 `agent/` 执行

```sh
./cook serve --local --client-dir ../client/dist --data-dir ~/.agent-cook/service
```

浏览器打开 http://127.0.0.1:8000/app/ 。手动连接时输入服务令牌，令牌只在标签页会话内保留。开发模式可用 `npm run dev` 代理本机 8000 端口。

部署到服务器时将 `--local` 改为 `--sandbox docker` 或 `--sandbox e2b`。只在可信 HTTPS 域名上代理服务，转发 /app/ 和 /v1/，关闭 SSE 缓冲。桌面默认使用本机服务。令牌具备单用户工作区的全部权限，勿用于多租户共享环境。请只将可信构建的 dist 作为静态目录。

## 持续服务

- 打开「定时任务」，指定任务、时区、执行时间及轮次上限。服务独立运行时可关闭工作台。打开「收件箱」查阅结果或开启桌面提醒。[调度与补跑规则](../agent/docs/server.md#定时任务和收件箱)
- 在「个人助理」中保存目标、连接 Google 或 GitHub，并设置明确的关注规则。[连接、隐私与邮件审批](../agent/docs/personal.md)

## 试用

- 新建项目，写下项目指令。拖入文档或选择文件夹，输入「整理成 5 页演示，提交 PPTX 和摘要」。
- 会话按轮次显示进度和工具状态，重复操作合并计数。交付文件时，末尾只显示已提交的文件卡片。点文件名预览，点右侧下载图标保存原件。
- 输入 @ 查找最近交付，选择版本后点「引用此版本」将文件附到下一轮。文本编辑只保存在当前预览，引用后才会发送，原件保留。
- 可直接看图片、音视频、PDF、Markdown 和代码。HTML 是禁止脚本的单文件静态预览。Office 使用关闭网络的隔离工作区按需转 PDF。转换失败仍能下载原件。
- `npm test` 运行 Chromium 测试，需先构建并执行 `npx playwright install chromium`。

### 可选的常驻助理

侧边栏「个人助理」在本机运行。需要关机后继续执行时，按[部署说明](../deploy/README.md)在自己的服务器启动服务。
在「个人助理」中选择「关闭窗口后保持运行」可将主窗口收进托盘。默认关窗退出。安装版可以开启登录自启。休眠或关机期间本机任务暂停，恢复后每个过期计划补跑一次。完全退出请点托盘菜单。

在「个人助理」点「远程助理」输入服务器根地址和独立服务令牌，验证后打开独立窗口。
在「设置与连接 → 管理远程助理」更换服务或移除本机凭据。本地项目和 OpenRouter 密钥不会自动同步。

## 维护者发布桌面版

- 桌面预览版单独发布，无需构建 CLI 安装包或 Docker 镜像。更新 `client/preview-version`，同步仓库首页和下载页中的版本号，提交 PR。合入 main 后由桌面工作流自动构建、验证并发布带版本号的 GitHub Pre-release。PR 仅运行检查。
- 如遇构建中断，可在 GitHub Actions 选择「Publish Agent Cook desktop preview → Run workflow」，选择 main 并勾选 `publish_preview` 重试未发布的版本。已发布版本需递增版本号。预览版仅分发三个独立安装包和校验值，不更新稳定版或发布自动更新清单。预览版用户可在「运行环境」点击「查看新版本」前往 GitHub Releases。
- 正式版使用现有签名工作流和版本标签。发布后，首页和下载页可切换到正式版的 `releases/latest/download/` 地址，沿用相同的桌面文件名并更新版本说明。

### 单独验证 Mac 签名和公证

预览版不需要 Apple 账号或证书。CI 从 DMG 复制应用，检查完整性和签名类型，再启动应用，确认能进入设置页并连接内置引擎。此测试不会模拟用户通过浏览器下载后的所有系统提示。

要验证 Developer ID 版本，请使用 [Apple Developer Program](https://developer.apple.com/programs/) 会员账号。在[证书管理](https://developer.apple.com/help/account/certificates/create-developer-id-certificates/)创建 **Developer ID Application** 证书，在生成证书请求的 Mac 上安装后，从「钥匙串访问 → 我的证书」连同私钥导出有密码的 .p12 文件。在 [App Store Connect](https://appstoreconnect.apple.com/access/integrations/api) 的「用户和访问 → 集成」生成同一团队的 API 密钥，保存 .p8 文件、Key ID 和 Issuer ID。这里使用团队密钥。

将下面五项写入仓库的 **Settings → Secrets and variables → Actions → Repository secrets**。请在本机操作，保管好原件。切勿把私钥、密码或 Base64 内容放进代码、聊天或构建日志。用 GitHub CLI 时，先登录有仓库管理权限的账号，再将以下两个示例路径换成本机文件路径。后三项按提示输入，密码为导出 .p12 时设置的密码。

```sh
repo=xubaodian/let-the-agent-cook
base64 -i ~/Keys/DeveloperID.p12 | gh secret set MACOS_APP_P12_BASE64 --repo "$repo"
base64 -i ~/Keys/AuthKey.p8 | gh secret set MACOS_NOTARY_KEY_BASE64 --repo "$repo"
gh secret set MACOS_APP_P12_PASSWORD --repo "$repo"
gh secret set MACOS_NOTARY_KEY_ID --repo "$repo"
gh secret set MACOS_NOTARY_ISSUER --repo "$repo"
```

在 [Agent Cook desktop installers](https://github.com/xubaodian/let-the-agent-cook/actions/workflows/desktop.yml) 点击 Run workflow，选择 main，勾选 `verify_signed_mac`。只构建 macOS，校验 Developer ID 签名、加固运行时、公证票据及 Gatekeeper，产物保存在 Actions，不创建 Release。此流程会把应用提交给 Apple 公证。正式发布整个项目时还需要[其他平台和 CLI 的签名配置](../agent/docs/install.md)。

### 配置扩展

侧栏「扩展中心」支持安装和选择 Skill、Plugin 及 MCP 工具。聊天框旁的「扩展」可覆盖当前会话的设置。定时任务单独选择允许在无人值守时调用的工具。远程工作台仅展示部署者提供的选项。[导入、权限与配置范围](../agent/docs/plugins.md#从工作台管理扩展)

### 项目工作区

点击侧栏项目名可浏览概览、任务、会话、文件和设置。执行任务会创建或复用关联会话，执行成功进入待验收，失败或中断进入受阻。普通对话不会自动成为卡片。项目设置支持默认对话模型和扩展。归档后可从设置显示归档内容并恢复。

桌面本地服务可绑定目录并勾选文件。每次项目运行（包括定时任务）将重新读取这些文件，复制到沙箱的 `project/` 中。仅选择可以提供给当前模型和工具的资料。上传的共享资料保留在服务端。移除绑定会停止后续读取，既有会话和交付物仍保留。远程端只支持上传。输出沿用交付物机制，不直接覆盖原文件。

### 记忆与反思

个人助理的「记忆」页管理所有项目的记忆、待确认变更、来源、置顶、归档和历史恢复。项目设置只显示自己的内容。删除会清除这条记忆的所有版本，不会清理既有对话。召回用 SQLite FTS5 和中文双字词匹配，无 FTS5 时走本地匹配。每次最多 10 条，置顶优先。

服务默认开启后台学习，可随时关闭。普通项目会话结束后，后台会把同一服务的任务摘要、部分工具状态、纠正及已有相关记忆发送给默认模型，可能产生额外费用。外部关注事项、受限审阅和定时运行不参与学习。请勿在任务中提供凭据，过滤只能覆盖常见格式。每三小时处理新增的项目经验和独立会话请求，没有增量不请求模型。停止服务期间不运行，重启后补处理。可点「立即整理」触发增量处理或重试失败任务。

反思仅能自动维护该项目下未置顶的自动记忆。跨项目更改、模型工具提议、手工记忆的更改需要批准。先前拒绝的相同提议不会重新创建。记忆是供判断的背景信息，不扩大工具权限。独立 CLI 会话不在本服务后台自动学习的范围内。

### 目标与协作

项目概览中点击「拆解目标」，由默认模型生成最多 5 项建议。点击「加入看板」仅保存待执行任务。点击「加入并依次执行」并确认后，每一步采用项目的模型和扩展，自动启用协作。后续步骤可读取前序任务的摘要和已提交文件（`goal-results/`）。它们仍要在看板上人工验收。首次拆解、主助理和各个子助理都会消耗模型额度。

运行失败、计划未验证、步骤被取消或目标与授权设置变更时，队列停止。项目概览的「停止后续任务」保留正在运行的任务，当前任务在会话中单独停止。已停止的队列可逐项手工执行。手工启动的任务不自动复制其他会话的文件。

在普通对话中点击「协作」或在项目看板勾选规划选项，可以单独启用这项功能。展开执行计划可看依赖、状态、协作消息和主助理的检查记录。运行时可取消或重试单个子任务。最多并行 5 个子助理，不再向下分派。服务中断后，在原会话开启协作并继续，模型会参考上次的计划重新安排任务。临时工作区不会恢复，未提交文件可能需要重新生成。
