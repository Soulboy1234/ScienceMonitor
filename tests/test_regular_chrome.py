"""Offline weekly downloads. No personal browser, real subscriptions or download folders."""
from dataclasses import replace
from types import SimpleNamespace
from urllib.error import HTTPError

import pymupdf
import pytest

from sciencemonitor import weekly_chrome as wc, publisher_browser as desktop, wiley_tdm
from sciencemonitor.article_fetch import SummarySourceMaterial
from sciencemonitor.article_source_cache import load_article_source_cache
from sciencemonitor.http import HTTPClient
from sciencemonitor.run_events import RunEvents
from sciencemonitor.weekly_diagnostics import browser_lines

DUMMY_TOKEN = "00000000-0000-4000-8000-000000000000"
DOI = "10.1029/2025ja012345"
ROW = dict(doi=DOI, title="Magnetospheric plasma and auroral observations", source_id="jgr_space_physics",
           source_name="JGR", url="https://doi.org/" + DOI)
ABSTRACT = SummarySourceMaterial(doi=DOI, title=ROW["title"], abstract="A", abstract_only=True, summary_text="A")


def pdf(doi=DOI, extra=""):
    with pymupdf.open() as doc:
        for i in range(3):
            page = doc.new_page()
            heading = (ROW["title"] + "\n" + doi + "\n1 Introduction\n") if i == 0 else "2 Results\n"
            page.insert_text((25, 28), heading + extra + "\n" + "".join(
                f"Measurements {i} {j} of nightside auroral plasma in varying solar wind.\n" for j in range(30)), fontsize=9)
        return doc.tobytes()


@pytest.fixture
def directory(tmp_path, monkeypatch):
    directory = tmp_path / "downloads"
    directory.mkdir(exist_ok=True)
    (directory / "ScienceMonitor").mkdir(exist_ok=True)
    monkeypatch.setenv("SCIENCEMONITOR_CHROME_DOWNLOADS", str(directory))
    return directory


def test_matched_file_precedes_cooldown_and_remote(tmp_path, directory, monkeypatch):
    saved = directory / ("JGR - " + ROW["title"] + ".pdf")
    saved.write_bytes(pdf())
    monkeypatch.setattr(wc.WeeklyChrome, "_download", lambda *a: pytest.fail("no publisher request"))
    http = HTTPClient()
    http.source_policy.cooldowns[("agupubs.onlinelibrary.wiley.com", "doi")] = http.source_policy.clock()+60
    with wc.WeeklyChrome(tmp_path) as session:
        result = session.upgrade(ROW, ABSTRACT, http)
        assert result.scientific_text and not result.abstract_only and saved.exists()
        assert session.results[DOI]["via"] == "inbox"
        assert not session.results[DOI]["downloaded"]
    assert load_article_source_cache(tmp_path, doi=DOI)["acquired_via"] == "inbox"


def test_only_requested_paper_imported_and_no_shared_folder_sweep(directory, tmp_path, monkeypatch):
    inbox = directory / "ScienceMonitor"
    (directory / "notes.pdf").write_bytes(pdf())
    (inbox / "unfinished.pdf.crdownload").write_bytes(pdf())
    (inbox / "other.pdf").write_bytes(pdf("10.1029/different"))
    (inbox / "file.pdf").symlink_to(directory / "notes.pdf")
    with wc.WeeklyChrome(tmp_path) as session:
        monkeypatch.setattr(session, "_download", lambda *a: b"not a pdf")
        assert session.upgrade(ROW, ABSTRACT, HTTPClient()) is ABSTRACT
    assert not load_article_source_cache(tmp_path, doi=DOI)
    (inbox / "unknown.pdf").write_bytes(pdf())
    (inbox / "another.pdf").write_bytes(pdf(extra="Other version"))
    with wc.WeeklyChrome(tmp_path) as session:
        assert session.upgrade(ROW, ABSTRACT, HTTPClient()) is ABSTRACT
        assert session.results[DOI]["reason"] == "multiple_versions"
        assert session.results[DOI]["action"]


def test_regular_chrome_download_without_profile_or_cookie(tmp_path, directory, monkeypatch):
    urls = []
    def browser(url):
        urls.append(url)
        (directory / "unrelated.pdf").write_bytes(pdf("10.1029/wrong"))
        (directory / "paper.pdf").write_bytes(pdf())
    monkeypatch.setattr(desktop, "open_chrome", browser)
    with wc.WeeklyChrome(tmp_path) as session:
        result = session.upgrade(ROW, replace(ABSTRACT, open_license=True), HTTPClient())
        assert result.scientific_text
        assert session.results[DOI]["downloaded"] and not session.results[DOI].get("action")
    assert urls == ["https://agupubs.onlinelibrary.wiley.com/doi/pdfdirect/10.1029/2025JA012345?download=true"]


def test_subscribed_wiley_without_token_is_actionable_not_scraped(tmp_path, directory, monkeypatch):
    monkeypatch.setattr(desktop, "open_chrome", lambda *a: pytest.fail("no publisher scraping"))
    with wc.WeeklyChrome(tmp_path) as session:
        assert session.upgrade(ROW, ABSTRACT, HTTPClient()) is ABSTRACT
        action = session.results[DOI]["action"]
        assert action["doi"] == DOI and action["url"].startswith("https://agupubs.")
        assert "授权" in action["reason"] or "下载" in action["reason"]


def test_tdm_auth_redirect_and_local_verification(tmp_path, directory, monkeypatch):
    seen = []
    class Response:
        def __enter__(self): return self
        def __exit__(self, *a): pass
        def read(self, size): return pdf()
    def send(req, timeout):
        seen.append(req)
        return Response()
    monkeypatch.setenv("SCIENCEMONITOR_WILEY_TDM_TOKEN", DUMMY_TOKEN)
    monkeypatch.setattr(wiley_tdm, "send", send)
    with wc.WeeklyChrome(tmp_path) as session:
        assert session.upgrade(ROW, ABSTRACT, HTTPClient()).scientific_text
        assert session.results[DOI]["via"] == "wiley_tdm"
    req, = seen
    assert req.full_url == "https://api.wiley.com/onlinelibrary/tdm/v1/articles/10.1029%2F2025JA012345"
    assert DUMMY_TOKEN in dict(req.header_items()).values()
    redirect = wiley_tdm.Redirect()
    other = redirect.redirect_request(req, None, 302, "", {}, "https://onlinelibrary.wiley.com/file")
    assert DUMMY_TOKEN not in str(other.header_items())
    with pytest.raises(wc.BrowserFailure):
        redirect.redirect_request(req, None, 302, "", {}, "https://wiley.com.invalid/path")
    assert all(DUMMY_TOKEN not in f.read_text() for f in tmp_path.rglob("*.json"))


@pytest.mark.parametrize("status, reason", [
    (400, "tdm_token"), (401, "tdm_token"), (403, "tdm_access"), (404, "tdm_not_found"), (429, "rate_limited")
])
def test_wiley_limits_and_fallback(tmp_path, directory, monkeypatch, status, reason):
    calls = []
    def send(req, timeout):
        calls.append(req)
        raise HTTPError(req.full_url, status, "sensitive", {"Retry-After":"120"}, None)
    monkeypatch.setattr(wiley_tdm, "send", send)
    monkeypatch.setenv("SCIENCEMONITOR_WILEY_TDM_TOKEN", DUMMY_TOKEN)
    with wc.WeeklyChrome(tmp_path) as session:
        assert session.upgrade(ROW, ABSTRACT, HTTPClient()) is ABSTRACT
        assert session.results[DOI]["reason"] == reason
        assert session.results[DOI].get("action") or status == 429
        if status in (403, 404):
            assert not session.wiley.disabled
            assert str(status) in session.results[DOI]["action"]["reason"]
        else:
            session.upgrade(dict(ROW, doi="10.1029/other"), ABSTRACT, HTTPClient())
            assert len(calls) == 1
    assert all(DUMMY_TOKEN not in f.read_text() for f in tmp_path.rglob("*.json"))


def test_only_human_interventions_in_report_and_ui(tmp_path, directory, monkeypatch):
    from sciencemonitor.config_ui_result_cards import render_weekly_report_status_card
    run = RunEvents(tmp_path)
    monkeypatch.setattr(wc, "active_run", lambda: run)
    with wc.WeeklyChrome(tmp_path) as session:
        for problem in ("login_required", "timeout", "rate_limited", "skipped_cooldown"):
            def fail(*args):
                raise wc.BrowserFailure(problem)
            monkeypatch.setattr(session, "_download", fail)
            session.upgrade(dict(ROW, doi="10.1029/"+problem, title=problem+" <q>"), ABSTRACT, HTTPClient())
        stats = {}
        report = "\n".join(browser_lines(session.results, [], stats))
        assert len(stats["manual_pdfs"]) == 1 and "login_required" in report and "timeout" not in report
        html = render_weekly_report_status_card(dict(run_stats=run.snapshot()))
        assert "login_required" in html and "&lt;q&gt;" in html and "timeout" not in html
        assert 'rel="noopener noreferrer"' in html
        assert stats["manual_pdfs"] == run.snapshot()["manual_pdfs"]



def test_license_gates_published_copy_and_reserves_api_for_tdm():
    from sciencemonitor.crossref import CrossrefClient
    parse = CrossrefClient()._parse_lookup_item
    cc = {"URL": "https://creativecommons.org/licenses/by/4.0/", "content-version": "vor"}
    record = {"DOI": DOI, "title": [ROW["title"]], "link": [{"URL": wiley_tdm.BASE + DOI}]}
    assert not parse(record)["pdf_urls"]
    assert parse(dict(record, license=[cc]))["open_license"]
    for restricted in (dict(cc, start={"date-time": "2999-01-01"}),
                       {**cc, "content-version": "am"}, dict(cc, URL="https://creativecommons.org.invalid/licenses/by/4.0/")):
        assert not parse(dict(record, license=[restricted]))["open_license"]


def test_pdf_target_respects_its_own_cooldown(tmp_path, directory, monkeypatch):
    http = HTTPClient()
    http.source_policy.cooldowns[("www.nature.com", "articles")] = http.source_policy.clock()+60
    row = dict(ROW, source_id="nature", doi="10.1038/s1234", url="https://doi.org/10.1038/s1234")
    monkeypatch.setattr(desktop, "open_chrome", lambda *a: pytest.fail("no browser during throttling"))
    with wc.WeeklyChrome(tmp_path) as session:
        assert session.upgrade(row, ABSTRACT, http) is ABSTRACT
        assert session.results[row["doi"]]["reason"] == "skipped_cooldown"
        assert not session.results[row["doi"]].get("action")


def test_task_handoff_expiry_cleanup_and_validated_download(tmp_path, directory, monkeypatch):
    events = []
    def accept(event):
        if event.get("pdf_request"):
            job = event["pdf_request"]
            assert job["marker"] == "a"*32 and job["doi"] == DOI
            assert job["link"].endswith("?download=true")
            (directory/"ScienceMonitor"/"saved.pdf").write_bytes(pdf())
        events.append(event)
    with RunEvents(tmp_path, accept) as run, wc.WeeklyChrome(tmp_path) as session:
        run.pdf_helper = "a"*32
        material = session.upgrade(ROW, replace(ABSTRACT, open_license=True), HTTPClient())
        assert material.scientific_text and session.results[DOI]["via"] == "weekly_chrome"
    requests = [e["pdf_request"] for e in events if "pdf_request" in e]
    assert len(requests) == 2 and requests[-1] is None


def test_wiley_tdm_spacing_and_no_leakage(monkeypatch):
    calls, sleeps = [], []
    def send(req, timeout):
        calls.append(req)
        raise HTTPError(req.full_url, 403, "protected", {}, None)
    monkeypatch.setenv(wiley_tdm.TOKEN_ENV, DUMMY_TOKEN)
    monkeypatch.setattr(wiley_tdm, "time", SimpleNamespace(monotonic=lambda: 555., sleep=sleeps.append))
    monkeypatch.setattr(wiley_tdm, "send", send)
    service = wiley_tdm.WileyTDM()
    for suffix in ("A", "B"):
        with pytest.raises(wc.BrowserFailure, match="tdm_access"):
            service.fetch(DOI+suffix, 45.)
    assert len(calls) == 2 and sleeps[1] >= 10
    with pytest.raises(wc.BrowserFailure, match="rate_limited"):
        service.fetch(DOI+"C", 2.)
    assert len(calls) == 2
