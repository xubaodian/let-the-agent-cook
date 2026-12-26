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

- 不同会话可以同时运行，桌面端不设固定的并发上限。实际速度取决于设备资源和模型服务配额。
- 修复反复切换会话后进度空白的问题。切回时先显示已保存的进度，再补齐新记录。
- 任务中断后，在原会话输入「继续」或直接补充要求即可。保留此前的对话和工具结果，长对话压缩时也会原样保留尚未回应的要求。
- 同一会话可复用已安装的本地 Python 和 Node.js 依赖。重启后缓存仍有效时无需重新安装。
- 修复多个文件分批提交后整轮保存失败的问题。本地大文件可直接导出，超过自动恢复额度的文件仍可下载。旧版保存失败时已提交的文件如果还在本机，可从原会话找回。
- 三个平台的安装包均附有校验值。Python SDK 沿用 0.1.0.dev11。

**Mac 预览版使用临时签名，未经 Apple 公证。Windows 预览版未签名。** 系统仍可能阻止打开。请保留系统安全设置。若旧版提示「已损坏」，请用本版替换旧应用。

[SHA-256 校验值]($prefix/SHA256SUMS.txt) · [对应源码](https://github.com/$GITHUB_REPOSITORY/commit/$GITHUB_SHA)
EOF
echo "tag=$tag" >> "$GITHUB_OUTPUT"
echo "version=$version" >> "$GITHUB_OUTPUT"
