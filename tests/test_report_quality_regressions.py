from dataclasses import replace
from datetime import date
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from tests.test_weekly_admission import reviewed_notes

from tests.test_reporting import _sample_summary, _write_minimal_report_project
from sciencemonitor.config import UserPreferenceProfile, load_sources, load_topics
from sciencemonitor.llm import AnalysisEngine, ReportAnalysis
from sciencemonitor.llm_contracts import build_report_prompt, build_manual_report_prompt, build_report_schema
from sciencemonitor.models import Paper
from sciencemonitor.ollama_runtime import ollama_batch
from sciencemonitor.pipeline import ScienceMonitor
from sciencemonitor.reporting import build_report, build_report_recommendation_reason, format_topic_section
from sciencemonitor.reporting_support import report_topic_memberships, topic_recommendation_buckets, validate_report_topic_memberships
from sciencemonitor.topics import TopicClassifier, outside_monitor_scope

ROOT = Path(__file__).resolve().parents[1]
NOISE = [
    ('Melting and resistivity of iron at Earth core conditions using pulsed Joule heating', 'Iron alloy composition measured with Joule heating.'),
    ('Aging in space: Space weathering age of S-type and V-type asteroid families from the Sloan Digital Sky Survey', 'Composition and interplanetary environment, machine learning.'),
    ('Constraining Pulsar Radiative Geometry via Multiwavelength Modeling', 'Plasma flow and wave modes in the magnetosphere.'),
]


@pytest.mark.parametrize('title,abstract', NOISE)
def test_actual_false_positives_are_rejected(title, abstract):
    source = next(s for s in load_sources(ROOT / 'config/sources.json') if s.id == 'science')
    paper = Paper('x', source.id, source.journal_title, source.journal_title, title, abstract, date(2026, 11, 11), '10/test', '')
    classifier = TopicClassifier(load_topics(ROOT / 'config/topics.json'))
    assert not classifier.should_keep(classifier.classify(paper, source), source)


@pytest.mark.parametrize('title,abstract', [
    ('Joule heating in the terrestrial ionosphere', 'Thermosphere composition and solar wind forcing.'),
    ('Non-monotonic oxygen ion escape from a Martian magnetosphere', 'Magnetosphere evolution and solar wind.'),
    ('Using pulsar timing to probe the terrestrial ionosphere', 'An ionospheric measurement technique.'),
])
def test_related_space_physics_remains_eligible(title, abstract):
    assert not outside_monitor_scope(title, abstract)


def test_old_database_noise_is_not_sent_to_summary_generation(tmp_path):
    monitor = ScienceMonitor.__new__(ScienceMonitor)
    monitor.root = tmp_path
    monitor.analysis_engine = SimpleNamespace(provider='codex_local', config={})
    rows = [{'title': t, 'abstract': a, 'doi': str(i)} for i, (t, a) in enumerate(NOISE)]
    good = {'title': 'Ionospheric Joule heating', 'abstract': 'TEC and thermosphere density', 'doi': 'good'}
    monitor.storage = SimpleNamespace(get_recent_papers=lambda *args: [*rows, good])
    with patch('sciencemonitor.pipeline.generate_article_summary_results', return_value=[]) as generate:
        monitor.generate_article_summary_results(date(2026, 11, 11))
    assert generate.call_args.kwargs['rows'] == [good]
    missing = monitor._missing_source_rows_for_report(date(2026, 11, 11), 7, [])
    assert all(row['doi'] == 'good' for row in missing)
    assert len(rows) == 3  # stored history was not deleted


def summaries_for_groups():
    base = _sample_summary()
    return [replace(base, row={**base.row, 'doi': f'10/test-{i}'}, output_path=Path(f'{i}.md'),
                    note_title=f'paper {i}', tags=[f'对象/测试主题{group}'])
            for i, group in enumerate([0, 0, 1, 1, 2, 2, 3, 3, 4, 4])]


def test_topic_memberships_prompt_validation_and_display_agree(tmp_path):
    summaries = summaries_for_groups()
    groups = report_topic_memberships(summaries)
    assert len(groups) == 4
    label, indices = next(iter(groups.items()))
    prefs = UserPreferenceProfile()
    for prompt in [build_report_prompt(date.today(), summaries, prefs), build_manual_report_prompt(date.today(), summaries)]:
        assert f'{label}: paper_indices={indices}' in prompt
    props = build_report_schema(summaries)['schema']['properties']['topic_insights']['items']
    assert 'paper_indices' in props['required']
    valid = {'label': label, 'paper_indices': indices, 'summary': '本组观测结果。'}
    wrong = {**valid, 'paper_indices': [100]}
    missing = {'label': label, 'summary': '旧版未绑定分析'}
    cleaned = validate_report_topic_memberships({'topic_insights': [wrong, missing, valid]}, summaries)
    assert cleaned['topic_insights'] == [valid]
    _write_minimal_report_project(tmp_path)
    text, stats = build_report(date.today(), summaries, root=tmp_path, require_analysis=False)
    assert text.count('### 主题 ') == stats['topic_recommendation_count'] == 4
    assert stats['topic_candidate_count'] == 5


def test_topic_links_include_all_evidence_members():
    base = summaries_for_groups()[0]
    summaries = [replace(base, row={**base.row, 'doi':f'10/test-link-{i}'}, output_path=Path(f'{i}.md'), note_title=f'paper {i}') for i in range(6)]
    bucket = topic_recommendation_buckets(summaries)[0]
    text = '\n'.join(format_topic_section(1, bucket, preferences=UserPreferenceProfile()))
    for i in range(6):
        assert f'{i}' in text
    assert text.count('[[') == 6


def test_specific_recommendation_survives_rendering():
    reason = 'GOLD温度提供独立的热层密度约束，可用于检验密度同化中的季节性偏差。'
    assert build_report_recommendation_reason(replace(_sample_summary(), recommendation=reason)) == reason


def engine_for_batch(tmp_path, keep_alive=0):
    engine = AnalysisEngine(tmp_path)
    engine.provider = 'ollama_api'
    engine.config['ollama_api'] = {'model': 'test-model', 'keep_alive': keep_alive, 'batch_keep_alive': '5m'}
    with patch("sciencemonitor.task_model.installed_digest", return_value="offline"):
        engine._ensure_supported_provider()
    return engine


def test_nested_batch_releases_once_and_restores_settings_on_failure(tmp_path):
    engine = engine_for_batch(tmp_path)
    original = dict(engine.config['ollama_api'])
    with patch('sciencemonitor.ollama_runtime.release_model') as release:
        with pytest.raises(RuntimeError, match='task failed'):
            with ollama_batch(engine):
                with ollama_batch(engine):
                    assert engine._ollama_settings_for_request('article_1')['keep_alive'] == '5m'
                    engine._ollama_batch_used = True
                release.assert_not_called()
                raise RuntimeError('task failed')
        release.assert_called_once_with({**original, "model_digest": "offline"})
    assert engine._ollama_settings_for_request('article_2')['keep_alive'] == 0
    assert engine.config['ollama_api'] == original


def test_cache_only_and_explicit_residency_do_not_unload(tmp_path):
    engine = engine_for_batch(tmp_path)
    with patch('sciencemonitor.ollama_runtime.release_model') as release:
        with ollama_batch(engine):
            pass
        release.assert_not_called()
        engine.config['ollama_api']['keep_alive'] = -1
        with ollama_batch(engine):
            assert engine._ollama_settings_for_request('article_1')['keep_alive'] == -1
        release.assert_not_called()


def test_timing_fields_survive_api_and_usage_log(tmp_path):
    engine = engine_for_batch(tmp_path)
    data = {'message': {'content': '{"body":"ok"}'}, 'prompt_eval_count': 12, 'eval_count': 8,
            'total_duration': 8000000000, 'load_duration': 2000000000,
            'prompt_eval_duration': 1000000000, 'eval_duration': 5000000000}
    schema = {'name': 'test', 'schema': {'type': 'object', 'properties': {'body': {'type': 'string'}}, 'required': ['body']}}
    with patch('sciencemonitor.llm_api_support.local_chat', return_value=data):
        assert engine._run_ollama_structured('test', schema, 'article_test') == {'body': 'ok'}
    event = json.loads((tmp_path / 'log/token_monitor/api_usage.jsonl').read_text())
    assert event['total_tokens'] == 20
    assert event['load_duration_ns'] == 2000000000
    assert event['eval_duration_ns'] == 5000000000
    assert event['request_duration_ns'] >= 0


def test_release_failure_does_not_replace_original_error(tmp_path, caplog):
    engine = engine_for_batch(tmp_path)
    with patch('sciencemonitor.ollama_runtime.release_model', side_effect=RuntimeError('release failed')):
        with pytest.raises(ValueError, match='original task error'):
            with ollama_batch(engine):
                engine._ollama_batch_used = True
                raise ValueError('original task error')
    assert 'release failed' in caplog.text
    assert engine._ollama_batch_depth == 0


def test_engine_discards_foreign_topic_indices_before_caching(tmp_path):
    engine = engine_for_batch(tmp_path)
    summaries = reviewed_notes(engine, summaries_for_groups())
    label = next(iter(report_topic_memberships(summaries)))
    payload = {'topic_insights': [{'label': label, 'summary': 'foreign evidence', 'paper_indices': [99]}]}
    clean = dict(topic_insights=[], evidence_sections=[])
    with patch.object(engine, '_run_structured', side_effect=[payload, clean]) as generate, \
         patch.object(engine, '_write_json_cache', wraps=engine._write_json_cache) as save:
        rejected = engine.analyze_report(date(2026, 11, 11), summaries)
        assert rejected.topic_insights == [] and rejected.batch_diagnostics[0]['fallback']
        save.assert_not_called()
        assert not engine.analyze_report(date(2026, 11, 11), summaries).batch_diagnostics
        assert not engine.analyze_report(date(2026, 11, 11), summaries).batch_diagnostics
        assert generate.call_count == 2
        save.assert_called_once()
