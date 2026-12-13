# Baodian Xu

这里是我的个人站点和项目仓库。站点里，「想明白」写原理，「做出来」记录实现过程和可复现的案例。

| 目录 | 内容 |
| --- | --- |
| [site/](site/) | 个人站、文章、案例和可交互回放 |
| [agent/](agent/) | Agent Cook 的 CLI、服务端、安装、测试和示例 |
| [client/](client/) | 桌面和浏览器工作台、会话、产物、定时任务与个人助理 |

新增可独立运行的项目时，直接在仓库根目录创建同级目录，例如在开始 vLLM 服务实验时添加 `vllm-serving/`。每个项目有自己的依赖、运行说明和验证方式。

## 启动

在仓库里查看各自的运行说明。

- [安装和使用 Agent Cook](agent/README.md) · [复制安装指令给 Agent](agent/README.md#复制给-agent)
- [启动桌面和浏览器工作台](client/README.md) · [配置个人助理](agent/docs/personal.md)
- [本地预览、新建内容和自动发布站点](site/README.md)
