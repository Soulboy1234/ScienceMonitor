import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from sciencemonitor import weekly_chrome as chrome
from sciencemonitor.article_fetch import SummarySourceMaterial
from sciencemonitor.http import HTTPClient
from sciencemonitor.publisher_browser import open_chrome

DOI = "10.1029/2020ja012345"
PAPER = dict(doi=DOI, source_id="jgr_space_physics", url="https://doi.org/" + DOI, title="Polar observations", source_name="JGR")
ABSTRACT = SummarySourceMaterial(doi=DOI, title=PAPER["title"], abstract="text", summary_text="text", abstract_only=True)


def test_every_monitored_publisher_has_an_entry_and_safe_redirects():
    sources = json.loads((Path(__file__).parents[1] / "config/sources.json").read_text())
    assert {s["id"] for s in sources} == set(chrome.PUBLISHERS)
    for source in sources:
        row = dict(PAPER, source_id=source["id"])
        assert chrome.allowed(chrome.article_url(row), row["source_id"])
    assert chrome.article_url(PAPER).endswith("/doi/10.1029/2020JA012345")
    for url in ("file:///etc/hosts", "https://wiley.com.invalid", "https://user@wiley.com", "http://127.0.0.1", "https://evilwiley.com"):
        assert not chrome.allowed(url, "jgr_space_physics")


def test_only_once_and_preserve_abstract_on_failure(tmp_path, monkeypatch):
    calls = []
    def download(*args):
        calls.append(1)
        raise chrome.BrowserFailure("login_required")
    monkeypatch.setattr(chrome.WeeklyChrome, "_download", download)
    with chrome.WeeklyChrome(tmp_path) as session:
        for _ in range(2):
            assert session.upgrade(PAPER, ABSTRACT, HTTPClient()) == ABSTRACT
        assert session.results[DOI]["reason"] == "login_required"
        assert session.upgrade(dict(PAPER, doi="other"), SimpleNamespace(scientific_text="verified"), HTTPClient()).scientific_text
    assert len(calls) == 1


def test_invalid_pdf_never_replaces_existing_material(tmp_path, monkeypatch):
    monkeypatch.setattr(chrome.WeeklyChrome, "_download", lambda *args: b"<html>sign in</html>")
    with chrome.WeeklyChrome(tmp_path) as session:
        assert session.upgrade(PAPER, ABSTRACT, HTTPClient()) == ABSTRACT
        assert session.results[DOI]["reason"] == "invalid_pdf"
        assert not list(tmp_path.rglob("*.pdf"))


def test_respect_quota_before_navigation(tmp_path, monkeypatch):
    http = HTTPClient()
    http.source_policy.cooldowns[("agupubs.onlinelibrary.wiley.com", "doi")] = http.source_policy.clock()+120
    monkeypatch.setattr(chrome.WeeklyChrome, "_download", lambda *args: pytest.fail("no network"))
    with chrome.WeeklyChrome(tmp_path) as session:
        assert session.upgrade(PAPER, ABSTRACT, http) == ABSTRACT
        assert session.results[DOI]["reason"] == "skipped_cooldown"



def test_pdf_validation_identity_body_and_cache(tmp_path):
    import pymupdf
    from sciencemonitor.full_text_acquisition import cached_material
    from sciencemonitor.source_quality import UnusableDocument, quality_issues

    with pymupdf.open() as doc:
        for i in range(3):
            page = doc.new_page()
            title = ("Polar observations\n" + DOI + "\nIntroduction\n") if i == 0 else "Results\n"
            body = "".join(f"Event {i}-{j}: Polar ionosphere observations show a distinct peak.\n" for j in range(38))
            page.insert_text((24, 48), title + body, fontsize=9)
        pdf = doc.tobytes()
    with chrome.WeeklyChrome(tmp_path) as session:
        with pytest.raises(UnusableDocument, match="identity"):
            session._validated(dict(PAPER, doi="10.1029/other"), ABSTRACT, pdf)
        assert not list(tmp_path.rglob("*.pdf"))
        upgraded = session._validated(PAPER, ABSTRACT, pdf)
        assert upgraded.scientific_text and not upgraded.abstract_only
        cache = cached_material(tmp_path, DOI, PAPER["title"])
        assert cache["acquired_via"] == "weekly_chrome" and cache["pages_read"] == 3
        assert Path(cache["pdf_path"]).read_bytes() == pdf
    short = "引言\n观测\n结果\n太阳风"
    assert quality_issues(short) == "insufficient_body"
    assert not quality_issues(short + "研究发现了磁层的变化。" * 340)
    assert quality_issues("结果表明\n引言提及\n" + "研究发现了磁层的变化。" * 340) == "insufficient_body"


def test_browser_throttle_and_redaction():
    from sciencemonitor.publisher_browser import within_quota
    policy = HTTPClient().source_policy
    from urllib.error import HTTPError
    host = "agupubs.onlinelibrary.wiley.com"
    def reject(status):
        return lambda: (_ for _ in ()).throw(HTTPError("https://"+host, status, "", {"Retry-After":"3600"}, None))
    for n in range(3):
        with pytest.raises(HTTPError):
            policy.request(f"https://{host}/doi/{n}?signature=secret", reject(403))
    assert not within_quota(policy, host)
    with pytest.raises(HTTPError):
        policy.request(f"https://{host}/files/one?signature=secret", reject(429))
    assert policy.cooldowns[(host, "files")] - policy.clock() > 3590
    assert "secret" not in str(policy.diagnostics)


def test_browser_budget_and_busy_do_not_block_weekly(tmp_path, monkeypatch):
    def busy(*a):
        raise chrome.BrowserFailure("browser_unavailable")
    assert chrome.current_browser() is None
    with chrome.WeeklyChrome(tmp_path) as session:
        assert chrome.current_browser() is session
        monkeypatch.setattr(session, "_download", busy)
        assert session.upgrade(PAPER, ABSTRACT, HTTPClient()) is ABSTRACT
        assert session.results[DOI]["reason"] == "browser_unavailable"
        session.remaining = 0
        session.upgrade(dict(PAPER, doi="10.1029/other"), ABSTRACT, HTTPClient())
        assert session.results["10.1029/other"]["reason"] == "budget_exhausted"
    assert chrome.current_browser() is None


def test_ordinary_attempt_retained_with_separate_browser_diagnostics(tmp_path, monkeypatch):
    from sciencemonitor.full_text_acquisition import _attempt_path, _read_attempt
    from sciencemonitor.config_ui_diagnostics import _source_view
    from sciencemonitor.article_source_cache import save_json
    path = _attempt_path(tmp_path, DOI, PAPER["title"])
    save_json(path, dict(status="unavailable", reason_code="access_denied", requests=[dict(host="wiley.com")]))
    monkeypatch.setattr(chrome.WeeklyChrome, "_download", lambda *args: b"<html>access_token=secret</html>")
    with chrome.WeeklyChrome(tmp_path) as session:
        assert session.upgrade(PAPER, ABSTRACT, HTTPClient()) is ABSTRACT
        record = _read_attempt(tmp_path, DOI, PAPER["title"])
        assert record["browser"]["reason"] == "invalid_pdf" and record["browser"]["downloaded"]
        assert session.results[DOI]["ordinary_reason"] == "access_denied"
        assert _source_view(record)["services"][1].endswith("文件不是有效 PDF")
    assert "secret" not in path.read_text()


def test_mac_launch_uses_running_chrome_without_debugging_or_new_profile(monkeypatch):
    from sciencemonitor import publisher_browser as desktop
    calls = []
    monkeypatch.setattr(desktop.sys, "platform", "darwin")
    monkeypatch.setattr(desktop.subprocess, "Popen",
                        lambda cmd, **kwargs: calls.append(cmd) or SimpleNamespace(wait=lambda timeout: 0))
    # Exercise the real launcher directly, independent of the offline test double.
    open_chrome(PAPER["url"])
    assert calls == [["/usr/bin/open", "-g", "-a", "Google Chrome", PAPER["url"]]]


def test_only_weekly_summary_resolution_uses_browser(tmp_path, monkeypatch):
    from sciencemonitor import article_summaries
    from dataclasses import replace
    row = dict(PAPER, authors="", published_date="2026-01-01", abstract="text", journal_title="JGR")
    monkeypatch.setattr(article_summaries, "resolve_summary_source_material", lambda **kw: ABSTRACT)
    calls = []
    def download(*args):
        calls.append(True)
        return b"fixture"
    monkeypatch.setattr(chrome.WeeklyChrome, "_download", download)
    full = replace(ABSTRACT, source_kind="downloaded_pdf", scientific_text="validated body", abstract_only=False)
    monkeypatch.setattr(chrome.WeeklyChrome, "_validated", lambda *args: full)
    kwargs = dict(http=HTTPClient(), crossref=object(), project=tmp_path)
    assert article_summaries._resolve_effective_summary_row(row, **kwargs)[1] is ABSTRACT
    with chrome.WeeklyChrome(tmp_path):
        result, material = article_summaries._resolve_effective_summary_row(row, **kwargs)
        assert material is full and result["summary_full_text"] == "validated body"
    assert calls == [True]
