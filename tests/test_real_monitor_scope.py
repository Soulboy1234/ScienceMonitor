"""Replay frozen, unmodified collected metadata through the real scope entries."""
from dataclasses import fields
from datetime import date
import json
from pathlib import Path

import pytest

from sciencemonitor.config import load_sources, load_topics
from sciencemonitor.models import Paper
from sciencemonitor.monitor_scope import monitor_scope_decision
from sciencemonitor.pipeline import ScienceMonitor
from sciencemonitor.topics import TopicClassifier
from sciencemonitor.utils import clean_abstract_text

ROOT = Path(__file__).resolve().parents[1]
CASES = json.loads((ROOT / 'tests/fixtures/real_monitor_scope_cases.json').read_text())
RECORDS = {item['row']['doi'].lower(): item for item in CASES['records']}
SOURCES = {source.id: source for source in load_sources(ROOT / 'config/sources.json')}


def paper_from_row(row):
    values = {field.name: row[field.name] for field in fields(Paper) if field.name in row}
    values['published_date'] = date.fromisoformat(row['published_date'])
    for name in ('authors', 'topics', 'topic_labels', 'notes'):
        values[name] = row[name].splitlines()
    return Paper(**values)


def scope_monitor():
    monitor = ScienceMonitor.__new__(ScienceMonitor)
    monitor.classifier = TopicClassifier(load_topics(ROOT / 'config/topics.json'))
    return monitor


@pytest.mark.parametrize('doi', CASES['positive_cases'])
def test_verified_real_papers_survive_original_source_and_history(doi):
    row = RECORDS[doi]['row']
    fresh = next(item for item in CASES['crossref_verified'] if item['doi'].lower() == doi)
    assert fresh['title'] == row['title']
    assert clean_abstract_text(fresh['abstract']) == row['abstract']
    assert fresh['url'] and fresh['retrieved_at']
    monitor = scope_monitor()
    paper = paper_from_row(row)
    source = SOURCES[paper.source_id]
    assert source.mode == RECORDS[doi]['actual_source_mode']
    assert source.mode == ('watchlist' if doi.startswith('10.1126/') else 'full')
    result = monitor.classifier.classify(paper, source)
    assert result.scope.decision == 'include', result.scope
    assert result.has_strong_domain_anchor
    assert monitor.classifier.should_keep(result, source)
    assert monitor._collect_kept_papers_from_source([paper], source, hydrate=False)
    assert monitor._row_in_monitor_scope(row)


@pytest.mark.parametrize('doi', CASES['negative_cases'])
def test_real_non_space_controls_stay_filtered(doi):
    row = RECORDS[doi]['row']
    monitor = scope_monitor()
    paper = paper_from_row(row)
    source = SOURCES[paper.source_id]
    assert monitor_scope_decision(paper.title, paper.abstract).decision == 'exclude'
    assert not monitor.classifier.should_keep(monitor.classifier.classify(paper, source), source)
    assert not monitor._collect_kept_papers_from_source([paper], source, hydrate=False)
    assert not monitor._row_in_monitor_scope(row)


# Reviewed from the original stored abstract during the full replay: Cassini's
# Saturn radio emissions organized by thinning of the plasma sheet. This is an
# explained additional recovery, not a DOI-specific production rule.
ADDITIONAL_RECOVERY = '10.1029/2026ja035653'
RECOVERED = set(CASES['positive_cases']) | {ADDITIONAL_RECOVERY}
THERMOSPHERE_CONTROLS = {
    '10.1029/2025gl117874', '10.1029/2025gl119835', '10.1029/2025gl120471',
}


def test_all_439_real_records_have_only_reviewed_membership_changes():
    from collections import Counter
    monitor = scope_monitor()
    counts = Counter()
    changed = set()
    for item in CASES['records']:
        row = item['row']
        doi = row['doi'].lower()
        paper = paper_from_row(row)
        source = SOURCES[paper.source_id]
        assert source.mode == item['actual_source_mode']
        decision = monitor_scope_decision(paper.title, paper.abstract)
        kept = bool(monitor._collect_kept_papers_from_source([paper], source, hydrate=False))
        history = monitor._row_in_monitor_scope(row)
        counts[decision.decision] += 1
        counts['ingestion'] += kept
        counts['history'] += history
        if doi in RECOVERED:
            assert decision.decision == 'include' and kept and history, doi
        else:
            assert decision.decision == item['scope']['decision'], doi
            assert kept == item['ingestion_kept'], doi
            assert history == item['history_kept'], doi
        if (decision.decision, kept, history) != (
            item['scope']['decision'], item['ingestion_kept'], item['history_kept'],
        ):
            changed.add(doi)
        if doi in THERMOSPHERE_CONTROLS:
            assert kept and history, doi
    assert len(CASES['records']) == 439
    assert THERMOSPHERE_CONTROLS <= RECORDS.keys()
    assert changed == RECOVERED
    assert counts == dict(include=417, uncertain=12, exclude=10, ingestion=416, history=417)


@pytest.fixture
def isolated_project(tmp_path, monkeypatch):
    import shutil
    shutil.copytree(ROOT / 'config', tmp_path / 'config',
                    ignore=shutil.ignore_patterns('local.paths.json'))
    for name, folder in [('OUTPUT', 'out'), ('STATE', 'state'), ('DATA', 'data'), ('LOG', 'log')]:
        monkeypatch.setenv('SCIENCEMONITOR_' + name + '_ROOT', str(tmp_path / folder))
    return tmp_path


def test_real_ingestion_history_and_report_membership(isolated_project):
    """Real metadata and report stats; stop analysis at its queue boundary.

    The queue consumer records test skips. No synthetic scientific response,
    remote source resolution or model generation is used in this plumbing test.
    """
    from sciencemonitor.models import SkippedArticleSummary
    from unittest.mock import patch

    selected = RECOVERED | set(CASES['negative_cases']) | THERMOSPHERE_CONTROLS
    expected = RECOVERED | THERMOSPHERE_CONTROLS
    original_rows = [RECORDS[doi]['row'] for doi in sorted(selected)]

    class FrozenCrossref:
        def fetch_recent_works(self, source, **kwargs):
            return [paper_from_row(row) for row in original_rows if row['source_id'] == source.id]

    monitor = ScienceMonitor(isolated_project, crossref_client=FrozenCrossref())
    day = date(2026, 11, 20)
    queued = []

    def inspect_queue(*, rows, skipped_summary_results, **kwargs):
        queued.extend(dict(row) for row in rows)
        skipped_summary_results.extend(
            SkippedArticleSummary(dict(row), reason='scope_queue_test') for row in rows)
        return []

    try:
        result = monitor.update(day, 1000, 1000, hydrate=False,
                                source_ids={row['source_id'] for row in original_rows})
        assert result.error_count == 0
        assert result.fetched_count == len(selected)
        assert result.kept_count == len(expected)
        ingested = monitor.storage.get_recent_papers(date(2024, 1, 1), day)
        assert {row['doi'].lower() for row in ingested} == expected
        # Historical excluded records stay stored, but do not enter analysis.
        monitor.storage.upsert_papers([paper_from_row(row) for row in original_rows])
        with patch('sciencemonitor.pipeline.generate_article_summary_results', side_effect=inspect_queue), \
             patch.object(monitor.analysis_engine, '_run_structured',
                          side_effect=AssertionError('scope replay must not invoke a model')):
            report_path, stats = monitor.generate_windowed_report(day, window_days=1000)
        assert {row['doi'].lower() for row in queued} == expected
        assert all(row['title'] == RECORDS[row['doi'].lower()]['row']['title'] and
                   row['abstract'] == RECORDS[row['doi'].lower()]['row']['abstract'] for row in queued)
        assert stats['paper_count'] == stats['skipped_summary_count'] == len(expected)
        assert stats['summarized_count'] == stats['missing_source_count'] == 0
        assert report_path.is_relative_to(isolated_project / 'out')
        assert report_path.exists()
        assert len(monitor.storage.get_recent_papers(date(2024, 1, 1), day)) == len(selected)
        assert monitor._missing_source_rows_for_report(day, 1000, []) == []
    finally:
        monitor.close()


def test_real_full_history_missing_source_queue_uses_same_scope(isolated_project):
    from unittest.mock import patch
    monitor = ScienceMonitor(isolated_project)
    day = date(2026, 11, 20)
    try:
        monitor.storage.upsert_papers([paper_from_row(item['row']) for item in CASES['records']])
        expected = {
            item['row']['fingerprint'] for item in CASES['records']
            if (item['history_kept'] or item['row']['doi'].lower() in RECOVERED)
            and not monitor._row_is_non_research(item['row']) and not item['row']['abstract'].strip()
        }
        with patch.object(monitor, '_missing_source_diagnostic_row', side_effect=dict) as diagnose:
            missing = monitor._missing_source_rows_for_report(day, 1000, [])
        assert {row['fingerprint'] for row in missing} == expected
        assert diagnose.call_count == len(expected)
        assert len(CASES['records']) == 439
        assert len(monitor.storage.get_recent_papers(date(2024, 1, 1), day)) == 434
        assert monitor.storage.conn.execute("select count(*) from paper_history").fetchone()[0] == 5
    finally:
        monitor.close()
