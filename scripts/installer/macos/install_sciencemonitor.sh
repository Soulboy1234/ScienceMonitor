#!/bin/bash

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SOURCE_ROOT="${SCIENCEMONITOR_INSTALL_SOURCE:-$SCRIPT_DIR/payload/ScienceMonitor}"
INSTALL_ROOT="${SCIENCEMONITOR_INSTALL_ROOT:-$HOME/Library/Application Support/ScienceMonitor}"
APP_ROOT="$INSTALL_ROOT/app"
LAUNCHER_ROOT="${SCIENCEMONITOR_LAUNCHER_DIR:-$HOME/Applications/ScienceMonitor}"
PACKAGED_MODEL="qwen3:8b"
if [[ -f "$SCRIPT_DIR/默认模型.txt" ]]; then
  IFS= read -r PACKAGED_MODEL < "$SCRIPT_DIR/默认模型.txt"
fi
MODEL="${SCIENCEMONITOR_INSTALL_MODEL:-$PACKAGED_MODEL}"
OLLAMA_API_BASE="${SCIENCEMONITOR_OLLAMA_API_BASE:-http://127.0.0.1:11434}"
OLLAMA_DOWNLOAD_URL="${SCIENCEMONITOR_OLLAMA_DOWNLOAD_URL:-https://ollama.com/download/Ollama-darwin.zip}"
UV_VERSION="${SCIENCEMONITOR_UV_VERSION:-0.9.18}"

CURL_BIN="${SCIENCEMONITOR_CURL_BIN:-/usr/bin/curl}"
DITTO_BIN="${SCIENCEMONITOR_DITTO_BIN:-/usr/bin/ditto}"
OPEN_BIN="${SCIENCEMONITOR_OPEN_BIN:-/usr/bin/open}"
OSACOMPILE_BIN="${SCIENCEMONITOR_OSACOMPILE_BIN:-/usr/bin/osacompile}"

mkdir -p "$INSTALL_ROOT" "$LAUNCHER_ROOT"
LOG_PATH="$INSTALL_ROOT/install.log"
exec > >(tee -a "$LOG_PATH") 2>&1

log() {
  printf '[ScienceMonitor] %s\n' "$1"
}

fail() {
  log "安装失败：${1}"
  log "日志位置：${LOG_PATH}"
  exit 1
}

supports_python() {
  "$1" - <<'PY' >/dev/null 2>&1
import sys
raise SystemExit(0 if (3, 10) <= sys.version_info < (3, 13) else 1)
PY
}

validate_inputs() {
  [[ "$(uname -s)" == "Darwin" ]] || fail "当前安装包仅支持 macOS。"
  [[ -d "$SOURCE_ROOT" ]] || fail "安装包不完整，缺少 payload/ScienceMonitor。"
  [[ "$MODEL" =~ ^[A-Za-z0-9._:/-]+$ ]] || fail "模型名称包含不支持的字符：${MODEL}"
  [[ -x "$CURL_BIN" ]] || fail "找不到 curl：${CURL_BIN}"
  [[ -x "$DITTO_BIN" ]] || fail "找不到 ditto：${DITTO_BIN}"
}

preflight_resources() {
  local free_kb memory_bytes
  free_kb="$(/bin/df -Pk "$INSTALL_ROOT" 2>/dev/null | /usr/bin/awk 'NR == 2 {print $4}')"
  if [[ "$free_kb" =~ ^[0-9]+$ ]] && (( free_kb < 12582912 )); then
    log "提示：当前可用磁盘空间少于 12 GB，模型和浏览器组件可能无法完整安装。"
  fi
  memory_bytes="$(/usr/sbin/sysctl -n hw.memsize 2>/dev/null || echo 0)"
  if [[ "$memory_bytes" =~ ^[0-9]+$ ]] && (( memory_bytes > 0 && memory_bytes < 17179869184 )); then
    log "提示：当前内存少于 16 GB，默认 8B 模型运行速度或稳定性可能受限。"
  fi
}

copy_application() {
  log "正在安装程序文件……"
  mkdir -p "$APP_ROOT"
  "$DITTO_BIN" "$SOURCE_ROOT" "$APP_ROOT"
  chmod +x "$APP_ROOT/scripts/bootstrap_local_env.sh" "$APP_ROOT/scripts/run_science_monitor.sh"
}

download_uv() {
  local machine target archive checksum temp_root
  machine="$(uname -m)"
  case "$machine" in
    arm64) target="aarch64-apple-darwin" ;;
    x86_64) target="x86_64-apple-darwin" ;;
    *) fail "不支持的 Mac 处理器架构：${machine}" ;;
  esac

  temp_root="$(mktemp -d "$INSTALL_ROOT/uv-download.XXXXXX")"
  archive="$temp_root/uv-$target.tar.gz"
  checksum="$archive.sha256"
  log "正在下载独立 Python 环境管理器 uv ${UV_VERSION}……"
  "$CURL_BIN" -fL --retry 3 --connect-timeout 20 \
    "https://github.com/astral-sh/uv/releases/download/$UV_VERSION/uv-$target.tar.gz" \
    -o "$archive"
  "$CURL_BIN" -fL --retry 3 --connect-timeout 20 \
    "https://github.com/astral-sh/uv/releases/download/$UV_VERSION/uv-$target.tar.gz.sha256" \
    -o "$checksum"
  (
    cd "$temp_root"
    /usr/bin/shasum -a 256 -c "$(basename "$checksum")"
    /usr/bin/tar -xzf "$(basename "$archive")"
  )
  mkdir -p "$INSTALL_ROOT/tools"
  "$DITTO_BIN" "$temp_root/uv-$target/uv" "$INSTALL_ROOT/tools/uv"
  chmod +x "$INSTALL_ROOT/tools/uv"
  rm -rf "$temp_root"
}

prepare_python() {
  local python_bin=""
  if [[ -x "$APP_ROOT/data/runtime/python312/bin/python3" ]] && supports_python "$APP_ROOT/data/runtime/python312/bin/python3"; then
    python_bin="$APP_ROOT/data/runtime/python312/bin/python3"
  elif command -v python3 >/dev/null 2>&1 && supports_python "$(command -v python3)"; then
    python_bin="$(command -v python3)"
  else
    [[ -x "$INSTALL_ROOT/tools/uv" ]] || download_uv
    export UV_CACHE_DIR="$INSTALL_ROOT/cache/uv"
    export UV_PYTHON_INSTALL_DIR="$INSTALL_ROOT/python"
    log "正在安装用户级 Python 3.12……"
    "$INSTALL_ROOT/tools/uv" python install 3.12
    python_bin="$("$INSTALL_ROOT/tools/uv" python find 3.12)"
  fi

  log "正在创建 Python 虚拟环境并安装依赖……"
  PYTHON="$python_bin" "$APP_ROOT/scripts/bootstrap_local_env.sh"
}

configure_application() {
  log "正在配置 Ollama provider 和模型 ${MODEL}……"
  "$APP_ROOT/.venv/bin/python" \
    "$APP_ROOT/scripts/installer/macos/configure_install.py" \
    --project-root "$APP_ROOT" \
    --model "$MODEL"
}

ollama_is_ready() {
  "$CURL_BIN" -fsS --max-time 2 "$OLLAMA_API_BASE/api/tags" >/dev/null 2>&1
}

find_ollama_app() {
  local candidate
  if [[ -n "${SCIENCEMONITOR_OLLAMA_APP+x}" ]]; then
    [[ -d "$SCIENCEMONITOR_OLLAMA_APP" ]] && printf '%s\n' "$SCIENCEMONITOR_OLLAMA_APP"
    [[ -d "$SCIENCEMONITOR_OLLAMA_APP" ]]
    return
  fi
  for candidate in "/Applications/Ollama.app" "$HOME/Applications/Ollama.app"; do
    if [[ -n "$candidate" && -d "$candidate" ]]; then
      printf '%s\n' "$candidate"
      return 0
    fi
  done
  return 1
}

install_ollama() {
  local temp_root zip_path app_source
  temp_root="$(mktemp -d "$INSTALL_ROOT/ollama-download.XXXXXX")"
  zip_path="$temp_root/Ollama-darwin.zip"
  log "正在从 Ollama 官方地址下载安装程序……"
  "$CURL_BIN" -fL --retry 3 --connect-timeout 20 "$OLLAMA_DOWNLOAD_URL" -o "$zip_path"
  "$DITTO_BIN" -x -k "$zip_path" "$temp_root/unpacked"
  app_source="$temp_root/unpacked/Ollama.app"
  [[ -d "$app_source" ]] || fail "Ollama 下载包中没有找到 Ollama.app。"
  mkdir -p "$HOME/Applications"
  "$DITTO_BIN" "$app_source" "$HOME/Applications/Ollama.app"
  rm -rf "$temp_root"
  OLLAMA_APP_RESULT="$HOME/Applications/Ollama.app"
}

start_ollama() {
  local ollama_app=""
  if ollama_is_ready; then
    log "Ollama 服务已经运行。"
    return 0
  fi
  ollama_app="$(find_ollama_app || true)"
  if [[ -z "$ollama_app" ]]; then
    OLLAMA_APP_RESULT=""
    install_ollama
    ollama_app="$OLLAMA_APP_RESULT"
  fi
  log "正在启动 Ollama……"
  "$OPEN_BIN" "$ollama_app"
  for _ in $(seq 1 60); do
    if ollama_is_ready; then
      return 0
    fi
    sleep 1
  done
  fail "Ollama 在 60 秒内没有启动，请手动打开 Ollama 后重新运行安装器。"
}

pull_model() {
  local payload
  payload="{\"name\":\"$MODEL\",\"stream\":true}"
  log "正在下载模型 ${MODEL}；耗时取决于网络和模型大小……"
  "$CURL_BIN" --no-buffer -fS -X POST \
    "$OLLAMA_API_BASE/api/pull" \
    -H 'Content-Type: application/json' \
    --data "$payload"
  printf '\n'
}

install_launchers() {
  log "正在创建启动入口……"
  "$DITTO_BIN" "$APP_ROOT/scripts/launchers/start_panel.sh" "$LAUNCHER_ROOT/start_panel.sh"
  "$DITTO_BIN" "$APP_ROOT/scripts/launchers/stop_panel.sh" "$LAUNCHER_ROOT/stop_panel.sh"
  chmod +x "$LAUNCHER_ROOT/start_panel.sh" "$LAUNCHER_ROOT/stop_panel.sh"
  printf '%s\n' "$APP_ROOT" > "$LAUNCHER_ROOT/.project-root"

  rm -rf "$LAUNCHER_ROOT/启动 ScienceMonitor.app" "$LAUNCHER_ROOT/关闭 ScienceMonitor.app"
  "$OSACOMPILE_BIN" -o "$LAUNCHER_ROOT/启动 ScienceMonitor.app" \
    "$APP_ROOT/scripts/launchers/启动操作面板.applescript"
  "$OSACOMPILE_BIN" -o "$LAUNCHER_ROOT/关闭 ScienceMonitor.app" \
    "$APP_ROOT/scripts/launchers/关闭操作面板.applescript"
  "$DITTO_BIN" "$APP_ROOT/docs/user_guides/macos_installer_quick_start.md" \
    "$LAUNCHER_ROOT/首次使用说明.md"
}

verify_install() {
  log "正在执行安装后自检……"
  "$APP_ROOT/scripts/run_science_monitor.sh" doctor --consistency-only
  ollama_is_ready || fail "Ollama 服务自检失败。"
}

show_tutorial() {
  "$OPEN_BIN" "$LAUNCHER_ROOT/首次使用说明.md" >/dev/null 2>&1 || true
  "$OPEN_BIN" "$LAUNCHER_ROOT" >/dev/null 2>&1 || true
}

main() {
  validate_inputs
  preflight_resources
  log "安装日志：${LOG_PATH}"
  copy_application
  prepare_python
  configure_application
  start_ollama
  pull_model
  install_launchers
  verify_install
  show_tutorial
  log "安装完成。请双击 ${LAUNCHER_ROOT}/启动 ScienceMonitor.app"
}

main "$@"
