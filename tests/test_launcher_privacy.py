"""All authentication uses a synthetic state and stub transports, never a live panel."""
import importlib.util
import json
import re
import sys
import subprocess
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace

import pytest

from sciencemonitor import config_ui


SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
TOKEN = "synthetic-session-secret"
BASE = "http://127.0.0.1:8765/"
URL = BASE + "?token=" + TOKEN


@pytest.fixture
def launcher(monkeypatch, tmp_path):
    state = tmp_path / "state.json"
    state.write_text(json.dumps(dict(port=8765, token=TOKEN, url=URL)))
    monkeypatch.setenv("SCIENCEMONITOR_CONFIG_UI_STATE_PATH", str(state))
    monkeypatch.setenv("SCIENCEMONITOR_CONFIG_UI_LOG_PATH", str(tmp_path / "launcher.log"))
    spec = importlib.util.spec_from_file_location("launcher", SCRIPTS / "launch_config_ui.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, "_is_sciencemonitor_ui", lambda _: True)
    return module


@pytest.mark.parametrize("fail", [False, True])
def test_authenticated_browser_and_status_never_log_the_url(launcher, monkeypatch, capsys, fail):
    opened = []

    def browser(url):
        opened.append(url)
        if fail:
            raise RuntimeError("browser refused " + url)
        return True

    monkeypatch.setattr(launcher.webbrowser, "open", browser)
    assert launcher._launch_open() == 0
    assert launcher._status() == 0
    assert opened == [URL]
    out, err = capsys.readouterr()
    assert BASE in out
    assert TOKEN not in out + err + launcher.LOG_PATH.read_text()


def test_manual_address_only_available_on_an_interactive_terminal(launcher, monkeypatch, capsys):
    monkeypatch.setattr(sys.stdout, "isatty", lambda: True)
    assert launcher._launch() == 0
    assert capsys.readouterr().out.strip() == URL
    monkeypatch.setattr(launcher.webbrowser, "open", lambda _: True)
    assert launcher._launch_open() == 0
    assert TOKEN not in capsys.readouterr().out + launcher.LOG_PATH.read_text()


def test_launcher_exception_does_not_repeat_url(launcher, monkeypatch, capsys):
    def fail(*args):
        raise RuntimeError(URL)

    monkeypatch.setattr(launcher, "_choose_port", fail)
    assert launcher._launch() == 1
    out, err = capsys.readouterr()
    assert "RuntimeError" in err
    assert TOKEN not in out + err + launcher.LOG_PATH.read_text()


def test_spawn_uses_the_same_state_path_even_with_default_environment(launcher, monkeypatch):
    child = {}
    monkeypatch.delenv("SCIENCEMONITOR_CONFIG_UI_STATE_PATH")
    monkeypatch.setattr(launcher.subprocess, "Popen", lambda *args, **kwargs: child.update(kwargs))
    launcher._spawn_server(8765)
    assert child["env"]["SCIENCEMONITOR_CONFIG_UI_STATE_PATH"] == str(launcher.STATE_PATH)


@pytest.mark.parametrize("fail", [False, True])
def test_shutdown_sends_authenticated_header_without_query_or_token_in_error(launcher, monkeypatch, fail):
    requests = []

    def stub(request, timeout):
        requests.append(request)
        if fail:
            raise RuntimeError("caller included " + TOKEN)
        return BytesIO(b"")

    monkeypatch.setattr(launcher, "urlopen", stub)
    monkeypatch.setattr(launcher, "_is_sciencemonitor_ui", lambda _: False)
    assert launcher._request_shutdown(8765) is not fail
    request, = requests
    assert request.full_url == BASE + "shutdown-ui"
    assert request.get_method() == "POST"
    handler = SimpleNamespace(headers=dict(request.header_items()))
    assert config_ui._request_has_valid_token(handler, config_ui.urlparse(request.full_url), TOKEN)
    assert not config_ui._request_has_valid_token(handler, config_ui.urlparse(request.full_url), "wrong")
    if fail:
        assert TOKEN not in launcher.LOG_PATH.read_text()


@pytest.mark.parametrize("browser", ["success", "exception", "disabled", "declined"])
@pytest.mark.parametrize("interactive", [True, False])
def test_server_auth_link_only_for_interactive_manual_mode(monkeypatch, capsys, tmp_path, browser, interactive):
    opened, state = [], {}

    def launch(url):
        opened.append(url)
        if browser == "exception":
            raise RuntimeError(url)
        return browser != "declined"

    monkeypatch.setattr(sys.stdout, "isatty", lambda: interactive)
    server = SimpleNamespace(serve_forever=lambda: None, server_close=lambda: None)
    monkeypatch.setattr(config_ui, "ThreadingHTTPServer", lambda *_: server)
    monkeypatch.setattr(config_ui.secrets, "token_urlsafe", lambda _: TOKEN)
    monkeypatch.setattr(config_ui, "write_config_ui_runtime_state", lambda _, **kwargs: state.update(kwargs))
    monkeypatch.setattr(config_ui, "clear_config_ui_runtime_state", lambda _: None)
    monkeypatch.setattr(config_ui.webbrowser, "open", launch)
    config_ui.serve_config_ui(tmp_path, open_browser=browser != "disabled")
    assert state["url"] == URL and state["token"] == TOKEN
    assert opened == ([] if browser == "disabled" else [URL])
    out, err = capsys.readouterr()
    assert BASE in out and TOKEN not in err
    assert (TOKEN in out) == (interactive and browser == "disabled")
    assert ("Browser launch failed" in out) == (browser in {"exception", "declined"})


def shell_function(text, name):
    return re.search(rf"^{name}\(\) \{{.*?^}}", text, re.M | re.S)[0]


def trace_guard(text):
    guard = text.splitlines()[1]
    assert guard == "set +x"
    return guard + "\n"


def test_shell_shutdown_keeps_bearer_out_of_arguments_and_xtrace():
    text = (SCRIPTS / "launchers" / "stop_panel.sh").read_text()
    shutdown = shell_function(text, "request_shutdown").replace("/usr/bin/curl", "stub")
    assert "/usr/bin/curl" not in shutdown
    script = trace_guard(text) + """
HOST=127.0.0.1
read_state_field() { echo "$TEST_TOKEN"; }
stub() {
  [[ "$*" != *"$TEST_TOKEN"* && "$*" == *"--header @-"* ]] || return 1
  [[ "$*" == *"-X POST"* && "$*" == *"/shutdown-ui" ]] || return 1
  read -r header && [ "$header" = "Authorization: Bearer $TEST_TOKEN" ]
}
""" + shutdown + "\nrequest_shutdown 8765"
    result = subprocess.run(["/bin/bash", "-x", "-c", script], env={"TEST_TOKEN": TOKEN},
                            capture_output=True, text=True, stdin=subprocess.DEVNULL)
    assert result.returncode == 0
    assert TOKEN not in result.stdout + result.stderr


@pytest.mark.parametrize("ok", [0, 1])
def test_shell_open_logs_only_port_on_success_or_failure(ok):
    text = (SCRIPTS / "launchers" / "start_panel.sh").read_text()
    tail = text[text.index('URL="$(read_state_field url'):]
    assert "spawn_server" not in tail
    script = trace_guard(text) + """
PORT=8765
HOST=127.0.0.1
log() { echo "$1"; }
read_state_field() { echo "$TEST_URL"; }
open_url() { [ "$1" = "$TEST_URL" ] || exit 9; return "$TEST_RESULT"; }
show_manual_open() { echo manual; }
""" + tail
    result = subprocess.run(["/bin/bash", "-x", "-c", script], env={"TEST_URL": URL, "TEST_RESULT": str(ok)},
                            capture_output=True, text=True, check=True)
    assert TOKEN not in result.stdout + result.stderr
    assert "8765" in result.stdout
    assert ("manual" in result.stdout) == bool(ok)


def test_launcher_new_and_existing_logs_are_private(launcher):
    launcher._log("first")
    assert launcher.LOG_PATH.stat().st_mode & 0o777 == 0o600
    launcher.LOG_PATH.chmod(0o644)
    launcher._log("reused")
    assert launcher.LOG_PATH.stat().st_mode & 0o777 == 0o600


@pytest.mark.parametrize("name", ["start_panel", "stop_panel"])
def test_shell_log_permissions(tmp_path, name):
    text = (SCRIPTS / "launchers" / (name+".sh")).read_text()
    setup = text.split("timestamp()")[0]
    for _ in range(2):
        subprocess.run(["/bin/bash", "-c", setup], env={"HOME":str(tmp_path), "SCIENCEMONITOR_PROJECT_ROOT":str(tmp_path)}, check=True)
        log=tmp_path/"Library/Application Support/ScienceMonitorLauncher/config_ui_launcher.log"
        assert log.stat().st_mode & 0o777 == 0o600
        log.chmod(0o644)
