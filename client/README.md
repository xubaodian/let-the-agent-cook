# Agent Cook 工作台

客户端与 Python 服务使用相同的会话、工作区和产物 API。个人站点仍在 `site/`。模型密钥只配置在 Python 端。

## 本机桌面

在 `agent/` 完成[安装和模型配置](../agent/docs/install.md)。使用 Node 24，在 `client/` 执行

```sh
npm install
npm run local
```

Electron 从相邻的 `agent/.venv` 启动只监听本机的原生沙箱服务，分配临时端口和令牌。关闭桌面程序也会退出它启动的服务。数据保存在 Electron 用户数据目录下的 service 子目录。持续任务请使用独立服务。

## 浏览器或连接持续运行的服务

在 `client/` 执行 `npm install && npm run build`。设置独立的 `server.token`，然后在 `agent/` 执行

```sh
./cook serve --local --client-dir ../client/dist --data-dir ~/.agent-cook/service
```

打开 http://127.0.0.1:8000/app/ 或在 client 目录执行 `npm run desktop`。手动连接时输入服务令牌，令牌只在标签页会话内保留。开发模式可用 `npm run dev` 代理本机 8000 端口。

部署到服务器时将 `--local` 改为 `--sandbox docker` 或 `--sandbox e2b`。只在可信 HTTPS 域名上代理服务，转发 /app/ 和 /v1/，关闭 SSE 缓冲。Electron 通过环境变量 `AGENT_COOK_URL=https://你的服务域名` 选择服务。令牌具备单用户工作区的全部权限，勿用于多租户共享环境。请只将可信构建的 dist 作为静态目录。

## 持续服务

- 打开「定时任务」，指定任务、时区、执行时间及轮次上限。服务独立运行时可关闭工作台。打开「收件箱」查阅结果或开启桌面提醒。[调度与补跑规则](../agent/docs/server.md#定时任务和收件箱)
- 在「个人助理」中保存目标、连接 Google 或 GitHub，并设置明确的关注规则。[连接、隐私与邮件审批](../agent/docs/personal.md)

## 试用

- 新建项目，写下项目指令。拖入文档或选择文件夹，输入「整理成 5 页演示，提交 PPTX 和摘要」。
- 展开执行记录查看每轮统计、工具名称和成败。输入 @ 查找最近交付，选择版本后点「引用此版本」将文件附到下一轮。文本编辑只保存在当前预览，引用后才会发送，原件保留。
- 可直接看图片、音视频、PDF、Markdown 和代码。HTML 是禁止脚本的单文件静态预览。Office 使用关闭网络的隔离工作区按需转 PDF。转换失败仍能下载原件。
- `npm test` 运行 Chromium 测试，需先构建并执行 `npx playwright install chromium`。
