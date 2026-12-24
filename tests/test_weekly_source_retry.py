"""Offline checks for DOI deduplication and authorized PDF cooldowns."""
from dataclasses import replace
from unittest.mock import Mock
from urllib.error import HTTPError

import pytest

from sciencemonitor.article_fetch import build_candidate_article_urls, fetch_article_page_snapshot
from sciencemonitor.http import HTTPClient
from sciencemonitor.publisher_browser import article_url, pdf_link
from sciencemonitor.run_events import RunEvents
from sciencemonitor.weekly_chrome import WeeklyChrome
from sciencemonitor.weekly_diagnostics import browser_lines
from tests.test_weekly_chrome import ABSTRACT, DOI, PAPER


def test_resolver_aliases_and_redirects_do_not_duplicate_requests(monkeypatch):
    link = "https://doi.org/" + DOI.upper()
    other = "https://example.org/doi/10.1029/CaseSensitive?download=1"
    aliases = ["https://dx.doi.org/" + DOI, "http://DOI.ORG/" + DOI.replace("/", "%2F")]
    urls = build_candidate_article_urls("doi:" + DOI, link, [other, *aliases])
    assert urls == [other, link]
    http = Mock()
    http.get_text.return_value = "<html></html>"
    monkeypatch.setattr("sciencemonitor.article_fetch.extract_redirect_urls", lambda *args: aliases)
    fetch_article_page_snapshot(http, [link, *aliases])
    http.get_text.assert_called_once_with(link)


@pytest.mark.parametrize(("code", "repeats", "delay"), [(403, 1, 60), (403, 3, 60), (429, 1, 150)])
def test_cooldown_is_visible_and_same_session_can_retry_once_when_due(tmp_path, monkeypatch, code, repeats, delay):
    now = [1_800_000_000.0]
    monkeypatch.setenv("SCIENCEMONITOR_CHROME_DOWNLOADS", str(tmp_path))
    note = replace(ABSTRACT, open_license=True)
    http = HTTPClient()
    policy = http.source_policy
    policy.clock = lambda: now[0]
    host = "agupubs.onlinelibrary.wiley.com"
    for i in range(repeats):
        url = article_url(PAPER) if code == 403 and repeats == 1 else f"https://{host}/doi/test{i}?id=secret"
        with pytest.raises(HTTPError):
            policy.request(url, Mock(side_effect=HTTPError(url, code, "", {"Retry-After": "150"}, None)))
    events = []
    with RunEvents(tmp_path, callback=events.append) as run, WeeklyChrome(tmp_path) as session:
        fetch = Mock(return_value=b"bad")
        monkeypatch.setattr(session.downloads, "fetch", fetch)
        assert session.upgrade(PAPER, note, http) is note
        result = session.results[DOI]
        assert result["reason"] == "skipped_cooldown" and result["host"] == host
        assert result["retry_at"] == now[0] + delay and result["retry_after"] == delay
        assert "action" not in result and "secret" not in str(result)
        assert events[-1]["retry_at"] == result["retry_at"]
        assert "可重试" in str(run.snapshot()["browser_by_host"])
        assert "可重试" in "\n".join(browser_lines(session.results, [], {}))
        now[0] += delay - 1
        assert session.upgrade(PAPER, note, http) is note
        fetch.assert_not_called()
        now[0] += 1
        for _ in range(2):
            assert session.upgrade(PAPER, note, http) is note
        fetch.assert_called_once()
        assert session.results[DOI]["reason"] == "invalid_pdf"
        assert sum(run.snapshot()["browser_by_host"][host].values()) == 1


def test_pdf_target_obeys_url_denial_even_on_separate_host(tmp_path, monkeypatch):
    monkeypatch.setenv("SCIENCEMONITOR_CHROME_DOWNLOADS", str(tmp_path))
    row = dict(PAPER, source_id="nature", doi="10.1038/s1234", url="https://doi.org/10.1038/s1234")
    target = pdf_link(row, ABSTRACT)
    http = HTTPClient()
    with pytest.raises(HTTPError):
        http.source_policy.request(target, Mock(side_effect=HTTPError(target, 403, "", {}, None)))
    with WeeklyChrome(tmp_path) as session:
        monkeypatch.setattr(session.downloads, "fetch", lambda *a: pytest.fail("denied PDF"))
        session.upgrade(row, ABSTRACT, http)
        result = session.results[row["doi"]]
        assert result["host"] == "www.nature.com" and result["reason"] == "skipped_cooldown"
