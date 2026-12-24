"""Synthetic adversarial boundaries for the November reliability follow-up."""
from dataclasses import replace
from datetime import date
from unittest.mock import patch

import pytest
from tests.test_weekly_admission import reviewed_notes

from tests.test_report_evidence import materials, claim_for
from sciencemonitor.report_evidence import evidence_catalog, validate_claims, render_claims


def test_b1_negation_cannot_be_removed():
    summary = replace(materials()[0], one_sentence='观测并未发现热层密度增加30%。', body='观测并未发现热层密度增加30%。')
    claim = {**claim_for(summary), 'text': '热层密度增加30%。'}
    assert not validate_claims([claim], evidence_catalog([summary]))[0]
    assert not render_claims([claim], [summary])


def test_b2_full_source_weak_topics_do_not_enter_analysis(tmp_path):
    from sciencemonitor.config import load_sources, load_topics
    from sciencemonitor.models import Paper
    from sciencemonitor.topics import TopicClassifier
    from sciencemonitor.pipeline import ScienceMonitor
    from pathlib import Path
    root = Path(__file__).resolve().parents[1]
    source = next(s for s in load_sources(root / 'config/sources.json') if s.id == 'jgr_space_physics')
    paper = Paper(source_id=source.id, fingerprint="synthetic", source_name=source.journal_title, journal_title=source.journal_title, doi="10/test", url="", title='Operational performance of an optical camera for lunar crater mineralogy', abstract='The camera was operational during observations of lunar craters and mineral composition.', published_date=date(2026,11,16))
    classifier = TopicClassifier(load_topics(root / 'config/topics.json'))
    result = classifier.classify(paper, source)
    monitor = ScienceMonitor.__new__(ScienceMonitor)
    assert not classifier.should_keep(result, source) or monitor._should_drop_paper(paper, source, result)


def test_b3_mixed_results_and_three_dois_cannot_be_empty_reference_success(tmp_path):
    from sciencemonitor.analysis_capacity import _request_selections, IncompleteAnalysis
    from types import SimpleNamespace
    text = ('Results: Satellite measurements show thermospheric density increased by 30%.\n'
            'Discussion: These results differ from Smith (2020) https://doi.org/10.1/a, Lee (2021) https://doi.org/10.1/b, and Wu (2022) https://doi.org/10.1/c.')
    engine = SimpleNamespace(root=tmp_path, _run_structured=lambda *a: {'facts': []})
    with pytest.raises(IncompleteAnalysis):
        _request_selections(engine, 'Scientific source', [{'fragment_id': 'f', 'text': text}], 'mixed')


def test_b4_real_bucket_history_drives_generic_plan_eta(tmp_path):
    from sciencemonitor.run_events import RunEvents
    clock = [0.0]
    with patch('sciencemonitor.run_events.time.monotonic', side_effect=lambda: clock[0]):
        with RunEvents(tmp_path, profile='ollama_api:test') as previous:
            for _ in range(5):
                with previous.operation('model_analysis', input_bucket='small'):
                    clock[0] += 10
                for op in ('note_write', 'report_synthesis', 'index_sync'):
                    with previous.operation(op):
                        clock[0] += 1
        with RunEvents(tmp_path, profile='ollama_api:test') as run:
            run.plan(dict(model_analysis=2, note_write=2, report_synthesis=1, index_sync=1))
            assert run.eta()['remaining_seconds'] is not None
            with run.operation('model_analysis', input_bucket='small'):
                clock[0] += 10
            assert run.eta()['remaining_seconds'] is not None


@pytest.mark.parametrize('original,shortened', [
    ('仅在磁暴主相，热层密度增加30%。', '热层密度增加30%。'),
    ('在北半球，热层密度增加30%。', '热层密度增加30%。'),
    ('在模型假设下，热层密度增加30%。', '热层密度增加30%。'),
    ('We did not observe a density increase of 1.5%.', 'a density increase of 1.5%.'),
    ('There is no evidence for enhanced drag.', 'enhanced drag.'),
    ('Under quiet conditions; density did not rise (Fig. 1).\nThis holds only in the north.', 'This holds only in the north.'),
])
def test_b1_complete_parent_preserves_limits(original, shortened):
    summary = replace(materials()[0], one_sentence=original, body=original)
    catalog = evidence_catalog([summary])
    valid = claim_for(summary)
    assert validate_claims([valid], catalog)[0] == [valid]
    assert not validate_claims([{**valid, 'text': shortened}], catalog)[0]
    assert {f['text'] for p in catalog['papers'].values() for f in p['fragments'].values()} == {original}


def test_b1_whitespace_and_every_citation_supports_complete_claim():
    first, second = materials()[:2]
    claim = claim_for(first)
    spaced = {**claim, 'text': claim['text'].replace('密度', '密\n度')}
    assert validate_claims([spaced], evidence_catalog([first]))[0] == [claim]
    mixed = {**claim, 'evidence': claim['evidence'] + claim_for(second)['evidence']}
    assert not render_claims([mixed], [first, second])
    # Joining different English words is not harmless layout normalization.
    english = replace(first, one_sentence='This is notable evidence.', body='This is notable evidence.')
    assert not validate_claims([{**claim_for(english), 'text': 'This is not able evidence.'}], evidence_catalog([english]))[0]


def test_b1_cache_manual_and_direct_markdown_use_same_guard(tmp_path):
    from datetime import date
    from sciencemonitor.report_evidence import import_context, validate_imported_evidence
    from sciencemonitor.llm import ReportAnalysis
    from sciencemonitor.reporting import build_report
    from tests.test_report_quality_regressions import engine_for_batch
    summary = replace(materials()[0], one_sentence='观测并未发现热层密度增加30%。', body='观测并未发现热层密度增加30%。')
    wrong = {**claim_for(summary), 'text': '热层密度增加30%。'}
    payload = dict(topic_insights=[], evidence_sections=[dict(section='overview', claims=[wrong])])
    engine = engine_for_batch(tmp_path)
    [summary] = reviewed_notes(engine, [summary])
    with patch.object(engine, '_read_json_cache', return_value=payload), \
         patch.object(engine, '_run_structured', return_value=dict(topic_insights=[], evidence_sections=[])) as model:
        assert not engine.analyze_report(date(2026,11,16), [summary]).evidence_sections
    model.assert_called_once()
    assert validate_imported_evidence(payload, import_context([summary]))
    context = import_context([summary])
    context['overview']['version'] = 'report-evidence-v1-extractive'
    assert validate_imported_evidence(payload, context)
    import shutil
    from pathlib import Path
    shutil.copytree(Path(__file__).resolve().parents[1]/'config', tmp_path/'config', dirs_exist_ok=True, ignore=shutil.ignore_patterns('local.paths.json'))
    direct = ReportAnalysis(evidence_sections={'overview': [wrong]})
    with patch.object(engine, "analyze_report", return_value=direct):
        markdown, _ = build_report(date(2026,11,16), [summary], analysis_engine=engine)
    assert wrong['text'] not in markdown.replace(summary.one_sentence, '')
    assert summary.one_sentence in markdown


@pytest.mark.parametrize('claim', [None, {}, {'text': None, 'evidence': []}, {'text': 'x', 'evidence': [None]}, {'text': 'x', 'evidence': [{'paper_id': [], 'fragment_id': {}}]}])
def test_b1_malformed_claim_is_rejected(claim):
    assert not validate_claims([claim], evidence_catalog(materials()))[0]


def scope_setup():
    from pathlib import Path
    from sciencemonitor.config import load_sources, load_topics
    from sciencemonitor.topics import TopicClassifier
    from sciencemonitor.models import Paper
    from sciencemonitor.pipeline import ScienceMonitor
    root = Path(__file__).resolve().parents[1]
    source = next(s for s in load_sources(root/'config/sources.json') if s.id == 'jgr_space_physics')
    monitor = ScienceMonitor.__new__(ScienceMonitor)
    monitor.classifier = TopicClassifier(load_topics(root/'config/topics.json'))
    paper = Paper('synthetic',source.id,source.journal_title,source.journal_title,'Prediction of camera performance','Operational optical observations of mineral composition.',date(2026,11,16),'10/test','')
    return monitor, source, paper


@pytest.mark.parametrize('mode', ['full', 'topic_filter', 'watchlist'])
@pytest.mark.parametrize('title', ['Operational imaging of lunar mineral deposits', 'Prediction of crater composition', 'Scintillation in a laboratory optical camera'])
def test_b2_weak_words_across_sources_and_historical_queues(tmp_path, mode, title):
    from types import SimpleNamespace
    monitor, source, paper = scope_setup()
    source = replace(source, mode=mode)
    paper.title = title
    assert not monitor._collect_kept_papers_from_source([paper],source,hydrate=False)
    monitor.root = tmp_path
    monitor.analysis_engine = SimpleNamespace(provider='codex_local',config={})
    row = dict(title=paper.title, abstract=paper.abstract, doi=paper.doi, fingerprint=paper.fingerprint)
    monitor.storage = SimpleNamespace(get_recent_papers=lambda *args: [row])
    with patch('sciencemonitor.pipeline.generate_article_summary_results',return_value=[]) as generate:
        monitor.generate_article_summary_results(date(2026,11,16))
    assert generate.call_args.kwargs['rows'] == []
    assert monitor._missing_source_rows_for_report(date(2026,11,16),7,[]) == []
    assert monitor.storage.get_recent_papers() == [row]  # history is preserved


@pytest.mark.parametrize('abstract,kept', [('Satellite drag is controlled by thermospheric density.',True), ('The camera images mineral composition in lunar craters.',False)])
def test_b2_pending_abstract_is_reclassified_before_analysis(abstract, kept):
    monitor, source, paper = scope_setup()
    paper.abstract = ''
    with patch.object(monitor, '_hydrate_paper', side_effect=lambda p: setattr(p, 'abstract', abstract)) as hydrate:
        selected = monitor._collect_kept_papers_from_source([paper],source,hydrate=True)
    assert bool(selected) == kept
    hydrate.assert_called_once()
    assert bool(monitor._row_in_monitor_scope(dict(title=paper.title,abstract=paper.abstract))) == kept


@pytest.mark.parametrize('title', [
    'JENI observations of energetic neutral atoms in the magnetosphere',
    'Solar wind interaction with the Martian magnetosphere',
    'GNSS scintillation during storms', 'Satellite drag during orbit decay',
    'Lunar missions trigger ionospheric disturbances',
    'Pulsar observations of the terrestrial ionosphere', 'TEC measurements over the polar cap',
])
def test_b2_domain_positives_reach_real_filter_chain(title):
    monitor, source, paper = scope_setup()
    paper.title, paper.abstract = title, ''
    assert monitor._collect_kept_papers_from_source([paper],source,hydrate=False)


@pytest.mark.parametrize('text,reference', [
    ('References\nSmith (2020). Density observations. https://doi.org/10.1/a', True),
    ('Smith (2020). Density observations. https://doi.org/10.1/a\nLee (2021). Winds. https://doi.org/10.1/b', True),
    ('Results: Density rose by 30%.\nReferences\nSmith (2020). Earlier measurements. https://doi.org/10.1/a', False),
    ('References\nSatellite measurements show a 30% increase.\nSmith (2020). Earlier measurements. https://doi.org/10.1/a', False),
    ('We compare our results with References in Smith (2020) https://doi.org/10.1/a.', False),
    ('Our measurement is robust. Smith (2020) https://doi.org/10.1/a\nLee (2021) https://doi.org/10.1/b\nWu (2022) https://doi.org/10.1/c', False),
    # PDF cleanup can leave only this heading; there is no scientific body to prove.
    ('References\n', True),
])
def test_b3_reference_decision_checks_all_material(text, reference):
    from sciencemonitor.analysis_capacity import _reference_material
    assert _reference_material(text) is reference


def test_b3_sections_preserve_offsets_and_mixed_material_requires_facts(tmp_path):
    from sciencemonitor.analysis_capacity import split_source, _request_selections, _source_fragments, IncompleteAnalysis, _valid_cached_evidence
    from types import SimpleNamespace
    import json
    text = 'Results\nDensity increased by 1.5%, only in the north.\nReferences\nSmith (2020). Winds. https://doi.org/10.1/a'
    chunks = split_source(text, 500)
    assert ''.join(c['text'] for c in chunks) == text
    assert chunks[0]['section'].lower() == 'results' and chunks[-1]['material_type'] == 'references'
    calls = []
    def empty(*args):
        calls.append(args)
        return {'facts': []}
    engine = SimpleNamespace(root=tmp_path, _run_structured=empty)
    with pytest.raises(IncompleteAnalysis):
        _request_selections(engine, 'source', _source_fragments(chunks[0]['text']), 'mixed')
    assert len(calls) == 2
    cache = tmp_path/'old.json'
    cache.write_text(json.dumps({'facts': [], 'reference_only': True}))
    assert _valid_cached_evidence(cache,text) is None
    assert _valid_cached_evidence(cache,chunks[-1]['text'])['reference_only']


@pytest.mark.parametrize('malformed', [None, {'facts': None}, {'facts': 'x'}, {'facts': [None]}])
def test_b3_malformed_empty_facts_never_complete(tmp_path, malformed):
    from sciencemonitor.analysis_capacity import _request_selections, IncompleteAnalysis
    from types import SimpleNamespace
    engine = SimpleNamespace(root=tmp_path, _run_structured=lambda *a: malformed)
    with pytest.raises(IncompleteAnalysis):
        _request_selections(engine, 'results', [{'fragment_id':'f','text':'Density increased.'}], 'bad')


def test_b3_failed_manifest_cannot_be_promoted(tmp_path):
    from sciencemonitor.analysis_capacity import complete_manifest, IncompleteAnalysis
    from types import SimpleNamespace
    with pytest.raises(IncompleteAnalysis):
        complete_manifest(SimpleNamespace(root=tmp_path), dict(strategy='chunked', source_characters=100, covered_characters=100,
            chunks=[dict(start=0,end=100,status='completed',evidence_status='unknown')]))


def test_b4_terminal_failed_and_per_paper_cleanup(tmp_path):
    from sciencemonitor.run_events import RunEvents
    with RunEvents(tmp_path) as run:
        run.paper_id = 'a'
        run.replace_work('a',dict(source_resolution=1,model_analysis=3,note_write=1))
        run.replace_work('b',dict(model_analysis=1,note_write=1))
        with pytest.raises(RuntimeError):
            with run.operation('model_analysis',input_bucket='small'):
                raise RuntimeError('failed block')
        run.finish_paper('a','failed')
        assert run.remaining['model_analysis'] == 1
        assert run.remaining['note_write'] == 1
        run.finish_paper('b','reused')
        assert not any(run.remaining.values())
    assert not any(run.remaining.values())
    with pytest.raises(RuntimeError):
        with RunEvents(tmp_path) as other:
            other.plan({'report_synthesis':1})
            raise RuntimeError('paused')
    assert not any(other.remaining.values())


def test_b4_profile_and_unknown_bucket_fallback(tmp_path):
    from sciencemonitor.run_events import RunEvents
    with RunEvents(tmp_path,profile='provider:model-a') as run:
        for _ in range(2):
            with run.operation('model_analysis',input_bucket='small'): pass
    with RunEvents(tmp_path,profile='provider:model-b') as different:
        different.plan({'model_analysis':1})
        assert different.eta()['remaining_seconds'] is None
    with RunEvents(tmp_path,profile='provider:model-a') as same:
        same.plan({'model_analysis':1})
        assert same.eta()['remaining_seconds'] is not None
        same.remaining.clear()
        same.plan({'model_analysis|large':1})
        assert same.eta()['remaining_seconds'] is None


def test_b4_inclusive_parent_does_not_double_count_child(tmp_path):
    from sciencemonitor.run_events import RunEvents
    with RunEvents(tmp_path) as run:
        run.samples = {'report_synthesis':[10,12], 'model_analysis|small':[5,6]}
        run.plan({'report_synthesis':1})
        with run.operation('report_synthesis'):
            before = run.eta()['remaining_seconds']
            with run.operation('model_analysis',input_bucket='small'):
                assert run.eta()['remaining_seconds'] == before
        assert not any(run.remaining.values())


def test_b3_old_reference_cache_replayed_and_successful_blocks_reused(tmp_path):
    import json
    from tests.test_analysis_capacity import fake_engine
    from sciencemonitor.analysis_capacity import prepare_source, IncompleteAnalysis, _source_fragments
    engine, calls = fake_engine(tmp_path)
    # Includes enough scientific text to force multiple real chunk paths.
    text = ('Results: density increased.\n'*120) + '\nReferences\nSmith (2020). Prior work. https://doi.org/10.1/a'
    _, first = prepare_source(engine,text,'p','article',lambda x:x,{'schema':{}})
    scientific = [c for c in first['chunks'] if c['evidence_status']=='scientific_evidence']
    path = next((tmp_path/'data/analysis_chunks').glob('*/'+scientific[0]['chunk_id'].replace(':','_')+'.json'))
    path.write_text(json.dumps(dict(facts=[],reference_only=True)))
    calls.clear()
    _, recovered = prepare_source(engine,text,'p','article',lambda x:x,{'schema':{}})
    assert len(calls) == 1
    assert recovered['chunks'][0]['cache_hit'] is False
    assert any(c['cache_hit'] for c in recovered['chunks'][1:])
    assert recovered['coverage_states']['scientific_evidence'] > 0
    assert recovered['coverage_states']['references_only'] > 0
    assert sum(recovered['coverage_states'].values()) == len(text)


def test_b4_queue_planning_honors_reuse_upgrade_cooldown_and_analysis_cache(tmp_path):
    from sciencemonitor.summary_work import plan_summary_work
    from sciencemonitor.full_text_acquisition import _attempt_path
    from tests.test_report_quality_regressions import engine_for_batch
    import json, time
    row = materials()[0].row
    note = tmp_path/'existing.md'
    note.write_text('#信息来源/仅摘要\nExisting usable note')
    engine = engine_for_batch(tmp_path)
    assert not plan_summary_work(row,note,tmp_path,object(),engine,True,False)
    path = _attempt_path(tmp_path,row['doi'],row['title'])
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps(dict(status='unavailable',attempted_at=time.time())))
    assert not plan_summary_work(row,note,tmp_path,object(),engine,True,True)
    assert plan_summary_work(row,note,tmp_path,None,engine,False,False)['note_write'] == 1
    with patch.object(engine,'_read_json_cache',return_value=dict(coverage={})):
        assert plan_summary_work(row,None,tmp_path,None,engine,False,False)['model_analysis'] == 0


def test_b4_standalone_summaries_have_no_report_work(tmp_path, monkeypatch):
    import shutil, json
    from pathlib import Path
    from sciencemonitor.run_events import RunEvents
    from sciencemonitor.article_summaries import generate_article_summary_results
    from tests.test_report_quality_regressions import engine_for_batch
    from tests.test_pipeline import _fake_article_analysis
    root = Path(__file__).resolve().parents[1]
    monkeypatch.setenv('SCIENCEMONITOR_OUTPUT_ROOT',str(tmp_path/'out'))
    shutil.copytree(root/'config',tmp_path/'config',dirs_exist_ok=True,ignore=shutil.ignore_patterns('local.paths.json'))
    engine = engine_for_batch(tmp_path)
    with RunEvents(tmp_path) as run, patch.object(engine,'analyze_article',side_effect=_fake_article_analysis):
        generated = generate_article_summary_results([materials()[0].row],tmp_path/'config/templates/article_summary_template.md',tmp_path/'out/auto/article_summaries',engine,root=tmp_path,enable_live_fetch=False)
        assert generated
        assert not any(run.remaining.values())
        assert not run.remaining['report_synthesis'] and not run.remaining['index_sync']


def test_r5_b1_fallback_keeps_cross_line_parent_limit():
    from sciencemonitor.report_quality import usable_conclusion
    summary = replace(materials()[0],one_sentence='',body='仅在南半球观测窗口，\n热层密度增加30%。')
    assert usable_conclusion(summary) == summary.body


@pytest.mark.parametrize('fact', [{'category': [], 'fragment_id':'f'}, {'category':'result','fragment_id':[]}])
def test_r5_b3_malformed_selection_uses_bounded_failure(tmp_path,fact):
    from sciencemonitor.analysis_capacity import _request_selections, IncompleteAnalysis
    from types import SimpleNamespace
    engine = SimpleNamespace(root=tmp_path,_run_structured=lambda *args: dict(facts=[fact]))
    with pytest.raises(IncompleteAnalysis):
        _request_selections(engine,'science',[dict(fragment_id='f',text='Density increased.')],'malformed')


def test_r5_b4_repair_does_not_consume_future_paper_reservations(tmp_path):
    from sciencemonitor.run_events import RunEvents, observed_operation
    class Engine:
        @observed_operation('model_analysis')
        def call(self,prompt,schema,name): pass
    with RunEvents(tmp_path) as run:
        run.paper_id = 'a'
        run.replace_work('a', {'model_analysis':2})
        run.replace_work('b', {'model_analysis':1})
        engine = Engine()
        engine.call('prompt',{},'chunk_0')
        engine.call('prompt',{},'chunk_0_selection_retry')
        assert run.work['a']['model_analysis'] == 1
        run.set_work('model_analysis',0)
        engine.call('prompt',{},'unexpected_new_chunk')
        assert run.work['b']['model_analysis'] == 1


def test_r5_b4_new_ui_run_and_terminal_drop_previous_eta(tmp_path):
    from sciencemonitor.config_ui_report_jobs import start_report_action, _run_report_job_worker
    from sciencemonitor.config_ui_runtime import set_weekly_report_job_state, read_config_ui_runtime_state
    set_weekly_report_job_state(tmp_path,dict(run_id='old',status='success',eta=dict(remaining_seconds=[100,200])))
    params=dict(run_update=False,report_date=date(2026,11,16),window_days=7)
    with patch('sciencemonitor.config_ui_report_jobs.Thread'), patch('sciencemonitor.config_ui_report_jobs.time.monotonic',return_value=42):
        start_report_action(tmp_path,params)
    job=read_config_ui_runtime_state(tmp_path)['report_job']
    assert job['run_id']!='old' and job['eta']['remaining_seconds'] is None
    def fail(*args): raise RuntimeError('failed block')
    with patch('sciencemonitor.config_ui_report_jobs._execute_with_heartbeat',side_effect=fail):
        _run_report_job_worker(tmp_path,dict(_run_id=job['run_id']))
    assert read_config_ui_runtime_state(tmp_path)['report_job']['eta']['remaining_seconds'] is None


def test_r5_b3_old_small_chunked_article_cache_cannot_bypass(tmp_path):
    from tests.test_report_quality_regressions import engine_for_batch
    from tests.test_pipeline import _fake_article_analysis
    from dataclasses import asdict
    from sciencemonitor.analysis_capacity import VERSION
    engine=engine_for_batch(tmp_path)
    row=materials()[0].row
    import shutil
    from pathlib import Path
    shutil.copytree(Path(__file__).resolve().parents[1]/'config',tmp_path/'config',dirs_exist_ok=True,ignore=shutil.ignore_patterns('local.paths.json'))
    old={**asdict(_fake_article_analysis()),'coverage':dict(version='capacity-v3.1-fragment-envelope',strategy='chunked',analysis_coverage='complete')}
    with patch.object(engine,'_read_json_cache',return_value=old), patch.object(engine,'_run_structured',return_value=asdict(_fake_article_analysis())) as model:
        fresh=engine.analyze_article(row,0)
    assert model.call_count==1 and fresh.coverage['version']==VERSION


def test_r6_pdf_side_by_side_backmatter_heading_preserved_before_cleanup():
    from sciencemonitor.article_source_text import prepare_scientific_source_text
    raw='1. Introduction\nScience introduction.\n3. Results\nSatellite measurements found a density increase of 30%.\n\n    Acknowledgments    References\nFunding information.\nSmith (2020). Prior science. https://doi.org/10.1/a'
    text=prepare_scientific_source_text(raw)
    assert 'density increase of 30%' in text
    assert 'Smith (2020)' not in text
    # An apparent References heading followed by a scientific section is mixed.
    mixed='1. Introduction\nScience.\nReferences\nSmith (2020). Prior science. https://doi.org/10.1/a\n3. Results\nDensity increased by 30%.'
    assert 'Density increased by 30%' in prepare_scientific_source_text(mixed)


def test_r6_id_selection_retrieves_complete_negative_parent():
    summary=replace(materials()[0],one_sentence='只有在限定样本中，并未发现密度增加30%。')
    selected={**claim_for(summary),'text':''}
    valid,errors=validate_claims([selected],evidence_catalog([summary]))
    assert not errors and valid==[claim_for(summary)]
    assert summary.one_sentence in render_claims([selected],[summary])


def test_r6_daily_nested_plan_has_one_synthesis_and_no_false_work(tmp_path, monkeypatch):
    monkeypatch.setattr("sciencemonitor.task_model.installed_digest", lambda *args: "offline")
    from pathlib import Path
    import shutil
    import json
    from tests.test_pipeline import FakeCrossrefClient, _stable_summary_material
    from sciencemonitor.pipeline import ScienceMonitor
    from sciencemonitor.run_events import RunEvents
    root=Path(__file__).resolve().parents[1]
    monkeypatch.setenv('SCIENCEMONITOR_STATE_ROOT',str(tmp_path/'state'))
    monkeypatch.setenv('SCIENCEMONITOR_OUTPUT_ROOT',str(tmp_path/'out'))
    shutil.copytree(root/'config',tmp_path/'config',ignore=shutil.ignore_patterns('local.paths.json'))
    quote = "Satellite observations show a 30% increase in thermospheric density after solar wind forcing."

    class Client(FakeCrossrefClient):
        def fetch_recent_works(self, *args, **kwargs):
            return [replace(paper, abstract=quote, title="Thermospheric density after solar wind forcing")
                    for paper in super().fetch_recent_works(*args, **kwargs)]

    monitor = ScienceMonitor(tmp_path, crossref_client=Client())
    # This regression exercises the older claim audit and personalised recommendation stages.
    monitor.analysis_engine.config["article_summaries"]["grounded_brief"] = False
    monitor.analysis_engine.provider = "ollama_api"
    monkeypatch.setattr("sciencemonitor.weekly_chrome.WeeklyChrome.upgrade", lambda self,row,material,*a,**k: material)
    reason = "卫星观测为核对太阳风驱动后的热层密度响应提供了依据。"

    def model(prompt, schema, name):
        if schema["name"] == "article_analysis":
            assert quote in prompt
            return dict(evidence_quotes=[quote], chinese_title="太阳风驱动后热层密度的卫星观测",
                        tags=["对象/热层/密度"], body="卫星观测显示太阳风驱动后热层密度增加30%。",
                        one_sentence="太阳风驱动后的热层密度增加30%。", recommendation=reason,
                        supplement="总结依据论文摘要。")
        if schema["name"] == "claim_audit":
            claims = json.loads(prompt.rsplit("\n逐项核查\n", 1)[1])
            assert quote in prompt
            return {k: dict(role="其他", span=v, quote=quote, refs=["S1"], reason="原句给出密度变化幅度",
                            decision="支持", revision="") for k, v in claims.items()}
        if schema["name"] == "relation_alignment":
            return dict(level="直接相关", reference="1", reason=reason)
        if schema["name"] == "relation_reading":
            return dict(level="直接相关", scope="仅述本研究")
        return dict(topic_insights=[], evidence_sections=[])

    try:
        with RunEvents(tmp_path) as run, patch('sciencemonitor.article_summaries.resolve_summary_source_material',side_effect=_stable_summary_material), patch.object(monitor.analysis_engine,'_run_ollama_structured',side_effect=model):
            _, _, stats = monitor.run_daily(date(2026,3,14),hydrate=False,source_ids={'jgr_space_physics'})
            assert stats['summarized_count'] == 1 and not stats['review_pending_count']
            assert run.actions['report_synthesis']==1 and run.actions['index_sync']==1
            assert not any(run.remaining.values())
    finally:monitor.close()


def test_r6_golden_eval_does_not_write_configured_output(tmp_path, monkeypatch):
    from pathlib import Path
    import shutil
    from sciencemonitor.golden_eval import run_golden_eval
    root=Path(__file__).resolve().parents[1]
    shutil.copytree(root/'config',tmp_path/'config',ignore=shutil.ignore_patterns('local.paths.json'))
    guarded=tmp_path/'private-vault';guarded.mkdir();marker=guarded/'keep.txt';marker.write_text('keep')
    monkeypatch.setenv('SCIENCEMONITOR_OUTPUT_ROOT',str(guarded))
    assert all(not item.passed and not item.updated for item in run_golden_eval(tmp_path))
    assert not (tmp_path/"evals").exists()
    shutil.copytree(root/"evals/golden", tmp_path/"evals/golden")
    assert all(item.passed and not item.updated for item in run_golden_eval(tmp_path))
    assert list(guarded.rglob('*'))==[marker] and marker.read_text()=='keep'
