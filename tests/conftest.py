from __future__ import annotations

import os
import pathlib
import tempfile


ROOT = pathlib.Path(__file__).resolve().parents[1]
TEST_TMPDIR = pathlib.Path(os.environ.get("SCIENCEMONITOR_TEST_TMPDIR", ROOT / "tmp" / "pytest")).expanduser()
TEST_TMPDIR.mkdir(parents=True, exist_ok=True)
os.environ.setdefault("SCIENCEMONITOR_TEST_TMPDIR", str(TEST_TMPDIR))
os.environ["TMPDIR"] = str(TEST_TMPDIR)
tempfile.tempdir = str(TEST_TMPDIR)


# Some legacy rendering tests use the repository as their config source. Keep
# their generated assets outside a developer's configured Obsidian vault.
import pytest


@pytest.fixture(autouse=True)
def isolate_repository_output(monkeypatch, tmp_path):
    from sciencemonitor import config
    resolve_output = config.output_root
    def isolated_output(root=None):
        project = root or config.project_root()
        return tmp_path / 'repository-output' if project.resolve() == ROOT else resolve_output(root)
    monkeypatch.setattr(config, 'output_root', isolated_output)


@pytest.fixture(autouse=True)
def isolate_weekly_browser(monkeypatch, tmp_path):
    """No test uses real subscriptions, a desktop session or private downloads."""
    from sciencemonitor import publisher_browser, wiley_tdm

    def offline(url):
        raise publisher_browser.BrowserFailure("browser_unavailable")

    monkeypatch.setenv("SCIENCEMONITOR_CHROME_DOWNLOADS", str(tmp_path / "downloads"))
    monkeypatch.setenv(wiley_tdm.TOKEN_ENV, "")  # Explicit opt-out, including the macOS Keychain.
    monkeypatch.setattr(wiley_tdm, "_next", 0.)
    monkeypatch.setattr(publisher_browser, "open_chrome", offline)
