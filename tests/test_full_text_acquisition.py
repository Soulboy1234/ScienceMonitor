from pathlib import Path
import json
import time
from unittest.mock import patch

from sciencemonitor.full_text_acquisition import acquire_full_text, retry_due, valid_article_text
from sciencemonitor.article_fetch import resolve_summary_source_material
from tests.test_article_fetch import FakeCrossrefClient

DOI = '10.1234/test'
TITLE = 'Thermospheric density response during major geomagnetic storms'
TEXT = TITLE + '\n' + DOI + '\nAbstract\n' + 'Density observations show changes during storms. ' * 80 + '\n1. Introduction\n2. Methods\n3. Results\n4. Conclusions\n'

class HTTP:
    timeout = 20
    def __init__(self, responses):
        self.responses = responses
        self.calls = []
    def get_bytes(self, url, **kwargs):
        self.calls.append(url)
        value = self.responses[url]
        if isinstance(value, Exception):
            raise value
        return value if isinstance(value, bytes) else value.encode()
    def get_text(self, url, **kwargs):
        return self.get_bytes(url, **kwargs).decode()


def pdf_bytes(text=TEXT):
    import pymupdf
    doc = pymupdf.open()
    for offset in range(0, len(text), 1800):
        page = doc.new_page()
        page.insert_textbox((30, 30, 560, 810), text[offset:offset+1800], fontsize=10)
    result = doc.tobytes()
    doc.close()
    return result


def test_direct_pdf_validated_cached_and_reused(tmp_path):
    http = HTTP({'https://publisher.test/p.pdf': pdf_bytes()})
    r = acquire_full_text(tmp_path, DOI, TITLE, http, ['https://publisher.test/p.pdf'])
    assert r['scientific_text'] and Path(r['pdf_path']).exists()
    assert acquire_full_text(tmp_path, DOI, TITLE, http, [])['scientific_text']
    assert len(http.calls) == 1


def test_openalex_repository_even_with_existing_abstract(tmp_path):
    repo = 'https://repository.test/p.pdf'
    oa = {'doi': 'https://doi.org/'+DOI, 'locations': [{'pdf_url': repo, 'is_oa': True}]}
    http = HTTP({'https://api.openalex.org/works/https://doi.org/'+DOI: json.dumps(oa), repo: pdf_bytes()})
    material = resolve_summary_source_material(doi=DOI,url='',title=TITLE,journal='JGR',abstract='Existing abstract',authors=[],published_date='',http=http,crossref=FakeCrossrefClient(),project_root=tmp_path)
    assert not material.abstract_only
    assert material.source_kind == 'downloaded_pdf'
    assert material.scientific_text


def test_invalid_pdf_does_not_count_as_fulltext(tmp_path):
    http = HTTP({'https://publisher.test/p.pdf': b'<html>Access denied</html>'})
    r = acquire_full_text(tmp_path, DOI, TITLE, http, ['https://publisher.test/p.pdf'])
    assert not r.get('scientific_text')
    assert not list((tmp_path/'data').rglob('*.pdf'))
    assert r['diagnostics']


def test_negative_cache_and_forced_retry(tmp_path):
    http = HTTP({})
    acquire_full_text(tmp_path, DOI, TITLE, http, [])
    n = len(http.calls)
    assert not retry_due(tmp_path, DOI, TITLE)
    acquire_full_text(tmp_path, DOI, TITLE, http, [])
    assert len(http.calls) == n
    acquire_full_text(tmp_path, DOI, TITLE, http, [], retry=True)
    assert len(http.calls) > n


def test_identity_and_body_validation():
    assert valid_article_text(TEXT, DOI, TITLE)
    assert not valid_article_text(TEXT, '10.1234/other', 'Solar corona magnetic reconnection observational evidence')
    assert not valid_article_text(TITLE+'\n'+DOI+'\nAbstract '+ 'word '*700, DOI,TITLE)
    assert not valid_article_text('Supporting Information\n'+TEXT, DOI,TITLE)


def test_bad_openalex_identity_cannot_supply_candidates(tmp_path):
    api='https://api.openalex.org/works/https://doi.org/'+DOI
    http=HTTP({api: json.dumps({'doi':'https://doi.org/10.1234/other','locations':[{'pdf_url':'https://wrong.test/p.pdf','is_oa':True}]})})
    acquire_full_text(tmp_path,DOI,TITLE,http,[])
    assert 'https://wrong.test/p.pdf' not in http.calls


def test_total_request_budget_and_timeout_restored(tmp_path):
    http=HTTP({})
    with patch('sciencemonitor.full_text_acquisition.time.monotonic',side_effect=[0,0,50,50]):
        acquire_full_text(tmp_path,DOI,TITLE,http,['https://p.test/a.pdf'])
    assert not http.calls
    assert http.timeout==20


def test_crossref_outage_does_not_block_pdf_discovery(tmp_path):
    api='https://api.openalex.org/works/https://doi.org/'+DOI
    repo='https://repository.test/p.pdf'
    http=HTTP({api:json.dumps({'doi':'https://doi.org/'+DOI,'locations':[{'pdf_url':repo,'is_oa':True}]}),repo:pdf_bytes()})
    crossref=FakeCrossrefClient()
    crossref.lookup_work_by_doi=lambda _: (_ for _ in ()).throw(TimeoutError())
    material=resolve_summary_source_material(doi=DOI,url='',title=TITLE,journal='',abstract='existing',authors=[],published_date='',http=http,crossref=crossref,project_root=tmp_path)
    assert material.source_kind=='downloaded_pdf'
    assert any('Crossref: TimeoutError' in d for d in material.diagnostics)


def test_arxiv_requires_close_title_match():
    from sciencemonitor.full_text_discovery import discover_locations
    atom='<feed xmlns="http://www.w3.org/2005/Atom"><entry><title>'+TITLE+'</title><link type="application/pdf" href="https://arxiv.org/pdf/1234.56789"/></entry><entry><title>Other solar study</title><link type="application/pdf" href="https://arxiv.org/pdf/wrong"/></entry></feed>'
    assert discover_locations(atom,'arXiv',DOI,TITLE)==['https://arxiv.org/pdf/1234.56789']


def test_cached_fulltext_upgrades_only_abstract_notes(tmp_path):
    from types import SimpleNamespace
    from sciencemonitor.full_text_acquisition import can_upgrade_summary
    http=HTTP({'https://publisher.test/p.pdf':pdf_bytes()})
    acquire_full_text(tmp_path,DOI,TITLE,http,['https://publisher.test/p.pdf'])
    row={'doi':DOI,'title':TITLE}
    def unexpected():
        raise AssertionError('Cache should avoid network')
    assert can_upgrade_summary(SimpleNamespace(tags=['信息来源/仅摘要']),row,tmp_path,http,unexpected)
    assert not can_upgrade_summary(SimpleNamespace(tags=[]),row,tmp_path,http,unexpected)


def test_retry_command_does_not_write_output(tmp_path):
    from types import SimpleNamespace
    from sciencemonitor.full_text_cli import handle_fulltext
    from sciencemonitor.article_fetch import SummarySourceMaterial
    output=tmp_path/'vault';output.mkdir();note=output/'existing.md';note.write_text('untouched')
    row={'doi':DOI,'title':TITLE,'abstract':'a','url':''}
    storage=SimpleNamespace(get_recent_papers=lambda *a:[row],get_paper_by_doi=lambda d:row)
    args=SimpleNamespace(date='2026-11-11',window_days=7,doi=[DOI],retry=True)
    with patch('sciencemonitor.full_text_cli.resolve_summary_source_material',return_value=SummarySourceMaterial(source_kind='downloaded_pdf',scientific_text=TEXT)) as resolver:
        assert handle_fulltext(args,SimpleNamespace(root=tmp_path,storage=storage))==0
    assert resolver.call_args.kwargs['retry_full_text']
    assert note.read_text()=='untouched'
    assert list(tmp_path.iterdir())==[output]


def test_expired_failure_can_be_retried(tmp_path):
    http=HTTP({})
    with patch('sciencemonitor.full_text_acquisition.time.time',return_value=time.time()-90000):
        acquire_full_text(tmp_path,DOI,TITLE,http,[])
    assert retry_due(tmp_path,DOI,TITLE)


def test_downloaded_pdf_changes_llm_cache_identity(tmp_path):
    from sciencemonitor.llm import AnalysisEngine
    engine=AnalysisEngine(tmp_path)
    row={'doi':DOI,'title':TITLE,'abstract':'Abstract only','fingerprint':'x','summary_source_kind':'crossref_abstract','source_name':'JGR','published_date':'2026-11-11','topic_labels':'热层','authors':''}
    previous=engine._article_cache_key(row)
    row.update(abstract=TEXT,summary_source_kind='downloaded_pdf')
    assert engine._article_cache_key(row)!=previous
    prompt=engine._build_article_prompt(row)
    assert '公开PDF全文整理稿' in prompt


def test_upgrade_flags_have_independent_semantics(tmp_path):
    from dataclasses import replace
    from tests.test_reporting import _sample_summary
    from sciencemonitor.article_summaries import generate_article_summary_results
    existing=replace(_sample_summary(),tags=['信息来源/仅摘要'],output_path=tmp_path/'out/existing.md')
    existing.output_path.parent.mkdir();existing.output_path.write_text('# existing #信息来源/仅摘要')
    updated=replace(existing,tags=['对象/热层/密度'],source_status='full_text')
    template=Path(__file__).resolve().parents[1]/'config/templates/article_summary_template.md'
    for reuse,upgrade in [(True,False),(True,True),(False,False),(False,True)]:
        with patch('sciencemonitor.article_summaries.index_existing_summary_files',return_value={existing.row['doi']:existing.output_path}), patch('sciencemonitor.article_summaries.load_existing_summary_result',return_value=existing), patch('sciencemonitor.article_summaries.can_upgrade_summary',return_value=True) as check, patch('sciencemonitor.article_summaries._generate_summary_result_for_row',return_value=updated) as generate, patch('sciencemonitor.article_summaries.refresh_pending_tag_files'):
            result=generate_article_summary_results([existing.row],template,tmp_path/'out',root=tmp_path,require_analysis=False,reuse_existing_summaries=reuse,upgrade_abstract_summaries=upgrade)
        assert result==([existing] if reuse and not upgrade else [updated])
        assert check.call_count==int(reuse and upgrade)
        assert generate.call_count==int(not reuse or upgrade)
