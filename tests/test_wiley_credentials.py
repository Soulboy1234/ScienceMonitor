"""Exercise only simulated credentials. Never consult the local login keychain."""
from io import BytesIO
from pathlib import Path
import subprocess
from types import SimpleNamespace

import pytest

from sciencemonitor import wiley_tdm as wiley
from sciencemonitor.publisher_browser import BrowserFailure


DUMMY_TOKEN = "00000000-0000-4000-8000-000000000000"


@pytest.fixture
def keychain(monkeypatch):
    calls = []
    def lookup(args, **kwargs):
        calls.append((args, kwargs))
        return subprocess.CompletedProcess(args, 0, (DUMMY_TOKEN + "\n").encode() if "-w" in args else None)

    monkeypatch.setattr(wiley, "platform", "darwin")
    monkeypatch.setattr(subprocess, "run", lookup)
    monkeypatch.delenv(wiley.TOKEN_ENV, raising=False)
    return calls


def test_keychain_presence_and_fetch_use_different_permissions(keychain, monkeypatch, capsys):
    assert wiley.configured() is True
    (args, options), = keychain
    assert args == ["/usr/bin/security", "find-generic-password", "-s", "ScienceMonitor Wiley TDM", "-a", "weekly-report"]
    assert options["stdout"] == options["stderr"] == options["stdin"] == subprocess.DEVNULL
    with pytest.raises(BrowserFailure, match="wiley_manual"):
        wiley.WileyTDM().fetch("10.9999/unknown", 30.)
    assert len(keychain) == 1

    def verify(req, timeout):
        assert req.full_url == wiley.BASE + "10.1029%2FABC"
        assert DUMMY_TOKEN in dict(req.header_items()).values()
        raise OSError("synthetic failure")

    monkeypatch.setattr(wiley, "send", verify)
    with pytest.raises(BrowserFailure, match="http_error"):
        wiley.WileyTDM().fetch("10.1029/abc", 30.)
    assert len(keychain) == 2
    cmd, kwargs = keychain[-1]
    assert cmd == [*args, "-w"]
    assert kwargs["stdout"] == subprocess.PIPE and kwargs["stderr"] == subprocess.DEVNULL
    assert kwargs["timeout"] > 0 and kwargs["check"] and not kwargs.get("shell")
    assert capsys.readouterr() == ("", "")


def test_explicit_override_including_off_and_non_mac(keychain, monkeypatch):
    for override in ("test-override", "", " "):
        monkeypatch.setenv(wiley.TOKEN_ENV, override)
        assert wiley.configured() is bool(override.strip())
        assert wiley._credential(reveal=True) == override.strip()
    monkeypatch.delenv(wiley.TOKEN_ENV)
    monkeypatch.setattr(wiley, "platform", "linux")
    assert not wiley.configured()
    assert not keychain


@pytest.mark.parametrize("failure", [OSError(), subprocess.TimeoutExpired("security", 2),
                                    subprocess.CalledProcessError(44, "security", b"private")])
def test_keychain_missing_denied_or_stalled(keychain, monkeypatch, failure, capsys):
    def fail(*args, **kwargs):
        raise failure
    monkeypatch.setattr(subprocess, "run", fail)
    assert not wiley.configured()
    assert not wiley._credential(reveal=True)
    assert capsys.readouterr() == ("", "")


@pytest.mark.parametrize("raw", [b"", b"not-a-Wiley-token", b"not\nsafe", b"\xff\x01"])
def test_malformed_keychain_value_stops_before_network(keychain, monkeypatch, raw):
    monkeypatch.setattr(subprocess, "run", lambda *args, **kwargs: SimpleNamespace(stdout=raw))
    monkeypatch.setattr(wiley, "send", lambda *args, **kwargs: pytest.fail("no request permitted"))
    service = wiley.WileyTDM()
    with pytest.raises(BrowserFailure, match="tdm_token"):
        service.fetch("10.1029/abc", 30.)
    assert service.disabled == "tdm_token"


def test_explicit_token_error_on_forbidden_still_stops_batch(monkeypatch):
    def deny(req, timeout):
        raise wiley.HTTPError(req.full_url, 403, "denied", {}, BytesIO(b"TDM Client Token is invalid"))
    monkeypatch.setenv(wiley.TOKEN_ENV, DUMMY_TOKEN)
    monkeypatch.setattr(wiley, "send", deny)
    service = wiley.WileyTDM()
    with pytest.raises(BrowserFailure, match="tdm_token"):
        service.fetch("10.1029/abc", 30.)
    assert service.disabled == "tdm_token"


def test_setup_keeps_password_out_of_arguments():
    script = Path(__file__).resolve().parents[1] / "scripts" / "configure_wiley_tdm.command"
    content = script.read_text()
    assert script.stat().st_mode & 0o100
    assert '-s "ScienceMonitor Wiley TDM" -a "weekly-report"' in content
    assert "add-generic-password" in content and " -w\n" in content
    assert " -A " not in content and " -U " not in content
    assert "pbpaste" not in content and " -g " not in content
