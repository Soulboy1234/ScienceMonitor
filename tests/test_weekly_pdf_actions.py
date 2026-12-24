"""Local end-to-end controls use synthetic papers, no real downloads or browser."""
from datetime import date
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace
import json

import pytest

from sciencemonitor import weekly_pdf_actions as actions
from sciencemonitor.config_ui_runtime import read_config_ui_runtime_state, set_weekly_report_job_state
from sciencemonitor.full_text_acquisition import cached_material
from sciencemonitor.models import Paper
from sciencemonitor.pipeline import ScienceMonitor
from sciencemonitor.weekly_pdf_inbox import WeeklyPDFInbox
from tests.test_regular_chrome import ROW, DOI, pdf, manual_job, directory

DAY = date(2026, 12, 24)
RID = "a"*32


def upload(data):
    return SimpleNamespace(filename="anonymous.pdf", file=BytesIO(data))


@pytest.fixture
def job(tmp_path, directory, monkeypatch):
    from shutil import copytree, ignore_patterns
    copytree(Path(__file__).resolve().parents[1]/"config", tmp_path/"config", ignore=ignore_patterns('local.paths.json'))
    m = ScienceMonitor(tmp_path)
    try:
        m.storage.upsert_papers([Paper('fp', 'jgr_space_physics', 'JGR', 'JGR', ROW['title'],
            'Satellite observations show auroral plasma variations in the nightside magnetosphere during geomagnetic storms.',
            DAY, DOI, ROW['url'], authors=['A Author'])])
    finally:
        m.close()
    job = dict(manual_job(), report_date=DAY.isoformat(), window_days=9)
    set_weekly_report_job_state(tmp_path, job)
    return job


def test_rebuild_uses_original_window_and_matched_cache(tmp_path, job, monkeypatch):
    starts = []
    monkeypatch.setattr(actions, "start_report_action", lambda root, params: starts.append(params))
    inbox = WeeklyPDFInbox()
    form = dict(run_id=[RID])
    with pytest.raises(ValueError):
        actions.pdf_action(tmp_path, inbox, "/rebuild-weekly-pdfs", form, {})
    assert not starts
    for data in (b"invalid", pdf("10.1234/wrong"), pdf()[:-50]):
        with pytest.raises(ValueError):
            actions.pdf_action(tmp_path, inbox, "/rebuild-weekly-pdfs", form, dict(pdf_files=upload(data)))
    assert not starts and not cached_material(tmp_path, DOI, ROW['title'])
    result = actions.pdf_action(tmp_path, inbox, "/rebuild-weekly-pdfs", form, dict(pdf_files=upload(pdf())))
    assert result["ok"] and len(starts) == 1
    params = starts[0]
    assert params['report_date'] == DAY and params['window_days'] == 9 and not params['run_update']
    assert params['upgrade_abstract_summaries'] and params['reuse_existing_summaries']
    assert cached_material(tmp_path, DOI, ROW['title'])['identity_verified']
    assert params['pdf_rebuild']['targets'] == {DOI} and not params['pdf_rebuild']['pending']
    assert not inbox.match(tmp_path, job)["pending"]
    assert actions.pdf_action(tmp_path, inbox, "/rebuild-weekly-pdfs", form, {})["ok"]
    assert len(starts) == 2


def test_two_versions_ambiguous_and_stale_or_active_job_cannot_start(tmp_path, job, monkeypatch):
    monkeypatch.setattr(actions, 'start_report_action', lambda *a: pytest.fail("must not start"))
    for rid, state in (("b"*32, "partial"),(RID,"running"),(RID,"success")):
        set_weekly_report_job_state(tmp_path, dict(status=state))
        with pytest.raises(ValueError):
            actions.pdf_action(tmp_path, WeeklyPDFInbox(), "/rebuild-weekly-pdfs", dict(run_id=[rid]),
                               dict(pdf_files=[upload(pdf()),upload(pdf(extra='Version B'))]))
    assert not cached_material(tmp_path, DOI, ROW["title"])


def test_open_uses_only_pending_deduplicated_safe_article_pages(tmp_path, job, monkeypatch):
    entry = job["run_stats"]["manual_pdfs"][0]
    pending = [entry,entry,dict(entry,url="https://example.invalid", doi=""),dict(entry, title="Other", doi="10.1051/swsc/2026123",
               url="https://www.swsc-journal.org/10.1051/swsc/2026123")]
    opened = []
    monkeypatch.setattr(actions, "open_chrome", opened.append)
    inbox = SimpleNamespace(match=lambda *_: dict(pending=pending,total=4))
    assert actions.pdf_action(tmp_path, inbox, "/open-weekly-pdfs", dict(run_id=[RID]), {})["ok"]
    assert opened == [entry['url'], pending[-1]['url']]
    with pytest.raises(ValueError):
        actions.pdf_action(tmp_path, inbox, "/open-weekly-pdfs", dict(run_id=["0"*32]), {})


def test_recover_last_report_without_restoring_session_secret(tmp_path, job):
    from sciencemonitor.config_ui_runtime import clear_config_ui_runtime_state
    clear_config_ui_runtime_state(tmp_path)
    path = tmp_path / "out/research_reports/report.md"
    path.parent.mkdir(parents=True)
    path.write_text("report")
    m = ScienceMonitor(tmp_path)
    try:
        m.storage.save_report(DAY, path, "report", dict(window_days=9, manual_pdfs=job["run_stats"]["manual_pdfs"],
             paper_count=2, review_pending_count=2, private="ignored"), "2026-12-24T00:01:02")
    finally:
        m.close()
    actions.restore_last_report(tmp_path)
    state = read_config_ui_runtime_state(tmp_path)["report_job"]
    assert state['window_days'] == 9 and state['report_date'] == DAY.isoformat()
    assert state['run_stats']['manual_pdfs'] == job['run_stats']['manual_pdfs']
    assert len(state['run_id']) == 32 and 'ignored' not in json.dumps(state)
    set_weekly_report_job_state(tmp_path, dict(status='running',run_id=RID))
    actions.restore_last_report(tmp_path)
    assert read_config_ui_runtime_state(tmp_path)["report_job"]['run_id'] == RID


def test_http_authenticated_control_and_multipart_rebuild(tmp_path, job, monkeypatch):
    from sciencemonitor.config_ui import _build_handler
    from http.server import ThreadingHTTPServer
    from threading import Thread
    from urllib.request import Request, urlopen
    from urllib.parse import urlencode
    from urllib.error import HTTPError

    starts = []
    monkeypatch.setattr(actions, "start_report_action", lambda root, params: starts.append(params))
    server = ThreadingHTTPServer(("127.0.0.1", 0), _build_handler(tmp_path, "test-session"))
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    def post(path, data=None, auth=True, rid=RID):
        headers = {"X-ScienceMonitor-UI-Token": "test-session"} if auth else {}
        if data:
            headers["Content-Type"] = 'multipart/form-data; boundary=BOUND'
        request = Request(f"http://127.0.0.1:{server.server_port}/"+path,
            data=data or urlencode(dict(run_id=rid,command="pause")).encode(),headers=headers)
        with urlopen(request, timeout=5) as response:
            return json.load(response)
    try:
        for path in ("control-report","open-weekly-pdfs","rebuild-weekly-pdfs"):
            with pytest.raises(HTTPError) as error:
                post(path,auth=False)
            assert error.value.code==403
        set_weekly_report_job_state(tmp_path,dict(status="running",control_state="running"))
        assert post("control-report")["control_state"]=="pausing"
        with pytest.raises(HTTPError) as error:
            post("rebuild-weekly-pdfs")
        assert error.value.code==400 and not json.load(error.value)["ok"]
        set_weekly_report_job_state(tmp_path,dict(status="success"))
        message = (b'--BOUND\r\nContent-Disposition: form-data; name="run_id"\r\n\r\n'+RID.encode()+
                   b'\r\n--BOUND\r\nContent-Disposition: form-data; name="pdf_files"; filename="one.pdf"\r\n'
                   b'Content-Type: application/pdf\r\n\r\n'+pdf()+b'\r\n--BOUND--\r\n')
        assert post("rebuild-weekly-pdfs",message)["ok"]
        assert len(starts)==1 and starts[0]["pdf_rebuild"]["targets"]=={DOI}
    finally:
        server.shutdown()
        thread.join(3)
        server.server_close()


def test_pdf_rebuild_reanalyzes_only_matched_and_publishes_pending_safely(tmp_path, job, monkeypatch):
    from sciencemonitor.run_events import RunEvents
    from sciencemonitor.llm import AnalysisEngine
    from sciencemonitor.weekly_chrome import WeeklyChrome
    from tests.test_pipeline import _fake_article_analysis
    monkeypatch.setattr("sciencemonitor.task_model.installed_digest", lambda *a: "offline")
    starts, observed = [], []
    monkeypatch.setattr(actions, "start_report_action", lambda root, params: starts.append(params))
    monkeypatch.setattr(WeeklyChrome, "upgrade", lambda *a,**kw:pytest.fail("No new browser request"))
    monkeypatch.setattr("sciencemonitor.article_summaries.resolve_summary_source_material",
                        lambda **kw: pytest.fail("No new source lookup"))
    def analyze(engine, row, index):
        observed.append((row['doi'],row['summary_source_kind'],len(row['summary_full_text'])))
        return _fake_article_analysis()
    monkeypatch.setattr(AnalysisEngine,"analyze_article",analyze)
    monkeypatch.setattr(AnalysisEngine,"analyze_report",lambda *a:pytest.fail("Pending notes cannot enter synthesis"))
    monitor = ScienceMonitor(tmp_path)
    try:
        other = Paper("second","jgr_space_physics","JGR","JGR","Satellite observations of thermospheric density during a geomagnetic storm",
            "Satellite observations of the thermospheric density during a geomagnetic storm.",DAY,"10.1029/other","https://doi.org/10.1029/other")
        monitor.storage.upsert_papers([other])
        other_action = dict(title=other.title, doi=other.doi, journal="JGR",url=other.url,reason="需要手动补齐")
        job["run_stats"]["manual_pdfs"].append(other_action)
        set_weekly_report_job_state(tmp_path,job)
        actions.pdf_action(tmp_path, WeeklyPDFInbox(), "/rebuild-weekly-pdfs", dict(run_id=[RID]),dict(pdf_files=upload(pdf())))
        with RunEvents(tmp_path) as run:
            run.pdf_rebuild=starts[0]["pdf_rebuild"]
            path,stats = monitor.generate_windowed_report(DAY,window_days=9)
        assert len(observed)==1 and observed[0][:2]==(DOI,'local_pdf_full_text') and observed[0][2]>3000
        assert stats['paper_count']==2 and stats['review_pending_count']==1 and not stats['summarized_count']
        assert stats['manual_pdfs']==[other_action]==stats["run_stats"]["manual_pdfs"]
        assert stats['skipped_summary_count']==1 and stats["browser_counts"]["verified"]==1
        assert path.is_file() and path.read_text()==(path.parent/"latest.md").read_text()
    finally:
        monitor.close()


def test_cached_rebuild_failure_is_retryable_after_restart(tmp_path, job, monkeypatch):
    from sciencemonitor.weekly_diagnostics import browser_lines
    from sciencemonitor.config_ui_runtime import clear_config_ui_runtime_state
    m = ScienceMonitor(tmp_path)
    calls = []
    monkeypatch.setattr(actions, 'start_report_action', lambda root,params:calls.append(params))
    try:
        actions.pdf_action(tmp_path, WeeklyPDFInbox(), "/rebuild-weekly-pdfs", dict(run_id=[RID]),dict(pdf_files=upload(pdf())))
        note = SimpleNamespace(row=ROW, tags=[], source_status='full_text', analysis_coverage='complete')
        results = {DOI:dict(reason='available', via='inbox', downloaded=False, analysis_failed=True)}
        stats = {}
        lines = browser_lines(results, [note], stats)
        assert stats["browser_counts"]["complete"] == 0 and '保留原全文' in '\n'.join(lines)
        path = tmp_path/'out/research_reports/report.md'
        path.parent.mkdir(parents=True)
        path.write_text("report")
        m.storage.save_report(DAY,path,"report",dict(window_days=9, run_stats=dict(manual_pdfs=[], pdf_retries=[DOI])),
                              "2026-12-24T00:01:02")
        clear_config_ui_runtime_state(tmp_path)
        actions.restore_last_report(tmp_path)
        job = read_config_ui_runtime_state(tmp_path)['report_job']
        actions.pdf_action(tmp_path, WeeklyPDFInbox(), "/rebuild-weekly-pdfs",dict(run_id=[job['run_id']]),{})
        assert len(calls)==2 and calls[-1]["pdf_rebuild"]["targets"]=={DOI}
    finally:
        m.close()


def test_multipart_selection_matches_two_articles_and_keeps_window_boundaries(tmp_path, job, monkeypatch):
    starts = []
    monkeypatch.setattr(actions, "start_report_action", lambda _, params: starts.append(params))
    second = "10.1029/2025ja999999"
    other = "10.1029/2025ja222222"
    m = ScienceMonitor(tmp_path)
    try:
        m.storage.upsert_papers([Paper(key, 'jgr_space_physics', 'JGR', 'JGR', ROW["title"],
            "Satellite observations show auroral plasma variations in the nightside magnetosphere during geomagnetic storms.",
            day, key, "https://doi.org/"+key) for day, key in ((DAY, second), (date(2026, 11, 1), other))])
    finally:
        m.close()
    with pytest.raises(ValueError,match="第 2 个文件"):
        actions.pdf_action(tmp_path, WeeklyPDFInbox(), "/rebuild-weekly-pdfs",dict(run_id=[RID]),
                           dict(pdf_files=[upload(pdf()), upload(pdf(other))]))
    assert not starts and not cached_material(tmp_path, other, ROW["title"])
    actions.pdf_action(tmp_path, WeeklyPDFInbox(), "/rebuild-weekly-pdfs", dict(run_id=[RID]),
                       dict(pdf_files=[upload(pdf()), upload(pdf(second))]))
    assert starts[0]["pdf_rebuild"]["targets"] == {DOI, second}
    assert all(cached_material(tmp_path, key, ROW["title"])["identity_verified"] for key in (DOI, second))
