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

## 本版更新

- 普通会话按轮保存任务进度。遇到网络错误、手动停止或重启应用后，回到原会话点击「继续执行」，也可以直接补充要求。
- 自动恢复原任务、对话摘要、工具结果和已保存的工作文件。新上传的同名附件优先。旧版任务可以找回原始要求和仍在本机的资料，已清理的草稿无法补回。
- 恢复时不会自动重放中断的工具调用。对之前已发出的相同外部工具请求增加重复检测，发布仍需单独确认。
- 三个平台的安装包均附有校验值。Python SDK 沿用 0.1.0.dev11。

**Mac 预览版使用临时签名，未经 Apple 公证。Windows 预览版未签名。** 系统仍可能阻止打开。请保留系统安全设置。若旧版提示「已损坏」，请用本版替换旧应用。

[SHA-256 校验值]($prefix/SHA256SUMS.txt) · [对应源码](https://github.com/$GITHUB_REPOSITORY/commit/$GITHUB_SHA)
EOF
echo "tag=$tag" >> "$GITHUB_OUTPUT"
echo "version=$version" >> "$GITHUB_OUTPUT"
