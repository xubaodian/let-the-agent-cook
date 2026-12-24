#!/usr/bin/env bash
# Prepare only the three user-facing packages. Never publish updater metadata in a preview.
set -euo pipefail

version="$(tr -d '\r\n' < client/preview-version)"
[[ "$version" =~ ^[0-9]+\.[0-9]+\.[0-9]+-preview\.[1-9][0-9]*$ ]]
tag="desktop-v$version"
prefix="https://github.com/$GITHUB_REPOSITORY/releases/download/$tag"
packages=(AgentCook-Desktop-macos-arm64.dmg AgentCook-Desktop-windows-x64.exe AgentCook-Desktop-ubuntu-amd64.deb)
for file in "${packages[@]}"; do
  [[ -f "packages/$file" && ! -L "packages/$file" && -s "packages/$file" ]]
  for doc in README.md agent/docs/download/index.html; do
    grep -Fq "$prefix/$file" "$doc" || { echo "Missing $file for $tag in $doc"; exit 1; }
  done
done
cd packages
sha256sum "${packages[@]}" > SHA256SUMS.txt
cat > ../preview.md <<EOF
## 下载 Agent Cook 桌面预览版

| 系统 | 安装 |
| --- | --- |
| [macOS · Apple Silicon]($prefix/${packages[0]}) | 打开 DMG，把 Agent Cook Desktop 拖到「应用程序」。 |
| [Windows 11 · x64]($prefix/${packages[1]}) | 双击 EXE，在开始菜单打开应用。 |
| [Ubuntu 24.04 · x64]($prefix/${packages[2]}) | 用软件安装器打开 DEB，点击「安装」。 |

在聊天框的模型旁可切换推理档位，也能在「设置与连接 → 模型、密钥与运行环境」按模型保存偏好。支持模型默认、Low、Medium、High 和 XHigh，选项随模型而定。选择模型默认会保留原有行为。

在「账号与连接」统一管理 Gmail、Google 日历和 GitHub。可按自定义规则每 1 或 2 小时筛选新消息，通过桌面通知查看摘要。

首次打开或在「设置与连接 → 模型、密钥与运行环境」选择 ChatGPT 套餐、OpenAI API Key 或 OpenRouter。使用 ChatGPT 登录后需授权套餐用量，可在聊天框旁管理用量。API 密钥与套餐分别计费，不自动切换。已有 OpenRouter 配置继续有效，生图仍走 OpenRouter。无需克隆仓库、安装 CLI 或部署服务。首次准备文件处理工具需要联网。

**Mac 预览版使用临时签名，未经 Apple 公证。Windows 预览版未签名。** 系统仍可能阻止打开。请保留系统安全设置。若旧版提示「已损坏」，请用本版替换旧应用。

[SHA-256 校验值]($prefix/SHA256SUMS.txt) · [对应源码](https://github.com/$GITHUB_REPOSITORY/commit/$GITHUB_SHA)
EOF
echo "tag=$tag" >> "$GITHUB_OUTPUT"
echo "version=$version" >> "$GITHUB_OUTPUT"
