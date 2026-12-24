"""Round-two regressions use synthetic science, never remote DOI retrieval."""
from dataclasses import replace

import pytest

from sciencemonitor.analysis_capacity import prepare_source, complete_manifest
from tests.test_analysis_capacity import fake_engine
from tests.test_weekly_bugfix_followup import scope_setup


def citation_narrative():
    return ('Smith (2020) reported stable densities. In contrast, our new satellite '
            'measurements show thermospheric density increased by 30%. We compare '
            'these results with https://doi.org/10.1029/2020JA028000')


def long_results(heading='Results'):
    return heading + '\n' + '\n'.join(citation_narrative().replace('30%', f'{i+20}%') for i in range(30))


def test_c1_results_all_scientific_intervals_require_evidence(tmp_path):
    engine, calls = fake_engine(tmp_path)
    text = long_results()
    _, manifest = prepare_source(engine, text, 'review-synthetic', 'article', lambda x:x, {'schema':{}})
    finished = complete_manifest(engine, manifest)
    assert finished['coverage_states']['references_only'] == 0
    assert finished['coverage_states']['scientific_evidence'] == len(text)
    assert finished['analysis_coverage'] == 'complete' and len(calls) > 1


@pytest.mark.parametrize('title,abstract', [
    ('Energy-dependent transport of solar energetic particles', 'We investigate the acceleration and transport of solar energetic particles using spacecraft observations.'),
    ('Magnetic reconnection in the magnetotail plasma sheet', 'We investigate magnetic reconnection in the magnetotail plasma sheet using in situ observations.'),
    ('Storm-time density response', 'We find that thermospheric density does not increase during this storm.'),
])
def test_c2_c3_actual_ingestion_and_history(title, abstract):
    monitor, source, paper = scope_setup()
    paper.title, paper.abstract = title, abstract
    classification = monitor.classifier.classify(paper, source)
    assert classification.scope.decision == 'include', classification.scope
    assert monitor._collect_kept_papers_from_source([paper],source,hydrate=False)
    assert monitor._row_in_monitor_scope(dict(title=title,abstract=abstract))


@pytest.mark.parametrize('heading', ['Discussion', 'Conclusions', '3. RESULTS', '4.2 Discussion', '讨论', ''])
@pytest.mark.parametrize('budget', [180, 600, 1400])
def test_scientific_identity_survives_budget_and_heading_changes(heading, budget):
    from sciencemonitor.analysis_capacity import split_source
    chunks = split_source(long_results(heading),budget)
    assert all(c['material_type']=='scientific_or_unknown' for c in chunks)
    assert ''.join(c['text'] for c in chunks)==long_results(heading)
    assert all(c['section_start']<=c['start']<c['end']<=c['section_end'] for c in chunks)
    assert all(c['section_hash'] and c['section_rule'] for c in chunks)


@pytest.mark.parametrize('heading', ['', 'References\n', '6. REFERENCES:\n', '2.1 Bibliography\n'])
def test_confirmed_reference_section_inherited_by_partial_entries(tmp_path, heading):
    from sciencemonitor.analysis_capacity import split_source
    from sciencemonitor.source_sections import reference_material
    text = heading+'\n'.join(f'Smith ({2020+i%5}). '+('Long bibliographic title '*12)+f'https://doi.org/10.1234/{i}' for i in range(40))
    chunks=split_source(text,180)
    assert all(c['material_type']=='references' for c in chunks)
    assert any(not reference_material(c['text']) for c in chunks)
    engine,calls=fake_engine(tmp_path)
    _,manifest=prepare_source(engine,text,'refs','article',lambda x:x,{'schema':{}})
    assert not calls
    assert complete_manifest(engine,manifest)['coverage_states']['references_only']==len(text)


@pytest.mark.parametrize('text', [
    citation_narrative(),
    'References\n'+citation_narrative(),
    'References\nSmith (2020). Earlier work. We find a density increase of 30%. https://doi.org/10.1/a',
    'Smith (2020). Prior work. https://doi.org/10.1/a\nOur measurements show a density increase of 30%.',
])
def test_ambiguous_or_mixed_references_never_get_empty_success(tmp_path,text):
    from sciencemonitor.source_sections import reference_material
    from sciencemonitor.analysis_capacity import _request_selections, _source_fragments, IncompleteAnalysis
    assert not reference_material(text)
    engine,calls=fake_engine(tmp_path)
    engine._run_structured=lambda *a: calls.append(a) or {'facts':[]}
    with pytest.raises(IncompleteAnalysis):
        _request_selections(engine,'science',_source_fragments(text),'empty')
    assert len(calls)==2


def test_empty_scientific_failure_resume_and_wrong_cached_reference(tmp_path):
    import json
    from sciencemonitor.analysis_capacity import IncompleteAnalysis, _source_fragments
    engine,calls=fake_engine(tmp_path)
    _,first=prepare_source(engine,long_results(),'p','article',lambda x:x,{'schema':{}})
    folders=list((tmp_path/'data/analysis_chunks').iterdir())
    target=folders[0]/(first['chunks'][1]['chunk_id'].replace(':','_')+'.json')
    target.write_text(json.dumps(dict(facts=[],reference_only=True)))
    calls.clear()
    good=engine._run_structured
    engine._run_structured=lambda *a: calls.append(a) or dict(facts=[])
    with pytest.raises(IncompleteAnalysis):
        prepare_source(engine,long_results(),'p','article',lambda x:x,{'schema':{}})
    assert len(calls)==2
    failed=json.loads(next((tmp_path/'data/analysis_manifests').glob('*.json')).read_text())
    assert failed['analysis_coverage']!='complete' and failed['coverage_states']['failed']>0
    engine._run_structured=good;calls.clear()
    _,recovered=prepare_source(engine,long_results(),'p','article',lambda x:x,{'schema':{}})
    assert len(calls)==1 and sum(not c['cache_hit'] for c in recovered['chunks'])==1
    assert complete_manifest(engine,recovered)['coverage_states']['scientific_evidence']==len(long_results())


DOMAIN_CASES = [
    'Energy-dependent transport of SOLAR ENERGETIC PARTICLES',
    'Transport of solar-energetic-particle populations',
    'Transport of solar‑energetic‑particles',
    'Magnetic reconnection in the magnetotail plasma sheet',
    'Solar corona observations of coronal loops',
    'Plasmaspheric hiss and wave-particle interaction',
    'Energetic electrons in radiation belts',
    'Gravity waves coupling into the thermosphere',
    'Magnetosphere-ionosphere coupling and field-aligned currents',
    'Solar wind interaction with the Martian exosphere',
    'Interplanetary shock propagation',
    '太阳高能粒子加速与磁尾重联',
]


@pytest.mark.parametrize('mode',['full','topic_filter','watchlist'])
@pytest.mark.parametrize('title',DOMAIN_CASES)
def test_cross_topic_domain_objects_keep_source_policies(mode,title):
    monitor,source,paper=scope_setup()
    source=replace(source,mode=mode)
    paper.title,paper.abstract=title,'Spacecraft observations constrain transport and energy exchange.'
    result=monitor.classifier.classify(paper,source)
    assert result.scope.decision=='include',result.scope
    assert result.has_strong_domain_anchor
    assert monitor._collect_kept_papers_from_source([paper],source,hydrate=False)
    assert monitor._row_in_monitor_scope(dict(title=paper.title,abstract=paper.abstract))


@pytest.mark.parametrize('title,abstract,include',[
    ('Storm-time density response','We find that thermospheric density does not increase during this storm.',True),
    ('Density measurements','We study thermospheric density without assuming hydrostatic equilibrium.',True),
    ('Density measurements','Unlike previous models, we measure thermospheric density directly.',True),
    ('Density measurements','Thermospheric density is unaffected by this perturbation.',True),
    ('热层密度未增加','本次磁暴期间热层密度并未显著增加。',True),
    ('密度观测','不同于此前模型，我们观测热层密度。',True),
    ('Lunar mineralogy','This work is unrelated to ionospheric disturbances.',False),
    ('Unrelated to ionospheric disturbances: lunar mineralogy','Mineral composition measured in a camera.',False),
    ('矿物学与电离层无关','实验室光学研究。',False),
    ('Laboratory optical camera','Space weather forecasting is only background. We measure mineral composition.',False),
    ('Density measurements','This work is not related to ionospheric disturbances.',False),
    ('与电离层无关','研究局部光学散射。',False),
    ('Pulsar observations of the terrestrial ionosphere','Unlike previous work, ionospheric measurements do not increase.',True),
    ('Lunar missions trigger ionospheric disturbances','We observe the terrestrial ionosphere.',True),
    ('Storm-time response','Background models do not fit, but thermospheric density does not increase.',True),
    ('Lunar mineralogy','Not related to ionospheric disturbances, but terrestrial ionospheric measurements constrain the mission impact.',True),
])
def test_scientific_negation_vs_relation_negation(title,abstract,include):
    monitor,source,paper=scope_setup();paper.title,paper.abstract=title,abstract
    selected=monitor._collect_kept_papers_from_source([paper],source,hydrate=False)
    assert bool(selected)==include,monitor.classifier.classify(paper,source).scope
    assert monitor._row_in_monitor_scope(dict(title=title,abstract=abstract))==include


def test_missing_abstract_can_recover_with_new_domain_evidence():
    from unittest.mock import patch
    monitor,source,paper=scope_setup()
    paper.title,paper.abstract='Energy-dependent particle transport',''
    assert monitor.classifier.classify(paper,source).scope.reason_codes==('awaiting_abstract',)
    assert not monitor._collect_kept_papers_from_source([paper],source,hydrate=False)
    with patch.object(monitor,'_hydrate_paper',side_effect=lambda p:setattr(p,'abstract','Solar energetic particles are transported.')):
        assert monitor._collect_kept_papers_from_source([paper],source,hydrate=True)


def test_primary_topic_and_noise_policies_still_apply():
    monitor,source,paper=scope_setup()
    paper.title,paper.abstract='Thermospheric observations','Thermosphere observations.'
    monitor.classifier.topics=[]
    assert monitor._collect_kept_papers_from_source([paper],source,hydrate=False)
    for mode in ('topic_filter','watchlist'):
        assert not monitor._collect_kept_papers_from_source([paper],replace(source,mode=mode),hydrate=False)


@pytest.mark.parametrize('heading',['References','6. REFERENCES','参考文献'])
def test_cleaning_cannot_delete_mixed_reference_science(heading):
    from sciencemonitor.article_source_text import prepare_scientific_source_text
    raw='Introduction\nMeasurements.\n'+heading+'\n'+citation_narrative()
    assert citation_narrative() in prepare_scientific_source_text(raw)
    assert 'density increased by 30%' in prepare_scientific_source_text(raw+'\n4.2 Results\nDensity increased by 30%.')


def test_very_long_pure_references_reduce_without_inventing_facts(tmp_path):
    engine,calls=fake_engine(tmp_path)
    text='References\n'+'\n'.join(f'Smith (2020). Title for paper {i}. https://doi.org/10.1/{i}' for i in range(400))
    _,manifest=prepare_source(engine,text,'refs','article',lambda x:x,{'schema':{}})
    assert not calls
    assert complete_manifest(engine,manifest)['coverage_states']['references_only']==len(text)


@pytest.fixture
def isolated_project(tmp_path,monkeypatch):
    monkeypatch.setattr("sciencemonitor.task_model.installed_digest", lambda *args: "offline")
    import shutil
    from pathlib import Path
    from sciencemonitor.config import output_root,data_root,logs_root,state_root
    project=tmp_path/'project';project.mkdir()
    origin=Path(__file__).resolve().parents[1]
    shutil.copytree(origin/'config',project/'config',ignore=shutil.ignore_patterns('local.paths.json'))
    # The fixture below returns the original one-pass article_analysis payload.
    import json
    config = project / "config/analysis.json"
    settings = json.loads(config.read_text())
    settings["article_summaries"]["grounded_brief"] = False
    config.write_text(json.dumps(settings))
    for name,folder in [('OUTPUT','out'),('STATE','state'),('DATA','data'),('LOG','log')]:
        monkeypatch.setenv('SCIENCEMONITOR_'+name+'_ROOT',str(project/folder))
    assert [f(project) for f in (output_root,state_root,data_root,logs_root)]==[project/n for n in ('out','state','data','log')]
    assert not (project/'config/local.paths.json').exists()
    return project


def deterministic_model(calls, fail=None):
    import json
    from dataclasses import asdict
    from tests.test_pipeline import _fake_article_analysis
    def model(prompt,schema,name,**kw):
        calls.append((prompt,schema['name'],name))
        if schema['name']=='source_chunk_evidence':
            if fail and fail[0]:return {'facts':[]}
            fragments=json.loads(prompt.split('SOURCE_FRAGMENTS\n',1)[1].split('\nThe previous IDs',1)[0])
            return {'facts':[{'category':'result','fragment_id':fragments[-1]['fragment_id']}]}
        if schema['name']=='article_analysis':return asdict(_fake_article_analysis())
        if schema['name']=='deep_read_analysis':return {'chinese_title':'人工智能方法解读','tags':[]}
        return dict(topic_insights=[],evidence_sections=[])
    return model


@pytest.mark.parametrize('kind',['article','deep_read'])
def test_upper_cache_cold_hot_legacy_and_partial_recovery(isolated_project,kind):
    import json
    from unittest.mock import patch
    from tests.test_report_quality_regressions import engine_for_batch
    from tests.test_weekly_bugfix_followup import materials
    from sciencemonitor.analysis_capacity import VERSION, IncompleteAnalysis
    project=isolated_project
    engine=engine_for_batch(project)
    engine.config['ollama_api'].update(num_ctx=16384,num_predict=512,deep_read_num_predict=512,deep_read_quality_mode=False)
    calls=[];text=long_results()*8
    row={**materials()[0].row,'summary_full_text':text,'summary_source_kind':'provided_pdf'}
    # Deliberately an AI title: manual deep read has no monitor-scope gate.
    def analyze():
        return engine.analyze_article(row,0) if kind=='article' else engine.analyze_deep_read({'doi':'10/synthetic','title':'Artificial intelligence reasoning methods'},text)
    folder='articles' if kind=='article' else 'deep_reads';field='coverage' if kind=='article' else 'analysis_coverage'
    with patch.object(engine,'_run_structured',side_effect=deterministic_model(calls)):
        assert analyze()
        count=len(calls);assert count>2
        analyze();assert len(calls)==count
        cache=next((engine.cache_root/folder).glob('*.json'))
        payload=json.loads(cache.read_text());assert payload[field]['version']==VERSION
        assert payload[field]['coverage_states']['scientific_evidence']==len(text.strip() if kind=='deep_read' else text)
        # Active injection of the previously successful but unsafe upper cache.
        payload[field]['version']='capacity-v4-section-coverage'
        payload[field]['chunks'][0]['evidence_status']='references_only'
        cache.write_text(json.dumps(payload))
        analyze();assert len(calls)==count+1  # safe scientific chunks reused; final synthesis redone
        current=json.loads(cache.read_text());assert current[field]['version']==VERSION
        # A current successful upper cache must not accept unknown/failed intervals.
        current[field]['chunks'][0]['status']='failed';cache.write_text(json.dumps(current))
        analyze();assert len(calls)==count+2


def test_ingestion_history_report_and_failed_note_recovery(isolated_project):
    import json
    from datetime import date
    from unittest.mock import patch
    from sciencemonitor.pipeline import ScienceMonitor
    from sciencemonitor.models import Paper
    from sciencemonitor.article_fetch import SummarySourceMaterial
    from sciencemonitor.summary_coverage import read_coverage_marker
    from sciencemonitor.run_events import RunEvents
    day=date(2026,11,16);project=isolated_project
    cases=[(DOMAIN_CASES[0],'Solar energetic particles transport.'),
           ('Storm-time density response','Thermospheric density does not increase.'),
           ('Prediction of camera performance','Operational imaging of minerals.'),
           ('Thermospheric density measurements','Satellite observations constrain thermospheric density.')]
    class Source:
        def fetch_recent_works(self,source,**kw):
            return [Paper(str(i),source.id,source.journal_title,source.journal_title,t,a,day,f'10.1234/round2-{i}','',authors=['A Author'],tier=source.tier,mode=source.mode) for i,(t,a) in enumerate(cases)]
    monitor=ScienceMonitor(project,crossref_client=Source());engine=monitor.analysis_engine
    engine.provider='ollama_api';engine.config['ollama_api'].update(model='deterministic-test',num_ctx=16384,num_predict=512)
    calls=[];failure=[False]
    def resolve(**kw):
        return SummarySourceMaterial(doi=kw['doi'],title=kw['title'],journal=kw['journal'],url='',authors=kw['authors'],published_date=day.isoformat(),abstract=kw['abstract'],summary_text=kw['abstract'],scientific_text=long_results()*8,source_kind='provided_pdf',abstract_only=False)
    try:
        result=monitor.update(day,7,20,hydrate=False,source_ids={'jgr_space_physics'})
        assert result.fetched_count==4 and result.kept_count==3
        # Keep a legacy excluded record to exercise historical reads, not data deletion.
        source=monitor.sources[0]
        monitor.storage.upsert_papers([Paper('old-noise',source.id,source.journal_title,source.journal_title,*cases[2],day,'10.1234/legacy-noise','')])
        assert len(monitor.storage.get_recent_papers(day,day))==4
        assert monitor._missing_source_rows_for_report(day,7,[])==[]  # all eligible records have abstracts
        with patch('sciencemonitor.article_summaries.resolve_summary_source_material',side_effect=resolve), patch.object(engine,'_run_structured',side_effect=deterministic_model(calls,failure)), patch('sciencemonitor.ollama_runtime.release_model'):
            with RunEvents(project) as run:
                _,stats=monitor.generate_windowed_report(day,upgrade_abstract_summaries=False)
                assert stats['paper_count']==3 and not any(run.remaining.values())
            notes=list((project/'out/auto/article_summaries').glob('*.md'));assert len(notes)==3
            assert all(read_coverage_marker(n.read_text())['analysis_coverage']=='complete' for n in notes)
            snapshot={n:n.read_bytes() for n in notes};count=len(calls)
            monitor.generate_windowed_report(day,upgrade_abstract_summaries=False)
            assert all(c[1]=='report_analysis' for c in calls[count:])
            # Force regeneration with one poisoned scientific block, retaining old notes on failure.
            cache=next((engine.cache_root/'articles').glob('*.json'));payload=json.loads(cache.read_text())
            payload['coverage']['version']='capacity-v4-section-coverage';cache.write_text(json.dumps(payload))
            chunks=payload['coverage']
            protected_note=next(n for n in notes if chunks['paper_id'] in n.read_text())
            protected_before=protected_note.read_bytes()
            target=project/'data/analysis_chunks'/__import__('pathlib').Path(chunks['manifest_path']).stem/(chunks['chunks'][1]['chunk_id'].replace(':','_')+'.json')
            target.write_text(json.dumps(dict(facts=[],reference_only=True)));failure[0]=True
            with RunEvents(project) as run:
                monitor.generate_article_summary_results(day,reuse_existing_summaries=False)
                assert not any(run.remaining.values())
            assert protected_note.read_bytes()==protected_before
            failed_calls=len(calls);failure[0]=False
            monitor.generate_article_summary_results(day,reuse_existing_summaries=False)
            assert len(calls)==failed_calls+2  # failed source block and final synthesis only
            assert monitor._missing_source_rows_for_report(day,7,monitor.generate_article_summary_results(day))==[]
    finally:monitor.close()


# R5: adjacent boundaries chosen after reading the final call chain.
def test_r5_decimal_sentence_limits_remain_in_one_fragment():
    from sciencemonitor.analysis_capacity import _source_fragments
    text='Only in the northern sample, density did not increase by 1.5%. 第二组观测并未增加1.5%。'
    fragments=_source_fragments(text)
    assert ''.join(f['text'] for f in fragments)==text
    assert any('density did not increase by 1.5%' in f['text'] for f in fragments)


@pytest.mark.parametrize('title,abstract',[
    ('Density response','Thermospheric density is unaffected by variations unrelated to laboratory optics.'),
    ('Density response','We compare thermospheric density with previous models without new satellite observations.'),
    ('Storm response','We do not study ionospheric disturbances, but thermospheric density does not increase.'),
])
def test_r5_neighbor_scientific_negation_preserves_actual_object(title,abstract):
    from sciencemonitor.monitor_scope import monitor_scope_decision
    assert monitor_scope_decision(title,abstract).decision=='include'


@pytest.mark.parametrize('title,abstract',[
    ('Laboratory camera','We do not study ionospheric disturbances.'),
    ('Density response','We do not study ionospheric disturbances.'),
    ('Unrelated to the terrestrial ionosphere','Lunar mineralogy measurements.'),
    ('Laboratory camera','The ionosphere is mentioned as background only.'),
])
def test_r5_neighbor_relationship_denial_cannot_supply_bridge(title,abstract):
    from sciencemonitor.monitor_scope import monitor_scope_decision
    assert monitor_scope_decision(title,abstract).decision!='include'


def test_r5_old_note_cannot_bypass_reanalysis(isolated_project):
    import json
    from unittest.mock import patch
    from tests.test_weekly_bugfix_followup import materials
    from tests.test_report_quality_regressions import engine_for_batch
    from sciencemonitor.article_summaries import generate_article_summary_results
    project=isolated_project;engine=engine_for_batch(project)
    engine.config['ollama_api'].update(num_ctx=16384,num_predict=512)
    row={**materials()[0].row,'summary_full_text':long_results()*8,'summary_source_kind':'provided_pdf'}
    calls=[]
    def generate():
        return generate_article_summary_results([row],project/'config/templates/article_summary_template.md',project/'out/auto/article_summaries',engine,root=project,enable_live_fetch=False)
    with patch.object(engine,'_run_structured',side_effect=deterministic_model(calls)):
        first=generate();count=len(calls)
        manifest=next((project/'data/analysis_manifests').glob('*.json'))
        payload=json.loads(manifest.read_text());payload['version']='capacity-v4-section-coverage';manifest.write_text(json.dumps(payload))
        cached=next((engine.cache_root/'articles').glob('*.json'));cache=json.loads(cached.read_text());cache['coverage']['version']='capacity-v4-section-coverage';cached.write_text(json.dumps(cache))
        second=generate()
        assert len(calls)==count+1
        assert second[0].output_path==first[0].output_path
        assert json.loads(manifest.read_text())['version']=='capacity-v5-section-provenance'


@pytest.mark.parametrize('chunks',[None, [None], {}, 'bad'])
def test_r5_malformed_current_upper_coverage_is_not_reused(chunks):
    from sciencemonitor.analysis_capacity import reusable_analysis, VERSION
    assert not reusable_analysis(dict(coverage=dict(strategy='chunked',version=VERSION,analysis_coverage='complete',chunks=chunks)))


def test_r5_upper_coverage_must_bind_exact_source(tmp_path):
    from sciencemonitor.analysis_capacity import reusable_analysis
    engine,_=fake_engine(tmp_path)
    _,manifest=prepare_source(engine,long_results(),'p','article',lambda x:x,{'schema':{}})
    complete=complete_manifest(engine,manifest)
    assert reusable_analysis(dict(coverage=complete),source=long_results())
    assert not reusable_analysis(dict(coverage=complete),source=long_results().replace('\n',' '))
    assert reusable_analysis(dict(coverage=dict(strategy='direct',version='old',analysis_coverage='complete')))


def test_r5_missing_source_queue_uses_current_scope_and_keeps_legacy_rows(tmp_path):
    from types import SimpleNamespace
    from datetime import date
    from unittest.mock import patch
    monitor,_,_=scope_setup();monitor.root=tmp_path
    rows=[dict(title=t,abstract='',doi=str(i),fingerprint=str(i)) for i,t in enumerate([DOMAIN_CASES[0],DOMAIN_CASES[3],'Prediction of camera performance'])]
    monitor.storage=SimpleNamespace(get_recent_papers=lambda *a: rows)
    with patch.object(monitor,'_missing_source_diagnostic_row',side_effect=lambda r:dict(r)) as diagnostic:
        queue=monitor._missing_source_rows_for_report(date(2026,11,16),7,[])
    assert [r['doi'] for r in queue]==['0','1'] and diagnostic.call_count==2
    assert len(monitor.storage.get_recent_papers())==3


@pytest.mark.parametrize('title,abstract,include',[
    ('Storm-time response','Thermospheric density is unrelated to solar activity.',True),
    ('热层响应','热层密度与太阳活动无关。',True),
    ('测量方法','本研究与电离层扰动无关。',False),
    ('Measurement method','The ionosphere is unrelated to this study.',False),
    ('Measurement method','The ionosphere is mentioned as background only.',False),
])
def test_r5_independent_physical_process_is_still_science(title,abstract,include):
    from sciencemonitor.monitor_scope import monitor_scope_decision
    assert (monitor_scope_decision(title,abstract).decision=='include')==include
