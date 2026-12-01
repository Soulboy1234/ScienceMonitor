"""Exercise deployment entrypoints without changing host installations."""
from pathlib import Path
import os
import shutil
import subprocess


ROOT = Path(__file__).resolve().parents[1]
FAKE_PYTHON = '''#!/bin/bash
printf '%s|%s|%s|%s\\n' "$*" "$PIP_CACHE_DIR" "$PLAYWRIGHT_BROWSERS_PATH" "$PIP_REQUIRE_VIRTUALENV" >> "$AUDIT_LOG"
if [[ "$1 $2" == "-m venv" ]]; then
  mkdir -p "$3/bin"
  cp "$0" "$3/bin/python"
fi
if [[ "$1 $2 $3" == "-m playwright install" && "$FAIL_BROWSER" == 1 ]]; then
  exit 7
fi
exit 0
'''


def setup_project(tmp_path):
    root = tmp_path / 'project with spaces'
    (root / 'scripts').mkdir(parents=True)
    for name in ('bootstrap_local_env.sh', 'run_science_monitor.sh'):
        shutil.copy2(ROOT / 'scripts' / name, root / 'scripts' / name)
    python = root / 'data/runtime/python312/bin/python3'
    python.parent.mkdir(parents=True)
    python.write_text(FAKE_PYTHON)
    python.chmod(0o755)
    env = {k: v for k, v in os.environ.items()
           if k not in ('PYTHON', 'PLAYWRIGHT_BROWSERS_PATH', 'FAIL_BROWSER')}
    env['AUDIT_LOG'] = str(root / 'calls.log')
    return root, env


def run(root, env, name='bootstrap_local_env.sh'):
    return subprocess.run(['bash', str(root / 'scripts' / name)], env=env,
                          text=True, capture_output=True)


def test_bootstrap_local_install_and_repeat_does_not_recreate_venv(tmp_path):
    root, env = setup_project(tmp_path)
    assert run(root, env).returncode == 0
    external = tmp_path / 'external-pdf-tool'
    external.write_text('leave this system tool intact')
    tool = root / '.venv/bin/pdftotext'
    tool.unlink()
    tool.symlink_to(external)
    env['PATH'] = str(root / '.venv/bin') + os.pathsep + env['PATH']
    assert run(root, env).returncode == 0
    calls = (root / 'calls.log').read_text().splitlines()
    assert sum(line.startswith('-m venv ') for line in calls) == 1
    installs = [line for line in calls if line.startswith('-m pip ') or line.startswith('-m playwright ')]
    assert installs and all(f'|{root}/tmp/pip-cache|{root}/tmp/playwright-browsers|true' in line for line in installs)
    assert external.read_text() == 'leave this system tool intact'
    assert not tool.is_symlink()
    assert str(root / 'scripts/pdftotext_wrapper.py') in tool.read_text()


def test_bootstrap_browser_failure_is_not_reported_as_ready(tmp_path):
    root, env = setup_project(tmp_path)
    env['FAIL_BROWSER'] = '1'
    result = run(root, env)
    assert result.returncode == 7
    assert 'Local environment is ready' not in result.stdout


def test_invalid_explicit_python_fails_before_install(tmp_path):
    root, env = setup_project(tmp_path)
    env['PYTHON'] = '/usr/bin/false'
    result = run(root, env)
    assert result.returncode != 0
    assert '3.10–3.12' in result.stderr
    assert not (root / '.venv').exists()


def test_broken_venv_is_preserved(tmp_path):
    root, env = setup_project(tmp_path)
    venv = root / '.venv'
    venv.mkdir()
    marker = venv / 'old-environment'
    marker.write_text('backup required')
    result = run(root, env)
    assert result.returncode != 0
    assert marker.read_text() == 'backup required'
    assert 'Back it up' in result.stderr


def test_runner_and_bootstrap_preserve_browser_override(tmp_path):
    root, env = setup_project(tmp_path)
    env['PLAYWRIGHT_BROWSERS_PATH'] = str(tmp_path / 'custom browsers')
    assert run(root, env).returncode == 0
    assert run(root, env, 'run_science_monitor.sh').returncode == 0
    assert env['PLAYWRIGHT_BROWSERS_PATH'] in (root / 'calls.log').read_text().splitlines()[-1]
    del env['PLAYWRIGHT_BROWSERS_PATH']
    assert run(root, env, 'run_science_monitor.sh').returncode == 0
    assert str(root / 'tmp/playwright-browsers') in (root / 'calls.log').read_text().splitlines()[-1]
