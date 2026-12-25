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

- 任务成功后，「执行记录」默认收起为一行，点击可逐轮查看工具调用。运行中和任务失败时默认展开。收起后仍可查看失败次数、补充要求和最终结果。
- 精简聊天输入框。收件箱和记忆中心移到侧栏顶部，工作流排在主菜单最后。技能和连接统一在「插件」管理，ChatGPT 套餐用量可从右上角「用量」查看。
- 使用 OpenAI API 时，可在「模型设置」选择当前项目可用的 GPT Image 模型。OpenRouter 继续使用自己的生图配置。ChatGPT 套餐模式隐藏生图选项，不会自动调用付费 API。
- 用量面板单列生图张数和服务商返回的图片 Token。Python SDK 支持按任务指定图像模型或关闭生图。

**Mac 预览版使用临时签名，未经 Apple 公证。Windows 预览版未签名。** 系统仍可能阻止打开。请保留系统安全设置。若旧版提示「已损坏」，请用本版替换旧应用。

[SHA-256 校验值]($prefix/SHA256SUMS.txt) · [对应源码](https://github.com/$GITHUB_REPOSITORY/commit/$GITHUB_SHA)
EOF
echo "tag=$tag" >> "$GITHUB_OUTPUT"
echo "version=$version" >> "$GITHUB_OUTPUT"
