from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys


ROOT = Path(__file__).resolve().parents[1]
INSTALLER = ROOT / "scripts" / "installer" / "macos" / "install_sciencemonitor.sh"
CONFIGURE = ROOT / "scripts" / "installer" / "macos" / "configure_install.py"
BUILDER = ROOT / "scripts" / "build_macos_installer.sh"


def _project_config(analysis: dict) -> str:
    return (
        "# Project config\n\n"
        "## Sync: config/runtime.json\n```json\n{}\n```\n\n"
        "## Sync: config/analysis.json\n```json\n"
        + json.dumps(analysis, ensure_ascii=False, indent=2)
        + "\n```\n\n"
        "## Sync: config/paths.json\n```json\n{}\n```\n"
    )


def test_configure_install_updates_json_and_project_config(tmp_path: Path) -> None:
    project = tmp_path / "project"
    (project / "config").mkdir(parents=True)
    analysis = {"provider": "codex_local", "ollama_api": {"model": "private:model"}}
    (project / "config" / "analysis.json").write_text(json.dumps(analysis), encoding="utf-8")
    (project / "PROJECT_CONFIG.md").write_text(_project_config(analysis), encoding="utf-8")

    subprocess.run(
        [sys.executable, str(CONFIGURE), "--project-root", str(project), "--model", "qwen3:8b"],
        check=True,
    )

    installed = json.loads((project / "config" / "analysis.json").read_text(encoding="utf-8"))
    assert installed["provider"] == "ollama_api"
    assert installed["ollama_api"]["model"] == "qwen3:8b"
    markdown = (project / "PROJECT_CONFIG.md").read_text(encoding="utf-8")
    assert '"model": "qwen3:8b"' in markdown
    assert '"model": "private:model"' not in markdown


def test_builder_stages_clean_payload_and_packaged_model(tmp_path: Path) -> None:
    output = tmp_path / "dist"
    env = dict(os.environ)
    env["SCIENCEMONITOR_INSTALL_MODEL"] = "qwen3:4b"
    result = subprocess.run(
        [
            "bash",
            str(BUILDER),
            "--version",
            "test/1",
            "--output-dir",
            str(output),
            "--stage-only",
        ],
        cwd=ROOT,
        env=env,
        text=True,
        capture_output=True,
    )
    assert result.returncode == 0, result.stderr
    stage = output / "ScienceMonitor-test-1-macOS"
    payload = stage / "payload" / "ScienceMonitor"
    assert (stage / "安装 ScienceMonitor.command").stat().st_mode & 0o111
    assert (stage / "先读我.md").is_file()
    assert (stage / "默认模型.txt").read_text(encoding="utf-8").strip() == "qwen3:4b"
    assert (payload / "science_monitor.py").is_file()
    for excluded in (".git", ".venv", ".obsidian", "data", "log", "out", "tmp", "dist", "开发人工归档"):
        assert not (payload / excluded).exists()
    assert not (payload / "config" / "local.paths.json").exists()


def _write_executable(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    path.chmod(0o755)


def _minimal_payload(tmp_path: Path) -> Path:
    payload = tmp_path / "media" / "payload" / "ScienceMonitor"
    (payload / "config").mkdir(parents=True)
    (payload / "scripts" / "installer" / "macos").mkdir(parents=True)
    (payload / "scripts" / "launchers").mkdir(parents=True)
    (payload / "docs" / "user_guides").mkdir(parents=True)
    analysis = {"provider": "codex_local", "ollama_api": {"model": "private:model"}}
    (payload / "config" / "analysis.json").write_text(json.dumps(analysis), encoding="utf-8")
    (payload / "PROJECT_CONFIG.md").write_text(_project_config(analysis), encoding="utf-8")
    shutil.copy2(CONFIGURE, payload / "scripts" / "installer" / "macos" / CONFIGURE.name)
    for name in ("start_panel.sh", "stop_panel.sh", "启动操作面板.applescript", "关闭操作面板.applescript"):
        shutil.copy2(ROOT / "scripts" / "launchers" / name, payload / "scripts" / "launchers" / name)
    shutil.copy2(
        ROOT / "docs" / "user_guides" / "macos_installer_quick_start.md",
        payload / "docs" / "user_guides" / "macos_installer_quick_start.md",
    )
    _write_executable(
        payload / "scripts" / "bootstrap_local_env.sh",
        """#!/bin/bash
set -e
root="$(cd "$(dirname "$0")/.." && pwd)"
mkdir -p "$root/.venv/bin"
printf '#!/bin/bash\nexec "%s" "$@"\n' "$TEST_PYTHON" > "$root/.venv/bin/python"
chmod +x "$root/.venv/bin/python"
""",
    )
    _write_executable(payload / "scripts" / "run_science_monitor.sh", "#!/bin/bash\nexit 0\n")
    return payload


def _fake_commands(tmp_path: Path) -> tuple[Path, Path, Path, Path]:
    tools = tmp_path / "tools"
    ready_marker = tmp_path / "ollama-ready"
    curl = tools / "curl"
    _write_executable(
        curl,
        """#!/bin/bash
if [[ "$*" == *"/api/tags"* ]]; then
  if [[ "${INSTALL_OLLAMA:-0}" == 1 && ! -f "$READY_MARKER" ]]; then
    exit 7
  fi
  echo '{"models":[]}'
  exit 0
fi
if [[ "$*" == *"/api/pull"* ]]; then
  [[ "${FAIL_PULL:-0}" == 1 ]] && exit 22
  echo '{"status":"success"}'
  exit 0
fi
if [[ "$*" == *"Ollama-darwin.zip"* ]]; then
  while [[ $# -gt 0 ]]; do
    if [[ "$1" == "-o" ]]; then
      mkdir -p "$(dirname "$2")"
      : > "$2"
      exit 0
    fi
    shift
  done
fi
exit 2
""",
    )
    osacompile = tools / "osacompile"
    _write_executable(
        osacompile,
        """#!/bin/bash
while [[ $# -gt 0 ]]; do
  if [[ "$1" == "-o" ]]; then
    mkdir -p "$2"
    exit 0
  fi
  shift
done
exit 2
""",
    )
    ditto = tools / "ditto"
    _write_executable(
        ditto,
        """#!/bin/bash
if [[ "${1:-}" == "-x" && "${2:-}" == "-k" ]]; then
  mkdir -p "$4/Ollama.app"
  exit 0
fi
exec /usr/bin/ditto "$@"
""",
    )
    open_command = tools / "open"
    _write_executable(open_command, '#!/bin/bash\ntouch "$READY_MARKER"\n')
    return curl, osacompile, ditto, open_command


def _run_installer(
    tmp_path: Path,
    *,
    fail_pull: bool = False,
    install_ollama: bool = False,
) -> subprocess.CompletedProcess[str]:
    payload = _minimal_payload(tmp_path)
    media = payload.parents[1]
    installer = media / "安装 ScienceMonitor.command"
    shutil.copy2(INSTALLER, installer)
    installer.chmod(0o755)
    (media / "默认模型.txt").write_text("qwen3:4b\n", encoding="utf-8")
    curl, osacompile, ditto, open_command = _fake_commands(tmp_path)
    home = tmp_path / "home"
    ollama_app = home / "Applications" / "Ollama.app"
    if not install_ollama:
        ollama_app.mkdir(parents=True)
    env = dict(os.environ)
    env.update(
        {
            "HOME": str(home),
            "TEST_PYTHON": sys.executable,
            "SCIENCEMONITOR_INSTALL_ROOT": str(tmp_path / "install"),
            "SCIENCEMONITOR_LAUNCHER_DIR": str(tmp_path / "launchers"),
            "SCIENCEMONITOR_CURL_BIN": str(curl),
            "SCIENCEMONITOR_DITTO_BIN": str(ditto),
            "SCIENCEMONITOR_OPEN_BIN": str(open_command),
            "SCIENCEMONITOR_OSACOMPILE_BIN": str(osacompile),
            "SCIENCEMONITOR_OLLAMA_APP": str(ollama_app),
            "FAIL_PULL": "1" if fail_pull else "0",
            "INSTALL_OLLAMA": "1" if install_ollama else "0",
            "READY_MARKER": str(tmp_path / "ollama-ready"),
            "PATH": str(Path(sys.executable).parent) + os.pathsep + env.get("PATH", ""),
        }
    )
    return subprocess.run(["bash", str(installer)], env=env, text=True, capture_output=True)


def test_installer_configures_app_model_and_launchers(tmp_path: Path) -> None:
    result = _run_installer(tmp_path)
    assert result.returncode == 0, result.stdout + result.stderr
    app = tmp_path / "install" / "app"
    analysis = json.loads((app / "config" / "analysis.json").read_text(encoding="utf-8"))
    assert analysis["provider"] == "ollama_api"
    assert analysis["ollama_api"]["model"] == "qwen3:4b"
    launchers = tmp_path / "launchers"
    assert (launchers / "启动 ScienceMonitor.app").is_dir()
    assert (launchers / "关闭 ScienceMonitor.app").is_dir()
    assert (launchers / ".project-root").read_text(encoding="utf-8").strip() == str(app)
    assert "安装完成" in result.stdout


def test_installer_propagates_model_pull_failure(tmp_path: Path) -> None:
    result = _run_installer(tmp_path, fail_pull=True)
    assert result.returncode != 0
    assert not (tmp_path / "launchers" / "启动 ScienceMonitor.app").exists()


def test_installer_downloads_and_starts_ollama_when_missing(tmp_path: Path) -> None:
    result = _run_installer(tmp_path, install_ollama=True)
    assert result.returncode == 0, result.stdout + result.stderr
    assert (tmp_path / "home" / "Applications" / "Ollama.app").is_dir()
    assert (tmp_path / "ollama-ready").is_file()
    assert "正在从 Ollama 官方地址下载安装程序" in result.stdout


def test_installer_uses_official_ollama_download_and_uv_checksum() -> None:
    text = INSTALLER.read_text(encoding="utf-8")
    assert "https://ollama.com/download/Ollama-darwin.zip" in text
    assert "github.com/astral-sh/uv/releases/download" in text
    assert "shasum -a 256 -c" in text
    assert "api/pull" in text
    builder_text = BUILDER.read_text(encoding="utf-8")
    assert "diskutil image create from" in builder_text
    assert "hdiutil create" in builder_text
