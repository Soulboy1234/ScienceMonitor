from pathlib import Path
import pytest

from sciencemonitor.output_guard import merge_note, publish, attachment_path
from sciencemonitor.article_summary_markdown import upsert_related_reports_section

def test_reanalysis_preserves_manual_areas_and_timestamp(tmp_path):
    old = """----
- old paper
- 「文中引用」
	1. Personal [[quote]]
- 「好句子」
	1. manual text
- 「关联报告」
	1. [[old]]

----
记录时间戳: 2026-01-01 01:02:03
my tail
<!-- sciencemonitor-analysis:{} -->
"""
    new = old.replace("old paper","new paper").replace("manual text","暂留空。").replace("Personal [[quote]]","").replace("[[old]]","").replace("2026-01-01","2026-12-16").replace("my tail\n","")
    result = merge_note(old, new)
    assert result == old.replace("old paper","new paper")
    assert merge_note(result, new) == result
    assert "my tail" in upsert_related_reports_section(result, ["[[new]]"])

def test_atomic_publish_noop_conflict_and_backup(tmp_path):
    doc = tmp_path/'out/test.md'
    publish(tmp_path, {doc:(None,b'first')})
    before = doc.stat().st_mtime_ns
    publish(tmp_path,{doc:(b'first',b'first')})
    assert doc.stat().st_mtime_ns == before
    with pytest.raises(RuntimeError):
        publish(tmp_path,{doc:(b'stale',b'bad')})
    assert doc.read_bytes() == b'first'
    publish(tmp_path,{doc:(b'first',b'new')})
    assert any(p.read_bytes()==b'first' for p in (tmp_path/'data/output_backups').rglob('*.bak'))

def test_rollback_and_attachment_collision(tmp_path,monkeypatch):
    a,b = tmp_path/'paper.pdf', tmp_path/'paper.md'
    a.write_bytes(b'original'); b.write_bytes(b'keep')
    collision = attachment_path(a,b'other')
    assert collision != a and attachment_path(a,b'original') == a
    replace=Path.replace
    def fail(self,target):
        if target == b: raise OSError("disk full")
        return replace(self,target)
    monkeypatch.setattr(Path,'replace',fail)
    with pytest.raises(OSError):
        publish(tmp_path,{collision:(None,b'other'),b:(b'keep',b'new')})
    assert a.read_bytes()==b'original' and not collision.exists() and b.read_bytes()==b'keep'


def test_audit_honors_retry_after(monkeypatch):
    from sciencemonitor.source_audit import AuditHTTP
    from urllib.error import HTTPError
    from sciencemonitor.http import HTTPClient
    pending = [HTTPError("test",429,"slow",{"Retry-After":"4"},None), {"ok":True}]
    def mock(self,*a,**k):
        v=pending.pop(0)
        if isinstance(v,Exception): raise v
        return v
    delays=[]
    monkeypatch.setattr(HTTPClient,"get_json",mock)
    monkeypatch.setattr("sciencemonitor.source_audit.time.sleep",delays.append)
    assert AuditHTTP().get_json("test")=={"ok":True}
    assert sum(delays)>=4


def test_paper_updates_preserve_prior_version_and_merge_doi(tmp_path):
    from sciencemonitor.models import Paper
    from sciencemonitor.storage import Storage
    from datetime import date
    from dataclasses import replace
    store=Storage(tmp_path/'db')
    paper=Paper('a','source','journal','journal','old','useful',date(2026,1,1),'10.1/ABC','url')
    store.upsert_papers([paper])
    store.upsert_papers([replace(paper,fingerprint="b",doi='https://doi.org/10.1/abc',title="corrected",published_date=date(2026,1,3),abstract="")])
    rows=store.get_recent_papers(date(2026,1,1),date(2026,1,3))
    assert len(rows)==1 and rows[0]['title']=='corrected' and rows[0]['abstract']=='useful'
    assert store.conn.execute("select count(*) from paper_history").fetchone()[0]==1
    store.close()


def test_crossref_pages_to_user_limit():
    from sciencemonitor.crossref import CrossrefClient
    from sciencemonitor.models import SourceConfig
    from datetime import date
    class Pages:
        def get_json(self,url,params):
            offset=int(params.get('offset',0))
            items=[{'title':[f'Paper {n}'],'issued':{'date-parts':[[2026,1,1]]}} for n in range(offset,offset+int(params["rows"]))]
            return {'message':{'total-results':105,'items':items}}
    client=CrossrefClient(Pages())
    papers=client.fetch_recent_works(SourceConfig("id","journal",[],"core","full",1,""),date.today(),date.today(),102)
    assert len(papers)==102 and client.limit_reached and client.page_count==2


def test_private_paths_never_render():
    from sciencemonitor.models import SkippedArticleSummary
    from sciencemonitor.reporting import format_missing_source_section
    row=dict(doi="10.1/test",url="",title='Title',published_date='2026-01-01',source_name='Test',authors='Me',
             summary_source_diagnostics='Traceback /Users/abc/data/private.json')
    md='\n'.join(format_missing_source_section([], [SkippedArticleSummary(row,reason='incomplete',error='bad /Users/abc/thing')]))
    assert '/Users/' not in md and 'Traceback' not in md


def test_index_preserves_personal_notes_and_handwritten_lines(tmp_path):
    from sciencemonitor.article_index import sync_out_library
    out=tmp_path/'out'
    note=out/'auto/deep_reads/test.md'
    note.parent.mkdir(parents=True)
    note.write_text('# 论文深度阅读报告\n- Obsidian 索引挂接：\n1. [[article_index/sub_index/old|old]]\n我的备注\n----\n')
    personal=out/'my_work/personal.md'
    personal.parent.mkdir()
    personal.write_text('[[test]]')
    sync_out_library(tmp_path)
    assert '我的备注' in note.read_text() and personal.read_text()=='[[test]]'
    snapshot={f:f.stat().st_mtime_ns for f in out.rglob('*.md')}
    sync_out_library(tmp_path)
    assert snapshot=={f:f.stat().st_mtime_ns for f in out.rglob('*.md')}


def test_batches_require_separate_work_evidence(tmp_path, monkeypatch):
    import json
    from datetime import date
    from tests.test_report_evidence import materials
    from tests.test_report_quality_regressions import engine_for_batch
    from sciencemonitor.report_batches import bounded_report_payload
    engine = engine_for_batch(tmp_path)
    def respond(prompt,schema,name,**kwargs):
        assert 'work_implication' in schema['schema']['required']
        paper = next(iter(json.loads(prompt.split('\n',1)[1])['papers'].values()))
        ref = dict(paper_id=paper['paper_id'],fragment_id=next(iter(paper['fragments'])))
        return {'claims':[], 'work_implication':[dict(text='',evidence=[ref])]}
    monkeypatch.setattr(engine,'_run_structured',respond)
    payload=bounded_report_payload(engine,date.today(),materials(),'abc')
    assert [s['section'] for s in payload['evidence_sections']]==['work_implication']


def test_review_status_survives_reuse_and_excludes_unverified_claims():
    from datetime import date
    from types import SimpleNamespace
    from dataclasses import replace
    from sciencemonitor.summary_coverage import attach_analysis_metadata, read_coverage_marker
    from sciencemonitor.reporting import build_report
    from tests.test_report_evidence import materials
    analysis=SimpleNamespace(coverage={"analysis_coverage":"complete","science_review":{"status":"needs_review"}})
    rendered, meta=attach_analysis_metadata("test",analysis,None,[], "text","claim","reason")
    assert read_coverage_marker(rendered)==meta and meta["science_status"]=="needs_review"
    item=replace(materials()[0],body="未核实的断言",**meta)
    markdown,stats=build_report(date(2026,12,7), [item])
    assert "未核实的断言" not in markdown
    assert stats['paper_count']==stats['generated_count']==stats['review_pending_count']==1
    assert stats['skipped_summary_count']==0 and "已生成，待复核" in markdown
    assert stats['summarized_count']==0


def test_malformed_manual_area_fails_closed():
    with pytest.raises(RuntimeError):
        merge_note("- 「好句子」\n手录\n记录时间戳: old","记录时间戳: new")


def test_storage_conflicting_identity_does_not_replace(tmp_path):
    from sciencemonitor.models import Paper
    from sciencemonitor.storage import Storage
    from datetime import date
    from dataclasses import replace
    store=Storage(tmp_path/'db')
    paper=Paper('a','source','journal','journal','old','useful',date(2026,1,1),'10.1/abc','url')
    store.upsert_papers([paper,replace(paper,doi='10.1/def')])
    assert store.get_paper_by_doi('10.1/abc') and not store.get_paper_by_doi('10.1/def')
    assert store.conn.execute('select count(*) from paper_conflicts').fetchone()[0]==1
    store.close()


def test_index_day_to_day_requires_a_primary_subject(tmp_path):
    from sciencemonitor.article_index import infer_sub_index_pages
    note=tmp_path/'热层密度与卫星阻力响应 深度解读.md'
    note.write_text('# 论文深度阅读报告\n### 一句话总述\n与 day-to-day thermosphere variability 数据对照。\n')
    assert "2.18 - Day-to-Day" not in infer_sub_index_pages(note,tmp_path)
    note.write_text('- **题目**：Day-to-day thermosphere variability\n'+note.read_text())
    assert "2.18 - Day-to-Day" in infer_sub_index_pages(note,tmp_path)


def test_report_publish_idempotence_and_staged_rollback(tmp_path):
    from sciencemonitor.reporting import write_report
    from datetime import date
    day=date(2026,12,7)
    old="- 生成时间：2026-12-07T10:00:00 UTC\n"
    path=write_report(tmp_path/'reports',day,old,project=tmp_path)
    stamp=path.stat().st_mtime_ns
    write_report(path.parent,day,old.replace('10:00','12:10'),project=tmp_path)
    assert path.read_text()==old and path.stat().st_mtime_ns==stamp
    with pytest.raises(RuntimeError):
        write_report(path.parent,day,"new",project=tmp_path,changes={tmp_path/'a':(b'deleted',b'edit')})
    assert path.read_text()==old and (path.parent/'latest.md').read_text()==old


def test_distinct_same_doi_notes_and_manual_backlink_annotation_survive(tmp_path):
    from sciencemonitor.article_summary_markdown import index_existing_summary_files
    (tmp_path/'config').mkdir()
    (tmp_path/'config/runtime.json').write_text('{"safety":{"allow_output_deletions":true}}')
    out=tmp_path/'out'
    out.mkdir()
    for name in ("a","b"):
        (out/(name+".md")).write_text("- [DOI](https://doi.org/10.1000/x)\n手录"+name)
    index_existing_summary_files(out,root=tmp_path)
    assert len(list(out.glob('*.md')))==2
    text="- 「关联报告」\n\t1. [[旧报告]] 手写备注\n\n----\n记录时间戳: now"
    assert '手写备注' in upsert_related_reports_section(text,['[[新报告]]'])


def test_review_marker_cross_paper_or_modified_content_needs_review(tmp_path):
    import json
    from sciencemonitor.summary_coverage import note_needs_reanalysis, preserve_coverage_marker
    manifests=tmp_path/'data/analysis_manifests'
    manifests.mkdir(parents=True)
    Path(manifests/'m.json').write_text(json.dumps(dict(paper_id='10.1000/wrong',analysis_coverage='complete',strategy='direct')))
    note=tmp_path/'a.md'
    note.write_text(preserve_coverage_marker("data",dict(source_status='full_text',analysis_coverage='complete',analysis_manifest='m.json')))
    assert note_needs_reanalysis(note,tmp_path,doi='10.1000/right')


def test_persisted_note_rechecks_the_model_and_prompt(tmp_path):
    from sciencemonitor.summary_coverage import note_needs_reanalysis, preserve_coverage_marker
    from tests.test_report_quality_regressions import engine_for_batch
    from types import SimpleNamespace
    from sciencemonitor.summary_coverage import attach_analysis_metadata
    engine=engine_for_batch(tmp_path)
    row=dict(doi="10.1000/p",title="Title",abstract="first",authors="",source_name="",topic_labels="",published_date="")
    contract=engine._article_cache_key(row)
    note=tmp_path/'a.md'
    text,meta=attach_analysis_metadata("test",SimpleNamespace(coverage={"analysis_coverage":"complete","note_contract":contract}),None,[], "text","claim","reason")
    note.write_text(text)
    assert meta["note_contract"]==contract
    assert not note_needs_reanalysis(note,tmp_path,engine=engine,row=row)
    assert note_needs_reanalysis(note,tmp_path,engine=engine,row={**row,"abstract":"changed"})
    engine.config["ollama_api"]["model"]="different"
    assert note_needs_reanalysis(note,tmp_path,engine=engine,row=row)


def test_explicit_analysis_request_never_uses_curated_override():
    from sciencemonitor.article_summaries import resolve_article_analysis
    from unittest.mock import Mock
    engine=Mock()
    row={"doi":"10.1029/2025JA034386"}
    assert resolve_article_analysis(row,engine,0) is engine.analyze_article.return_value


def test_no_fulltext_to_abstract_overwrite(tmp_path):
    from sciencemonitor.article_summaries import _generate_summary_result_for_row
    from sciencemonitor.summary_coverage import preserve_coverage_marker
    from sciencemonitor.analysis_capacity import IncompleteAnalysis
    from types import SimpleNamespace
    path=tmp_path/'note.md'
    old=preserve_coverage_marker('original',dict(source_status='full_text',analysis_coverage='complete'))
    path.write_text(old)
    row=dict(doi='10.1000/example',title='Title',abstract='Abstract',notes='')
    with pytest.raises(IncompleteAnalysis):
        _generate_summary_result_for_row(row,effective_row=row,source_material=SimpleNamespace(abstract_only=True),
            template_text='',output_dir=tmp_path,analysis_engine=None,index=0,used_paths=set(),project=tmp_path,
            require_analysis=True,existing_output_path=path)
    assert path.read_text()==old


def test_canonical_identity_reaches_links_and_index(tmp_path):
    from sciencemonitor.article_summary_meta import build_doi_url
    from sciencemonitor.article_index import extract_doi
    assert build_doi_url("https://doi.org/10.1000/paper_a","")=="https://doi.org/10.1000/paper_a"
    assert extract_doi("- [DOI](https://doi.org/10.1000/paper_a)\n")== "10.1000/paper_a"
    assert extract_doi("引用 https://doi.org/10.1000/reference") == ""


def test_index_sees_latest_doi_topics_after_db_refresh(tmp_path):
    from sciencemonitor.article_index import load_doi_topics
    from sciencemonitor.models import Paper
    from sciencemonitor.storage import Storage
    from dataclasses import replace
    from datetime import date
    storage=Storage(tmp_path/'data/science_monitor.db')
    row=Paper('a','source','journal','journal','title','abstract',date.today(),'https://doi.org/10.1234/TEST','url',topic_labels=['热层'])
    storage.upsert_papers([row])
    assert storage.get_paper_by_doi('10.1234/test')['doi']=='10.1234/test'
    assert load_doi_topics(tmp_path)['10.1234/test']==['热层']
    storage.upsert_papers([replace(row,topic_labels=['磁层'])])
    assert load_doi_topics(tmp_path)['10.1234/test']==['磁层']
    storage.close()


def test_deep_read_output_tag_review_uses_experiment_not_motivation(tmp_path):
    import shutil
    from sciencemonitor.tag_review import _review_tag_rows
    shutil.copytree(Path(__file__).parents[1]/'config',tmp_path/'config',ignore=shutil.ignore_patterns("local.paths.json"))
    path=tmp_path/"out/auto/deep_reads/CHAMP热层密度.md"
    text="""# 论文深度阅读报告
- [DOI](https://doi.org/10.1000/x) #仪器/CHAMP #仪器/GRACE
### 为什么做
传统的Kp指数或Dst指数存在局限性。
### 如何做
观测使用 CHAMP 卫星的热层质量密度数据。
### 关键结果
发现温度变化。
### 补充信息
- 后续值得追踪的问题：
将来能否加入GRACE卫星观测数据？
"""
    _,_,tags,_,_=next(_review_tag_rows(tmp_path,path,text,"deep_read_output_review"))
    assert '仪器/CHAMP' in tags
    assert not (set(tags) & {"指数/Dst","指数/Kp","仪器/GRACE"})


def test_index_does_not_rewrite_manual_quotation(tmp_path):
    from sciencemonitor.article_index import repair_markdown_links
    manual="- 「文中引用」\n\t1. [[new]]\n- 「好句子」\n\t1. [[new]]\n"
    target=tmp_path/'out/auto/deep_reads/new.md'
    text,n=repair_markdown_links("[[new]]\n"+manual+"- 「关联报告」\n",{"new":target},{},tmp_path,True)
    assert manual in text and n==1


def test_review_uses_article_title_not_file_or_journal():
    from sciencemonitor.report_quality import note_evidence_title
    assert note_evidence_title(Path("磁暴太阳风.md"),"- _Lee, O. (2020). A. B. Space Weather. https://doi.org/10.1000/x_")=="A. B"


def test_stale_and_failed_note_not_reused(tmp_path):
    from sciencemonitor.summary_coverage import preserve_coverage_marker,note_needs_reanalysis
    p=tmp_path/'review.md'
    p.write_text(preserve_coverage_marker("text",dict(analysis_coverage="incomplete")))
    assert note_needs_reanalysis(p,tmp_path)


def test_airglow_camera_is_not_auroral_photography(tmp_path):
    from sciencemonitor.tag_review import review_generated_tags
    import shutil
    shutil.copytree(Path(__file__).parents[1]/'config',tmp_path/'config',ignore=shutil.ignore_patterns("local.paths.json"))
    tags=review_generated_tags(["仪器/极光图像","仪器/全天空相机"], root=tmp_path,
        title_text="Atmospheric gravity waves over Brazil",body_text="The all-sky imager records nightglow waves.",context="article_summary")
    assert "仪器/极光图像" not in tags


def test_champ_boundaries_in_real_chinese_sentence():
    from sciencemonitor.tag_review import prune_unsupported_formal_tags
    def review(text,context='output_review'):
        return prune_unsupported_formal_tags(['仪器/CHAMP'],body_text=text,context=context)
    text="作者使用2002-2010年CHAMP卫星的TMD观测数据作为训练集。"
    assert review(text)==review(text,'deep_read_output_review')==['仪器/CHAMP']
    assert review("CHAMPION satellite observations")==[]
    assert review("FFACHAMP satellite observations")==[]
