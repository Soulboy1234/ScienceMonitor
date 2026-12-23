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
def isolate_weekly_browser(monkeypatch):
    """No test should use a desktop login session, including via a real report."""
    from contextlib import asynccontextmanager
    from sciencemonitor import chrome_profile, weekly_chrome

    @asynccontextmanager
    async def offline():
        raise chrome_profile.BrowserFailure("browser_unavailable")
        yield

    monkeypatch.setattr(chrome_profile, "browser_context", offline)
    monkeypatch.setattr(weekly_chrome, "browser_context", offline)
