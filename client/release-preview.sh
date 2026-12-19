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

从对话发起发布，在确认卡核对封面、文件和目标后，客户端会部署到 Cloudflare 并验证网址。默认不收录到作品展。也可以在原对话中要求收录已上线的作品，确认后客户端创建 PR，CI 通过后自动合并。退出客户端会暂停检查，重启后继续。

首次打开时连接 OpenRouter，选择支持工具调用的模型。无需克隆仓库、安装 CLI 或部署服务。首次准备文件处理工具需要联网。

**Mac 预览版使用临时签名，未经 Apple 公证。Windows 预览版未签名。** 系统仍可能阻止打开。请保留系统安全设置。若旧版提示「已损坏」，请用本版替换旧应用。

[SHA-256 校验值]($prefix/SHA256SUMS.txt) · [对应源码](https://github.com/$GITHUB_REPOSITORY/commit/$GITHUB_SHA)
EOF
echo "tag=$tag" >> "$GITHUB_OUTPUT"
echo "version=$version" >> "$GITHUB_OUTPUT"
