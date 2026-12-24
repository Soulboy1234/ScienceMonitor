"""Offline regressions; observed text and synthetic boundaries have explicit provenance."""
import json
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

import pytest
from tests.test_weekly_admission import reviewed_notes

from tests.test_report_quality_regressions import summaries_for_groups
from sciencemonitor.reporting_support import report_topic_memberships, validate_report_topic_memberships

FIXTURES = Path(__file__).parent / 'fixtures/weekly_report_reliability'


def observed_summaries():
    from tests.test_reporting import _sample_summary
    data = json.loads((FIXTURES / 'observed_topics.json').read_text())
    base = _sample_summary()
    return [replace(base, row={**base.row, **p}, tags=[f"对象/{g['label']}" for g in data['topic_insights'] if p['index'] in g['paper_indices']],
                    output_path=Path(f"{p['index']}.md"), note_title=p['title']) for p in data['papers']]


def test_observed_foreign_references_rejected():
    data = json.loads((FIXTURES / 'observed_topics.json').read_text())
    result = validate_report_topic_memberships(data, observed_summaries())
    assert result['topic_insights'] == []
    assert {n for i in result['reference_validation']['issues'] for n in i['foreign_indices']} == {25, 33, 35}


@pytest.mark.parametrize('text,accepted', [('Paper 1, 2', True), ('论文 1、2', True), ('Papers 1–2', True),
    ('2026 年在 110 km 的 MMS 3 观测', True), ('Paper 3', False), ('论文 99', False),
    ('Paper 1-3', False), ('Paper 1-', False), ('Paper x', False)])
def test_explicit_reference_grammar(text, accepted):
    summaries = summaries_for_groups()[:2]
    label, members = next(iter(report_topic_memberships(summaries).items()))
    item = dict(label=label, paper_indices=members, summary=text)
    result = validate_report_topic_memberships({'topic_insights': [item]}, summaries)
    assert bool(result['topic_insights']) is accepted


def test_engine_cache_revalidates_explicit_body(tmp_path):
    from tests.test_report_quality_regressions import engine_for_batch
    from datetime import date
    engine = engine_for_batch(tmp_path)
    data = json.loads((FIXTURES / 'observed_topics.json').read_text())
    with patch.object(engine, '_read_json_cache', return_value=data), \
         patch.object(engine, '_run_structured', return_value=dict(claims=[], work_implication=[])) as run:
        assert engine.analyze_report(date(2026, 11, 16), reviewed_notes(engine, observed_summaries())).topic_insights == []
    assert run.called and all(call.args[1]['name'] == 'report_section_claims' for call in run.call_args_list)


def test_direct_render_does_not_bypass_reference_guard():
    from sciencemonitor.llm import ReportAnalysis, TopicInsight
    from sciencemonitor.reporting import format_topic_section
    from sciencemonitor.reporting_support import topic_recommendation_buckets
    from sciencemonitor.config import UserPreferenceProfile
    bucket = topic_recommendation_buckets(summaries_for_groups())[0]
    rendered = '\n'.join(format_topic_section(1, bucket, preferences=UserPreferenceProfile(),
                       report_analysis=ReportAnalysis(topic_insights=[TopicInsight(bucket.display, '错误结论 Paper 99')])) )
    assert '错误结论' not in rendered


@pytest.mark.parametrize('case', json.loads((FIXTURES / 'scope_cases.json').read_text())['cases'])
def test_shared_scope_boundary(case):
    from sciencemonitor.topics import monitor_scope_decision, outside_monitor_scope
    decision = monitor_scope_decision(case['title'], case['abstract'])
    assert decision.decision == case['decision']
    assert decision.reason_codes and decision.rule_version
    assert outside_monitor_scope(case['title'], case['abstract']) == (case['decision'] == 'exclude')


def test_new_and_historical_scope_filter_share_members(tmp_path):
    from tests.test_report_quality_regressions import NOISE
    from sciencemonitor.pipeline import ScienceMonitor
    from types import SimpleNamespace
    from datetime import date
    cases = json.loads((FIXTURES / 'scope_cases.json').read_text())['cases']
    monitor = ScienceMonitor.__new__(ScienceMonitor)
    monitor.root = tmp_path
    monitor.analysis_engine = SimpleNamespace(provider='codex_local', config={})
    rows = [dict(c, doi=str(i), fingerprint=str(i)) for i, c in enumerate(cases)]
    monitor.storage = SimpleNamespace(get_recent_papers=lambda *args: rows)
    with patch('sciencemonitor.pipeline.generate_article_summary_results', return_value=[]) as generate:
        monitor.generate_article_summary_results(date(2026, 11, 16))
    selected = generate.call_args.kwargs['rows']
    assert all(row['decision'] != 'exclude' for row in selected)
    assert len(rows) == len(cases)


@pytest.mark.parametrize('text', ['This paper investigates ionospheric scintillation in 2026.', 'The papers show 30% density enhancement.', 'Paper instruments measured 110 km winds.'])
def test_ordinary_english_paper_word_is_not_a_citation(text):
    from sciencemonitor.report_references import explicit_references
    assert explicit_references(text)==(set(),[])
