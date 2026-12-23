#!/bin/bash
# macOS security reads the secret twice directly from the controlling terminal.
set -eu
if [[ "$(uname -s)" != Darwin || ! -t 0 ]]; then
  printf '%s\n' "请在 Mac 上用终端打开此脚本。"
  exit 1
fi
item=(-s "ScienceMonitor Wiley TDM" -a "weekly-report")
if /usr/bin/security find-generic-password "${item[@]}" >/dev/null 2>&1; then
  printf '%s\n' "钥匙串已有 ScienceMonitor Wiley TDM。若要更换令牌，请在「钥匙串访问」中编辑原条目。"
  exit 0
fi
printf '%s\n' "ScienceMonitor · Wiley TDM 令牌" \
  "仅在确认有权使用 Wiley TDM 后继续。下方两次都请粘贴同一个令牌，每次按回车，输入内容不可见。" \
  "按 Control+C 可取消。请勿在普通命令行输入令牌。"
# The final -w requests a hidden prompt. Never append a password argument.
/usr/bin/security add-generic-password "${item[@]}" -w
printf '%s\n' "已保存到本机钥匙串。可关闭此窗口，回到周报面板刷新查看配置状态。"
