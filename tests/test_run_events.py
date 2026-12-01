import json
from pathlib import Path
from unittest.mock import patch

from sciencemonitor.run_events import RunEvents
from sciencemonitor.config_ui_runtime import read_config_ui_runtime_state, set_weekly_report_job_state


def test_results_are_mutually_exclusive_and_retries_do_not_inflate(tmp_path):
    with RunEvents(tmp_path, total=2) as run:
        run.finish_paper('a', 'reused', 'abstract', 'unknown')
        run.finish_paper('a', 'reused', 'abstract', 'unknown')
        run.finish_paper('b', 'failed', 'missing', 'incomplete')
        stats = run.snapshot()
    assert stats['results'] == dict(reused=1, created=0, updated=0, failed=1, pending=0)
    assert stats['sources']['abstract'] == 1 and stats['sources']['missing'] == 1
    assert stats['coverage'] == dict(unknown=1, incomplete=1)


def test_eta_requires_samples_for_all_remaining_work(tmp_path):
    with RunEvents(tmp_path) as run:
        run.plan({'model_analysis': 2, 'source_acquisition': 1})
        assert run.eta()['remaining_seconds'] is None
        run.samples = {'model_analysis': [10, 12], 'source_acquisition': [1, 3]}
        assert run.eta()['remaining_seconds'] == [15.8, 40.5]
        assert run.eta()['confidence'] == 'low'


def test_monotonic_events_have_same_run_id_and_sequence(tmp_path):
    updates = []
    with RunEvents(tmp_path, updates.append, run_id='fixed') as run:
        with run.operation('source_acquisition', paper_id='paper'):
            pass
    events = [json.loads(line) for line in (tmp_path/'log/run_events/fixed.jsonl').read_text().splitlines()]
    assert {e['run_id'] for e in events} == {'fixed'}
    assert [e['event_seq'] for e in events] == list(range(1, len(events)+1))
    assert any(e['status'] == 'completed' and e['duration_ms'] >= 0 for e in events)


def test_stale_run_and_heartbeat_cannot_replace_terminal_state(tmp_path):
    set_weekly_report_job_state(tmp_path, dict(run_id='new', status='running'))
    set_weekly_report_job_state(tmp_path, dict(message='old'), expected_run_id='old')
    assert 'message' not in read_config_ui_runtime_state(tmp_path)['report_job']
    set_weekly_report_job_state(tmp_path, dict(status='success'), expected_run_id='new')
    set_weekly_report_job_state(tmp_path, dict(heartbeat_at='later'), expected_run_id='new', running_only=True)
    assert 'heartbeat_at' not in read_config_ui_runtime_state(tmp_path)['report_job']


def test_fixed_stage_percent_eta_removed():
    from sciencemonitor.config_ui_report_jobs import _estimate_total_seconds
    assert _estimate_total_seconds(100, 'summary_generation', 0, 0) is None


def test_operation_timestamp_does_not_reset_job_elapsed_origin(tmp_path):
    from sciencemonitor.config_ui_report_jobs import _run_report_job_worker
    origin='2026-11-18T00:00:00+00:00'
    set_weekly_report_job_state(tmp_path, dict(run_id='fixed',status='running',started_at=origin))
    def execute(project, params, progress_callback):
        progress_callback(dict(operation='model_analysis',status='started',started_at='2026-11-18T00:01:00+00:00'))
        job=read_config_ui_runtime_state(project)['report_job']
        assert job['started_at']==origin
        assert job['operation_started_at']=='2026-11-18T00:01:00+00:00'
        return dict(message='done',path='')
    with patch('sciencemonitor.config_ui_report_jobs.execute_report_action',side_effect=execute):
        _run_report_job_worker(tmp_path,dict(_run_id='fixed'))
    assert read_config_ui_runtime_state(tmp_path)['report_job']['started_at']==origin
