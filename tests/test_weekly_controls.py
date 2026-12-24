"""Offline UI workers use temporary state, event logs and synthetic operation boundaries."""
from datetime import date
import json
from threading import Barrier, Event, Thread
import time
from unittest.mock import Mock, patch

import pytest

from sciencemonitor import config_ui_report_jobs as jobs, weekly_controls as controls
from sciencemonitor.config_ui_runtime import (
    active_config_ui_task, read_config_ui_runtime_state, set_weekly_report_job_state,
)
from sciencemonitor.run_events import active_run, operation

OPTIONS = dict(report_date=date(2026, 12, 24), window_days=7, run_update=False, source_ids=set())


def job(root):
    return read_config_ui_runtime_state(root)["report_job"]


def wait_for(root, **expected):
    deadline = time.monotonic() + 4
    while time.monotonic() < deadline:
        state = job(root)
        if all(state.get(k) == v for k,v in expected.items()):
            return state
        time.sleep(.01)
    pytest.fail(f"Expected {expected}, got {job(root)}")


def command(root, action):
    return controls.control_report_job(root, job(root)["run_id"], action)


@pytest.fixture(autouse=True)
def isolate(monkeypatch, tmp_path):
    monkeypatch.setenv("SCIENCEMONITOR_CONFIG_UI_STATE_PATH", str(tmp_path / "state.json"))
    monkeypatch.delenv("SCIENCEMONITOR_STATE_ROOT", raising=False)


@pytest.mark.parametrize("boundary", ["fetch_source", "model_analysis", "report_write", "paper"])
def test_stop_from_paused_worker_preserves_checks_and_never_publishes(tmp_path, monkeypatch, boundary):
    entered, release, continued = Event(), Event(), Event()

    def execute(project, params, progress_callback):
        progress_callback(dict(stage="summary_generation", summary_completed=1, summary_total=4))
        entered.set()
        assert release.wait(3)
        if boundary == "paper":
            progress_callback(dict(stage="summary_generation", summary_current_index=2))
        else:
            with operation(boundary):
                continued.set()
        continued.set()
        return dict(path="unexpected")

    monkeypatch.setattr(jobs, "execute_report_action", execute)
    started = jobs.start_report_action(tmp_path, OPTIONS)
    assert entered.wait(2)
    try:
        assert command(tmp_path, "pause")["control_state"] == "pausing"
        assert job(tmp_path)["status"] == "running"
    finally:
        release.set()
    paused = wait_for(tmp_path, control_state="paused")
    assert paused["summary_completed"] == 1 and not continued.is_set()
    assert active_config_ui_task(tmp_path)["kind"] == "weekly_report"
    with pytest.raises(ValueError):
        jobs.start_report_action(tmp_path, OPTIONS)
    assert command(tmp_path, "stop")["control_state"] == "stopping"
    final = wait_for(tmp_path, status="stopped")
    assert final["run_id"] == started["run_id"]
    assert not continued.is_set() and not final["report_path"] and not active_config_ui_task(tmp_path)
    assert final["summary_completed"] == 1 and not final["pdf_request"]
    events = [json.loads(line) for line in (tmp_path / "log/run_events" / (started["run_id"]+".jsonl")).read_text().splitlines()]
    assert events[-1]["operation"] == "run" and events[-1]["status"] == "stopped"


def test_resume_continues_same_job_and_publishing_cannot_be_stopped(tmp_path, monkeypatch):
    entered, release, publishing, finish = Event(), Event(), Event(), Event()
    calls = []

    def execute(project, params, progress_callback):
        calls.append(active_run().run_id)
        with operation("model_analysis"):
            entered.set()
            assert release.wait(3)
        with operation("report_write"):
            publishing.set()
            assert finish.wait(4)
        return dict(path="done", paper_count=1)

    monkeypatch.setattr(jobs, "execute_report_action", execute)
    jobs.start_report_action(tmp_path, OPTIONS)
    assert entered.wait(2)
    try:
        command(tmp_path, "pause")
        assert job(tmp_path)["control_state"] == "pausing"
        release.set()
        wait_for(tmp_path, control_state="paused")
        assert not publishing.is_set()
        assert command(tmp_path, "resume")["control_state"] == "running"
        assert publishing.wait(2)
        assert job(tmp_path)["control_state"] == "finishing"
        for action in ("pause", "resume", "stop"):
            with pytest.raises(ValueError):
                command(tmp_path, action)
    finally:
        release.set()
        finish.set()
    done = wait_for(tmp_path, status="success")
    assert calls == [done["run_id"]] and done["report_path"] == "done"
    with pytest.raises(ValueError):
        command(tmp_path, "stop")


def test_old_worker_cannot_touch_new_job_or_execute(tmp_path, monkeypatch):
    set_weekly_report_job_state(tmp_path, dict(status="running", run_id="new", control_state="running"))
    fake = Mock()
    monkeypatch.setattr(jobs, "execute_report_action", fake)
    jobs._run_report_job_worker(tmp_path, dict(OPTIONS, _run_id="old"))
    fake.assert_not_called()
    for key in ("", "old"):
        with pytest.raises(ValueError):
            controls.control_report_job(tmp_path, key, "stop")
    for action in ("resume", "bad"):
        with pytest.raises(ValueError):
            command(tmp_path, action)
    assert job(tmp_path)["run_id"] == "new" and job(tmp_path)["control_state"] == "running"


def test_stop_before_dispatch_and_old_flags_not_inherited(tmp_path):
    set_weekly_report_job_state(tmp_path, dict(status="error", run_id="old", control_state="stopping",
        pdf_request={"marker":"old"}, recoverable=True, retry_after="expired", old_field=True))
    with patch.object(jobs, "Thread"):
        jobs.start_report_action(tmp_path, OPTIONS)
        new = job(tmp_path)
        assert new["control_state"] == "running" and not new.get("retry_after") and not new.get("old_field")
        assert command(tmp_path,"pause")["control_state"] == "pausing"
        assert command(tmp_path,"resume")["control_state"] == "running"
        assert command(tmp_path,"stop")["control_state"] == "stopping"
    with patch.object(jobs, "execute_report_action") as execute:
        jobs._run_report_job_worker(tmp_path, dict(OPTIONS, _run_id=new["run_id"]))
        execute.assert_not_called()
    assert job(tmp_path)["status"] == "stopped"


def test_new_start_claim_is_atomic_and_stale_restart_is_recoverable(tmp_path):
    barrier = Barrier(2)
    results = []

    def start():
        barrier.wait(timeout=2)
        try:
            results.append(jobs.start_report_action(tmp_path, OPTIONS)["run_id"])
        except ValueError:
            results.append(None)

    with patch.object(jobs, "Thread"):
        threads = [Thread(target=start) for _ in range(2)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=3)
        assert len(results) == 2 and results.count(None) == 1 and job(tmp_path)["run_id"] in results
        controls.recover_interrupted_report(tmp_path)
        assert job(tmp_path)["status"] == "error" and not active_config_ui_task(tmp_path)
        jobs.start_report_action(tmp_path, OPTIONS)
        assert job(tmp_path)["run_id"] not in results


def test_failed_thread_start_releases_job(tmp_path):
    with patch.object(jobs, "Thread") as thread:
        thread.return_value.start.side_effect=RuntimeError("cannot start")
        with pytest.raises(RuntimeError):
            jobs.start_report_action(tmp_path, OPTIONS)
    assert job(tmp_path)["status"] == "error" and not active_config_ui_task(tmp_path)


def test_stop_during_write_counts_saved_note_and_prevents_following_paper(tmp_path, monkeypatch):
    entered, release = Event(), Event()

    def execute(project, params, progress_callback):
        run = active_run()
        run.total = 2
        with operation("note_write"):
            entered.set()
            assert release.wait(3)
        run.finish_paper("saved", "created", admission="eligible")
        progress_callback(dict(stage="summary_generation", summary_completed=1))
        pytest.fail("worker must stop before the next paper")

    monkeypatch.setattr(jobs, "execute_report_action", execute)
    jobs.start_report_action(tmp_path, OPTIONS)
    assert entered.wait(2)
    try:
        command(tmp_path, "stop")
    finally:
        release.set()
    stopped = wait_for(tmp_path, status="stopped")
    assert stopped["summary_completed"] == 1
    assert stopped["run_stats"]["results"]["created"] == 1
    assert stopped["run_stats"]["results"]["pending"] == 1


def test_duplicate_worker_and_late_callback_cannot_change_owner(tmp_path, monkeypatch):
    pending = []
    release, entered = Event(), Event()

    def execute(project, params, progress_callback):
        pending.append(progress_callback)
        entered.set()
        assert release.wait(3)
        return dict(path="original")

    monkeypatch.setattr(jobs, "execute_report_action", execute)
    started = jobs.start_report_action(tmp_path, OPTIONS)
    assert entered.wait(2)
    try:
        jobs._run_report_job_worker(tmp_path, dict(OPTIONS, _run_id=started["run_id"]))
        assert len(pending) == 1
    finally:
        release.set()
    final = wait_for(tmp_path, status="success")
    pending[0](dict(run_id="injected", control_state="paused", report_path="changed"))
    assert job(tmp_path) == final


def test_rebuild_metadata_stays_local_to_the_worker(tmp_path, monkeypatch):
    rebuild = dict(targets={"fake-local-target"}, pending=[dict(title="local-only")])
    from types import SimpleNamespace
    monitor = Mock(analysis_engine=SimpleNamespace(force_reanalysis=False))
    following = Mock(analysis_engine=SimpleNamespace(force_reanalysis=False))
    following.generate_windowed_report.return_value = ("next.md", {})

    def build(**kw):
        assert active_run().pdf_rebuild is rebuild
        assert monitor.analysis_engine.force_reanalysis is True
        return "weekly.md", {}

    monitor.generate_windowed_report.side_effect = build
    monkeypatch.setattr(jobs, "ScienceMonitor", Mock(side_effect=[monitor, following]))
    jobs._run_report_job_worker(tmp_path, dict(OPTIONS, pdf_rebuild=rebuild))
    assert job(tmp_path)["status"] == "success"
    [log] = (tmp_path/"log/run_events").glob("*.jsonl")
    for secret in ("fake-local-target", "local-only"):
        assert secret not in log.read_text() + json.dumps(job(tmp_path))
    monitor.close.assert_called_once()
    jobs._run_report_job_worker(tmp_path, OPTIONS)
    assert job(tmp_path)["status"] == "success"
    assert following.analysis_engine.force_reanalysis is False
    following.close.assert_called_once()


@pytest.mark.parametrize("operation_name", [None, "fetch_source", "model_analysis"])
def test_accepted_stop_wins_when_current_request_fails(tmp_path, monkeypatch, operation_name):
    from contextlib import nullcontext
    entered, release = Event(), Event()

    def execute(project, params, progress_callback):
        with operation(operation_name) if operation_name else nullcontext():
            entered.set()
            assert release.wait(3)
            if operation_name != "fetch_source":
                raise jobs.AnalysisProviderTimeout("ollama_api", timeout_seconds=1, request_name="test")
            raise RuntimeError("fetch failed")

    monkeypatch.setattr(jobs, "execute_report_action", execute)
    jobs.start_report_action(tmp_path, OPTIONS)
    assert entered.wait(2)
    try:
        assert command(tmp_path, "stop")["control_state"] == "stopping"
    finally:
        release.set()
    deadline = time.monotonic() + 3
    while job(tmp_path)["status"] == "running" and time.monotonic() < deadline:
        time.sleep(.01)
    end = job(tmp_path)
    assert end["status"] == "stopped" and not end.get("recoverable")
    [log] = (tmp_path / "log/run_events").glob("*.jsonl")
    assert json.loads(log.read_text().splitlines()[-1])["status"] == "stopped"
