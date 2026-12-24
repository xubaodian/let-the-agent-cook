#!/usr/bin/env bash
# Prepare the three desktop packages and the standalone Python SDK. Never publish updater metadata in a preview.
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
sdk=(packages/agent_cook_sdk-*.whl)
[[ ${#sdk[@]} == 1 && -s "${sdk[0]}" && ! -L "${sdk[0]}" ]]
wheel="${sdk[0]##*/}"
packages+=("$wheel")
cd packages
sha256sum "${packages[@]}" > SHA256SUMS.txt
cat > ../preview.md <<EOF
## 下载 Agent Cook 桌面预览版

| 系统 | 安装 |
| --- | --- |
| [macOS · Apple Silicon]($prefix/${packages[0]}) | 打开 DMG，把 Agent Cook Desktop 拖到「应用程序」。 |
| [Windows 11 · x64]($prefix/${packages[1]}) | 双击 EXE，在开始菜单打开应用。 |
| [Ubuntu 24.04 · x64]($prefix/${packages[2]}) | 用软件安装器打开 DEB，点击「安装」。 |

[下载 Python SDK]($prefix/$wheel) · [查看使用示例](https://github.com/$GITHUB_REPOSITORY/blob/$GITHUB_SHA/agent/sdk/README.md)

左侧「插件」集中管理 Gmail、Google Calendar、GitHub、Cloudflare、Google Drive 和 Google Tasks。技能与自定义插件包也在这里，MCP 服务可在「管理」中添加。普通对话和个人助理共用授权。Google 未预置桌面应用凭据时需首次导入 JSON，GitHub 设备码会自动复制。

在「个人助理 → 记忆」用一句话告诉助理哪些消息值得提醒。发布到 Cloudflare 需确认，收录到 GitHub 作品展需要单独选择。

左下角「模型设置」可切换 ChatGPT、OpenAI API 和 OpenRouter。推理强度支持滑动选择，支持的档位随模型变化。已有配置保留，不自动切换计费方式。

**Mac 预览版使用临时签名，未经 Apple 公证。Windows 预览版未签名。** 系统仍可能阻止打开。请保留系统安全设置。若旧版提示「已损坏」，请用本版替换旧应用。

[SHA-256 校验值]($prefix/SHA256SUMS.txt) · [对应源码](https://github.com/$GITHUB_REPOSITORY/commit/$GITHUB_SHA)
EOF
echo "tag=$tag" >> "$GITHUB_OUTPUT"
echo "version=$version" >> "$GITHUB_OUTPUT"
