"""No network. Exercise the real Crossref pagination and journal parser."""
from datetime import date
import json
from types import SimpleNamespace

from sciencemonitor import source_audit
from sciencemonitor.models import SourceConfig


def _audit(monkeypatch, tmp_path, rows, total, *, maximum=100, field="online", fail_on=None):
    source = SourceConfig("sample", "Sample Journal", [], "core", "full", 1, "", "1234-5678", field)
    calls = []

    def response(self, url, params):
        calls.append(params)
        assert 'issn:1234-5678' in params['filter']
        if 'abstract' not in params['select']:
            selected = ('from-online-pub-date:' in params['filter']) == (field == 'online')
            return {"message":{"total-results":total if selected else 4321, "items":[]}}
        offset = int(params.get('offset', 0))
        if offset == fail_on:
            raise TimeoutError("source timeout")
        size = int(params["rows"])
        return {"message":{"total-results":total, "items":rows[offset:offset+size]}}

    monkeypatch.setattr(source_audit.AuditHTTP, 'get_json', response)
    monkeypatch.setattr(source_audit.time, 'sleep', lambda _: None)
    monkeypatch.setattr(source_audit, 'load_sources', lambda _: [source])
    monkeypatch.setattr(source_audit, 'load_topics', lambda _: [])
    monkeypatch.setattr(source_audit, 'TopicClassifier', lambda _: SimpleNamespace(
        classify=lambda paper, source: True, should_keep=lambda result, source: result))
    report, raw, _ = source_audit.generate_source_audit(date(2026,12,7), 7, maximum, tmp_path)
    return json.loads(raw.read_text())[0], report.read_text(), calls


def _papers(count):
    return [{'DOI':f'10.1234/id{n}', 'title':['Density variation'], 'published':{'date-parts':[[2026,12,2]]}}
            for n in range(count)]


def test_audit_reports_actual_pages_and_exact_count_when_cap_equals_total(monkeypatch, tmp_path):
    row, markdown, calls = _audit(monkeypatch, tmp_path, _papers(101), 101, maximum=101, field='pub')
    assert row['crossref_date_field']=='pub' and row['issn']=='1234-5678'
    assert row['page_count']==2 and row['limit_reached'] is False and row['max_per_source']==101
    assert row['possible_missing']=='否' and row['kept_count']==101 and row['exact_online_count']==4321
    assert len(calls)==4 and calls[1]['offset']=='100'
    assert 'ISSN' in markdown and '日期字段' in markdown and '抓取页数' in markdown and '达到上限' in markdown
    assert '| 1234-5678 | pub |' in markdown and '请检查是否需要扩大' not in markdown


def test_audit_detects_raw_cap_even_when_some_records_failed_parsing(monkeypatch, tmp_path):
    rows = _papers(100)
    del rows[0]['title']
    row, markdown, _ = _audit(monkeypatch, tmp_path, rows, 101)
    assert row['app_fetched_count']==99 and row['possible_missing']=='是'
    assert row['limit_reached'] is True and row['page_count']==1
    assert '已达到抓取上限 100' in markdown and '| 1234-5678 | online |' in markdown


def test_audit_distinguishes_failed_second_page_from_empty_window(monkeypatch, tmp_path):
    row, _, _ = _audit(monkeypatch,tmp_path,_papers(110),110,maximum=150,fail_on=100)
    assert row['limit_reached'] is None and row['page_count']==1 and row['app_fetched_count'] is None
    assert row['possible_missing']=='待核'
    empty, _, _ = _audit(monkeypatch,tmp_path,[],0)
    assert empty['limit_reached'] is False and empty['page_count']==1 and empty['app_fetched_count']==0
    assert empty['possible_missing']=='否'


def test_missing_total_is_never_interpreted_as_a_verified_empty_window():
    client=SimpleNamespace(get_json=lambda *args, **kwargs: {'message': {'items':[]}})
    count, _, error = source_audit._crossref_exact_count(
        client, '1234-5678', date(2026,12,1), date(2026,12,7), 'online')
    assert count is None and error and source_audit._possible_missing(0,count)=='待核'
