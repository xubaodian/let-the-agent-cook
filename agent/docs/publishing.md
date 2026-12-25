# 从 Agent Cook 发布作品

主站用 GitHub Pages，作品用 Cloudflare Workers Static Assets。每个作品有独立的公开地址。主站只收录封面、说明和链接。只想分享一个网址时，跳过 GitHub 配置即可。

## 第一次使用

### 桌面版

1. 打开「插件」。已完成任务也可以从交付卡「发布」右上角的设置按钮进入同一面板。
2. 点「连接 Cloudflare」，在系统浏览器核对设备码并授权 Wrangler。返回客户端，选择账号并确认绑定。自动读取 Account ID、检查 workers.dev 子域。没有子域时先在 [Workers & Pages](https://dash.cloudflare.com/) 中启用。
3. 要同步作品展时，点「连接 GitHub」，前往 GitHub 官方授权页输入客户端显示的短码，授权 GitHub CLI。返回后搜索并选择自己的站点仓库，例如 xubaodian/let-the-agent-cook，再确认绑定。仓库须具有写权限，并包含本项目的 site/ 目录。
4. 「检测连接」只读取账号、子域或仓库写入资格，实际上传或创建 PR 仍需在发布时确认。切换目标可复用现有授权。授权失效时点「重新授权」。关闭面板或取消不会用未确认的登录替换原有绑定。

安装包随附两家官方命令行工具，使用各自的 OAuth 设备授权。授权页会显示 GitHub CLI 和 Wrangler。GitHub CLI 的默认权限包括 repo、read:org、gist，范围可能涉及私有仓库。选择仓库限制本客户端的发布目标，不会缩小 GitHub 授权范围。Wrangler 请求 account:read、workers_scripts:write 和离线续期权限。授权信息通过本机服务保存，优先使用系统凭据库，无法持久保存时会提示。GitHub 登录会更新本机 GitHub CLI 的当前账号，凭据由 GitHub CLI 管理。系统凭据库不可用时，GitHub CLI 可能将凭据保存到本机明文配置。客户端按绑定的用户名获取授权，不跟随当前账号切换。取消绑定或断开不会退出 GitHub CLI。Wrangler 登录及续期使用独立临时目录，正常结束会清理。请保护本机用户账户。断开仅移除本机发布连接。如要撤销平台授权，请在对应账号的应用授权设置中操作，注意同一官方工具的其他授权可能受影响。

### 手动配置与独立服务

若只希望 GitHub 授权单一仓库，在「手动配置 GitHub」填写 owner/repo 与独立的 [fine-grained token](https://github.com/settings/personal-access-tokens/new)。只选目标仓库，允许 Contents、Pull requests 读写，以及 Actions、Checks 和 Commit statuses 读取，以核对 CI。手动配置的仓库令牌与通知独立。默认的 OAuth 登录可同时用于通知和收录。Cloudflare 手动配置使用 32 位 Account ID 及限定此账号的 Workers Scripts Edit API Token。

仓库管理员按[主站说明](../../site/README.md#使用-github-pages-发布)启用 Pages，每个收录 PR 合并后由 Personal site 构建并发布。若已合并才启用，手动在 main 上运行一次该工作流。

CLI 和独立服务用下列宿主环境变量。在运行发布命令的终端或服务管理器中注入密钥。使用环境变量时，桌面表单只读。服务部署应为可信的单用户实例，持有其服务令牌的人可以确认发布。

| 变量 | 用途 |
| --- | --- |
| `AGENT_COOK_PUBLISH_ACCOUNT` | Cloudflare Account ID |
| `AGENT_COOK_PUBLISH_TOKEN` | Cloudflare API Token |
| `AGENT_COOK_PUBLISH_REPO` | 收录时使用的 owner/repo |
| `AGENT_COOK_PUBLISH_GITHUB` | 收录时使用的 GitHub 令牌 |

请勿把令牌写入任务、工作区、网页或仓库。发布操作使用宿主端的连接。无需在 Pages 工作流中配置这两个令牌。

## 在对话中发起

1. 在普通对话中启用内置 deploy 技能（默认已启用）。例如「把这个游戏发布到 Cloudflare，只发链接，不收录」。Agent 用 publish_artifact 打包，提交同一个文件，并通过 request_publication 请求预览。仅生成作品或发布包不会触发上传。
2. 在新回复弹出的确认卡核对封面、公开文件、原件选项、账号和已有版本。关闭即可取消，稍后可回到对话重新检查。点击「确认公开发布」后，客户端才会上传并验证网址。对话里保留链接和状态。
3. 需要展出时主动勾选「收录到作品展」，或在原对话中说「把刚才的游戏收录到作品展」。后者只查询当前对话、当前账号里已验证的近期版本，核对名称与线上版本后点「确认收录到作品展」。已有版本不会重新上传。升级前的历史包可从交付卡重新检查。
4. 仅对本机新建且可核验的收录 PR 自动合并。客户端或服务会等待该提交上的 Personal site 检查通过，复核其他 CI、GitHub 合并条件、提交和改动路径，再按原提交 SHA 合并。不会代批审核，不自动合并下架 PR 或来源不明的分支。CI 失败、冲突、权限不足等请打开 PR 检查。合并后继续验证 Pages 上的作品版本。
5. 客户端退出时暂停，服务重启后按已绑定账号和仓库恢复。收录请求最多等待 24 小时，成功后若 Pages 尚未就绪可稍后检查。终端的 --gallery 会在前台等待 CI，请保留进程运行。手动令牌需满足上方权限。

## 生成并检查作品

可以直接告诉 Agent「做一个可以用键盘和手机操作的迷宫游戏，验证开局、移动和重新开始，生成发布包，准备收录到作品展。」也可以让它把已经完成的作品打包。

- 网站和浏览器游戏需要静态 HTML 入口。多文件项目先在工作区构建，显式选择入口目录内的依赖和封面。发布后不提供后端、私有 API 密钥或构建环境。
- 三维作品可使用 GLB、glTF、BIN、KTX2、Basis、HDR、EXR 和 WASM。超过 [Cloudflare 单文件上限](https://developers.cloudflare.com/workers/platform/limits/) 的场景应在导出时切成可分别加载的文件。客户端按服务返回的分组上传，仅编码当前组，复用无需重新上传的文件。
- 无需先连接 Cloudflare。在本地桌面点击 HTML 或 `.publish.zip` 交付卡的文件名，再点「交互预览」。单文件请内嵌依赖，多文件要把资源列入包内。预览不解析源工程，不会发布，也不会启动后台推理。
- 演示文稿由工作区内的 LibreOffice 转 PDF，再由 pypdfium2 逐页生成 JPEG，最多 100 页。支持键盘、触屏和浏览器全屏。请检查替代字体、版式和敏感信息。动画和嵌入视频不会随静态页播放。
- `publish_artifact` 只会在任务中生成本地 `.publish.zip`，通过 `submit_results` 交付。包里含 work.json、cover、site/ 下的资源，以及可选的 original.pptx。需要提供下载时，明确要求包含原始 PPTX，发布前还需勾选公开原件。
- 单个静态资源最多 25 MiB，压缩包最多 128 MiB，展开后含清单、封面和可选原件共 192 MiB。封面最多 4 MiB，站点最多 1,024 个文件。支持 PNG、JPEG、WebP 封面。预检会拒绝越界路径、重复文件、部分敏感配置、常见凭据和缺失的 HTML 静态资源。它无法识别全部隐私数据或动态依赖。请人工检查所有公开内容，包括备注、外链、脚本和内嵌数据。

## 在交付卡发布

1. 选择已完成任务的发布包。有离线预览环境时也可直接选择单文件 HTML 或 PPTX，填写标题、简介和作品短名。短名为不超过 40 个字符的小写英文、数字和分隔用的连字符，例如 `maze-01`。
2. 点「检查发布内容」。检查封面、文件、账号及是否覆盖已有版本。预览有效期 15 分钟，最多保留最近 4 份，关闭可取消。检查无需云端凭据。
3. 点「确认公开发布」后，服务才向 [Cloudflare 上传](https://developers.cloudflare.com/workers/static-assets/direct-upload/)。作品地址形如 `https://cook-maze-01-<随机后缀>.<账号子域>.workers.dev/`。任何人都可能访问所有静态文件。复制链接前请确认首页验证成功，并实际试用交互。
4. 若勾选「收录到作品展」，服务在验证首页后为封面和目录记录创建 PR。公开仓库的 PR 内容也公开可见。合并且 Pages 部署成功后，主站才能看到变更。已有作品更新会先变更独立网址的内容，审核 PR 仅控制目录信息。

## 从终端发布

将路径替换成实际交付包。在交互终端输入作品短名确认，取消或非交互执行不会上传。检查和历史查询可用 dry-run。

~~~bash
agent-cook publish ./maze-01.publish.zip --dry-run
agent-cook publish ./maze-01.publish.zip
agent-cook publish ./maze-01.publish.zip --gallery
agent-cook publish ./slides.publish.zip --original --gallery
~~~

## 更新、回滚与下架

- 在同一发布环境、同一账号下沿用短名可以复用网址。发布历史存于本地 publications.sqlite3，CLI 使用设置目录下的 publish/，桌面与服务使用各自的服务数据目录。请保留并保护相应目录。切换设备、从 CLI 切换到另一服务或丢失数据库，可能分配新网址。
- 合并后用同一版本再次选择收录，可检查默认 GitHub Pages 详情页。只有页面上的版本匹配时才返回 `listed` 和详情链接。自定义域名或尚未完成部署时会停在 `merged`，可打开主站手动确认。
- 若显示 `unverified`，作品可能已公开。检查域名、访问策略和网络后重试相同包。若显示 `listing_failed`，作品已上线，请修复 GitHub 连接后用相同选项重试。已记录的同一版本会重新验证并补交收录，无需重复上传。
- 打开「发布历史」预览旧版本，确认后将旧内容重新发布到原地址。CLI 可在 dry-run 输出中查找完整 revision，执行 `agent-cook publish ./maze-01.publish.zip --restore REVISION --gallery`。恢复时会沿用当时的原件公开设置，请再次检查。
- 在当前版本选择「仅从 … 下架」或运行 `agent-cook publish ./maze-01.publish.zip --unlist`，原先公开了 PPTX 时附带 `--original`。合并下架 PR 后只会移除展览条目。若要立即停止公开，请在 Cloudflare 中禁用对应 Worker 的公开访问或删除该 Worker，并检查已分享的副本。
