"""Offline regressions for task-scoped monitoring. All inputs and files are synthetic."""
from contextlib import nullcontext
from datetime import date
import json
from types import SimpleNamespace
from unittest.mock import Mock, patch

from sciencemonitor import config_ui_report_jobs as jobs
from sciencemonitor.config_ui_result_cards import render_weekly_report_status_card
from sciencemonitor.config_ui_runtime import read_config_ui_runtime_state
from sciencemonitor.model_diagnostics import record_response
from sciencemonitor.pipeline import ScienceMonitor
from sciencemonitor.run_events import RunEvents, active_run, finish_summary
from sciencemonitor.token_monitor import record_api_usage


def test_run_isolates_tokens_and_counts_all_article_operations(tmp_path):
    settings = dict(model="offline", base_url="http://127.0.0.1:11434/api/chat")
    engine = SimpleNamespace(provider="ollama_api", root=tmp_path, config={"ollama_api": settings})
    events = []
    with RunEvents(tmp_path, events.append) as run:
        run.emit(stage="summary_generation")
        run.paper_id = "a"
        for kind in ("source", "article", "claim", "result", "relation"):
            record_response(engine, settings, "sample", {}, kind + "_first", usage={"total_tokens": 10})
        with RunEvents(tmp_path):
            record_api_usage(tmp_path, provider="ollama_api", model="offline",
                             request_name="article_another_run", raw_usage={"total_tokens": 99})
        run.finish_paper("a", "created")
        run.paper_id = "b"
        record_response(engine, settings, "sample", {}, "source_retry", usage={"total_tokens": 30}, status="failed")
        record_response(engine, settings, "sample", {}, "result_invalid", usage=None, status="failed")
        run.finish_paper("b", "failed")
        run.emit(stage="report_render")
        record_response(engine, settings, "sample", {}, "report", usage={"total_tokens": 300})
    last = events[-1]
    assert [x["paper_tokens"] for x in events if x["operation"] == "paper_result"] == [50, 30]
    assert last["summary_token_total"] == 80 and last["summary_avg_tokens"] == 40
    assert last["summary_token_samples"] == 2 and last["summary_request_samples"] == 6
    assert last["summary_usage_unknown"] == 1
    for name in ["token_monitor/api_usage", "model_diagnostics/responses"]:
        records = [json.loads(line) for line in (tmp_path / ("log/" + name + ".jsonl")).read_text().splitlines()]
        assert records[0]["run_id"] == run.run_id and records[0]["paper_id"] == "a"
        assert not records[-1]["paper_id"] and records[-1]["stage"] == "report_render"


def test_review_and_fallback_are_live_and_keep_paper_context_local(tmp_path):
    events = []
    engine = object()
    note = SimpleNamespace(tags=[], source_status="abstract", analysis_coverage="unknown")
    with patch("sciencemonitor.summary_coverage.pending_review", side_effect=[True, False]) as gate:
        with RunEvents(tmp_path, events.append, total=3) as run:
            run.emit(stage="summary_generation")
            run.paper_id = "a"
            finish_summary({}, "reused", note, engine=engine, reason="IncompleteAnalysis")
            assert events[-1]["paper_id"] == "a" and events[-1]["reason_code"] == "IncompleteAnalysis"
            assert events[-1]["review_pending_count"] == 1 and not events[-1]["summarized_count"]
            assert not run.paper_id
            run.paper_id = "b"
            finish_summary({}, "updated", note, engine=engine)
            gate.assert_called_with(note, engine)
            run.paper_id = "c"
            finish_summary({"summary_full_text": "validated"}, "failed", reason="IncompleteAnalysis")
            run.emit(stage="report_render")
    last = events[-1]
    assert not last["paper_id"] and not events[-2]["paper_id"]
    assert last["summarized_count"] == last["review_pending_count"] == last["fallback_reuse_count"] == 1
    assert last["run_stats"]["results"] == dict(reused=1, created=0, updated=1, failed=1, pending=0)
    html = render_weekly_report_status_card(last)
    assert "可参与综合" in html and "回退复用" in html and "没有重新调用模型" not in html


def test_subrequest_failure_and_options_do_not_misrepresent_the_job(tmp_path):
    params = dict(run_update=True, report_date=date(2026, 1, 1), window_days=7, source_ids={"b", "a"},
                  reuse_existing_summaries=False, upgrade_abstract_summaries=True, pdf_helper="secret")
    with patch.object(jobs, "Thread"):
        jobs.start_report_action(tmp_path, params)
    def job():
        return read_config_ui_runtime_state(tmp_path)["report_job"]
    captured = []
    def execute(project, params, progress_callback):
        active_run().emit(stage="summary_generation", operation="source_request",
                          status="failed", reason_code="timeout")
        captured.append(job())
        run = active_run()
        run.paper_id = "demo"
        run.finish_paper("demo", "reused", admission="pending_review", reason="IncompleteAnalysis")
        captured.append(job())
        run.emit(stage="report_render")
        captured.append(job())
        return dict(message="done", path="", review_pending_count=1)
    with patch.object(jobs, "execute_report_action", side_effect=execute):
        jobs._run_report_job_worker(tmp_path, dict(params, _run_id=job()["run_id"]))
    current = captured[0]
    assert current["status"] == "running" and "超时" in current["message"]
    assert "failed" not in current["message"] and "来源" in current["message"]
    assert current["run_options"]["source_ids"] == ["a", "b"]
    assert not current["run_options"]["reuse_existing_summaries"]
    assert "secret" not in json.dumps(current)
    assert captured[1]["fallback_reuse"] and "回退复用" in captured[1]["message"]
    assert captured[2]["fallback_reuse_count"] == 1 and not captured[2]["fallback_reuse"]
    assert not captured[2]["paper_id"] and not captured[2]["admission"] and not captured[2]["result"]
    assert job()["status"] == "success"


def test_fetch_progress_counts_only_finished_sources(tmp_path):
    monitor = ScienceMonitor.__new__(ScienceMonitor)
    monitor.root, monitor.storage = tmp_path, Mock()
    monitor.storage.upsert_papers.return_value = 0
    monitor.sources = [SimpleNamespace(id=i, journal_title=i) for i in ("a", "b")]
    monitor._fetch_recent_works = Mock(side_effect=[TimeoutError(), []])
    monitor._collect_kept_papers_from_source = Mock(return_value=[])
    events = []
    monitor.update(date(2026, 1, 1), 7, 2, progress_callback=events.append)
    fetching = [e for e in events if e["stage"] == "fetching" and e["operation"] == "progress"]
    assert [(e["source_index"], e["source_completed"]) for e in fetching] == [(1, 0), (1, 1), (2, 1), (2, 2)]
    assert "0/2" in render_weekly_report_status_card(fetching[0])
    assert "1/2" in render_weekly_report_status_card(dict(source_total=2, source_index=1))


def test_database_has_run_identity_before_index_sync(tmp_path, monkeypatch):
    from sciencemonitor import pipeline
    from sciencemonitor.storage import Storage

    monitor = ScienceMonitor.__new__(ScienceMonitor)
    monitor.root = tmp_path
    monitor.analysis_engine = SimpleNamespace(config={}, provider="offline")
    monitor.storage = Storage(tmp_path / "sample.db")
    monkeypatch.setattr(pipeline, "reports_root", lambda root: tmp_path)
    monkeypatch.setattr(pipeline, "WeeklyChrome", lambda root: nullcontext(SimpleNamespace(results={})))
    monkeypatch.setattr(monitor, "generate_article_summary_results", lambda **kwargs: [])
    monkeypatch.setattr(monitor, "_missing_source_rows_for_report", lambda *a, **k: [])
    monkeypatch.setattr(pipeline, "build_report", lambda *a, **k: ("report", {}))
    monkeypatch.setattr(pipeline, "sync_summary_report_links", lambda *a, **k: None)
    monkeypatch.setattr(pipeline, "cleanup_unused_report_tag_wordclouds", lambda *a: None)
    monkeypatch.setattr(pipeline, "write_report", lambda root, day, text, **k: (root / f"{day} 周报.md").write_text(text))
    saved = []
    def sync(root):
        saved.append(json.loads(monitor.storage.conn.execute("SELECT stats_json FROM reports").fetchone()[0]))
    monkeypatch.setattr(pipeline, "sync_out_library", sync)
    try:
        _, stats = monitor.generate_windowed_report(date(2026, 1, 1))
        assert saved[0]["run_id"] == stats["run_id"] and "run_stats" in saved[0]
    finally:
        monitor.close()


def test_retry_does_not_duplicate_admission_or_fallback_and_codex_uses_current_paper(tmp_path):
    from sciencemonitor.model_diagnostics import record_codex_usage

    events = []
    log = tmp_path / "claim_check_codex.stderr.log"
    with RunEvents(tmp_path, events.append, total=1) as run:
        run.emit(stage="summary_generation")
        for tokens in (25, 40):
            run.paper_id = "paper"
            log.write_text(f"tokens used\n{tokens}")
            record_codex_usage(log)
            run.finish_paper("paper", "reused", admission="pending_review", reason="IncompleteAnalysis")
        assert events[-1]["fallback_reuse_count"] == events[-1]["review_pending_count"] == 1
        run.finish_paper("paper", "updated", admission="eligible")
        run.paper_id = "aborted"
    assert not events[-1]["paper_id"]
    assert events[-1]["summary_avg_tokens"] == 65 and events[-1]["summary_request_samples"] == 2
    assert events[-1]["summarized_count"] == 1
    assert events[-1]["review_pending_count"] == events[-1]["fallback_reuse_count"] == 0
