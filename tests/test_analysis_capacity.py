import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from sciencemonitor.analysis_capacity import split_source, covered_characters, prepare_source, IncompleteAnalysis, envelope_size


def fake_engine(tmp_path, fail=None):
    calls=[]
    class Engine:
        root=tmp_path
        provider='ollama_api'
        config={'ollama_api':{'model':'test','num_ctx':4096,'num_predict':256}}
        def _analysis_signature(self, kind):return 'model-test-'+kind
        def _run_structured(self,prompt,schema,name,**kw):
            calls.append((prompt,name))
            if fail and fail in prompt: raise RuntimeError('block failed')
            fragments=json.loads(prompt.split('SOURCE_FRAGMENTS\n',1)[-1].split('\nThe previous IDs',1)[0])
            selected=[fragments[0],fragments[-1]] if len(fragments)>1 else fragments
            return {'facts':[{'category':'result','fragment_id':f['fragment_id']} for f in selected]}

    return Engine(),calls


def test_partition_covers_every_character_including_long_single_paragraph():
    text='Introduction\n\n'+'观察数据。'*3000+'\nTAIL_KEY_FACT'
    chunks=split_source(text,800)
    assert ''.join(c['text'] for c in chunks)==text
    assert all(c['end']>c['start'] for c in chunks)
    assert covered_characters([(c['start'],c['end']) for c in chunks])==len(text)
    assert covered_characters([(0,10),(5,15)])==15
    assert chunks[-1]['text'].endswith('TAIL_KEY_FACT')


def test_short_direct_and_long_all_blocks_cached_and_source_change_invalidates(tmp_path):
    engine,calls=fake_engine(tmp_path)
    text='short entire text'
    prepared,manifest=prepare_source(engine,text,'paper','article',lambda body:'task\n'+body,{'name':'a','schema':{}})
    assert prepared==text and not calls and manifest['strategy']=='direct'
    text=('method and result\n\n'*600)+'MIDDLE_FACT\n'+('evidence\n'*600)+'TAIL_FACT'
    prepared,manifest=prepare_source(engine,text,'paper','article',lambda body:'task\n'+body,{'name':'a','schema':{}})
    assert manifest['covered_characters']==len(text) and 'TAIL_FACT' in prepared
    count=len(calls)
    again,second=prepare_source(engine,text,'paper','article',lambda body:'task\n'+body,{'name':'a','schema':{}})
    assert again==prepared and len(calls)==count
    prepare_source(engine,text+'CHANGED','paper','article',lambda body:'task\n'+body,{'name':'a','schema':{}})
    assert len(calls)>count


def test_failed_block_is_recorded_and_resume_only_missing_blocks(tmp_path):
    engine,calls=fake_engine(tmp_path,fail='FAIL_BLOCK')
    text='a'*3000+'FAIL_BLOCK'+'b'*3000
    with pytest.raises(IncompleteAnalysis):
        prepare_source(engine,text,'paper','article',lambda body:body,{'name':'a','schema':{}})
    first_count=len(calls)
    engine._run_structured=lambda prompt,schema,name,**kw: {'facts':[{'category':'result','fragment_id':json.loads(prompt.split('SOURCE_FRAGMENTS\n')[-1])[0]['fragment_id']}]}
    prepared,manifest=prepare_source(engine,text,'paper','article',lambda body:body,{'name':'a','schema':{}})
    assert manifest['covered_characters']==len(text)
    assert any(c['cache_hit'] for c in manifest['chunks'])


def test_codex_keeps_original_input_for_existing_compression(tmp_path):
    engine,calls=fake_engine(tmp_path)
    engine.provider='codex_local'
    text='x'*100000
    prepared,manifest=prepare_source(engine,text,'paper','article',lambda body:body,{'name':'a','schema':{}})
    assert prepared==text and not calls and manifest['analysis_coverage']=='provider_compressed'


def test_utf8_estimate_is_labelled_and_includes_schema_and_reserve():
    size=envelope_size({'num_ctx':4096,'num_predict':1000},'中文'*100,{'schema':{'description':'s'*100}})
    assert size['estimate_method']=='utf8_bytes_upper_estimate'
    assert size['input_token_estimate']>600 and size['output_reserve']==1000


def test_failed_json_and_output_limit_preserve_usage_metadata(tmp_path):
    from tests.test_report_quality_regressions import engine_for_batch
    from sciencemonitor.llm import AnalysisProviderInvalidOutput
    from unittest.mock import patch
    engine=fake_engine(tmp_path)[0]
    engine=engine_for_batch(tmp_path)
    schema={'name':'example','schema':{'type':'object','properties':{'body':{'type':'string'}},'required':['body']}}
    for reason,content in [('length','{"body":"parseable but incomplete"}'),('stop','not valid json'),('load','')]:
        data={'model':'test','message':{'content':content},'done_reason':reason,'prompt_eval_count':20,'eval_count':5}
        with patch('sciencemonitor.llm_api_support.local_chat', return_value=data):
            with pytest.raises(IncompleteAnalysis if reason=="length" else AnalysisProviderInvalidOutput):
                engine._run_ollama_structured('prompt',schema,'failed_'+reason)
    events=[json.loads(line) for line in (tmp_path/'log/token_monitor/api_usage.jsonl').read_text().splitlines()]
    assert len(events)==3 and all(e['total_tokens']==25 and e['status']=='failed' for e in events)
    assert events[0]['response_metadata']['done_reason']=='length'
    with patch('sciencemonitor.llm_api_support.local_chat',side_effect=TimeoutError('offline')):
        with pytest.raises(Exception):engine._run_ollama_structured('prompt',schema,'no_usage')
    last=json.loads((tmp_path/'log/token_monitor/api_usage.jsonl').read_text().splitlines()[-1])
    assert last['total_tokens'] is None and last['usage_state']=='unknown'


def test_reference_only_block_can_complete_without_inventing_scientific_facts(tmp_path):
    from sciencemonitor.analysis_capacity import _request_selections
    engine,_=fake_engine(tmp_path)
    engine._run_structured=lambda *args,**kw: {'facts':[]}
    references='\n'.join(f'Author et al. ({year}). Title. https://doi.org/10.1234/{year}' for year in [2020,2021,2022])
    assert _request_selections(engine,'Analyze references',[dict(fragment_id='ref',text=references)],'source_chunk_ref')['reference_only']
    with pytest.raises(IncompleteAnalysis):
        _request_selections(engine,'Analyze results',[dict(fragment_id='result',text='The storm increased density by 30%.')],'source_chunk_results')


def test_fragment_json_envelope_is_included_in_chunk_partition_budget(tmp_path):
    engine,calls=fake_engine(tmp_path)
    engine.config['ollama_api'].update(num_ctx=8192,num_predict=512)
    text=('The measured values were 1.2.3.4.5.6.7.8.9. '*500)+'TAIL_KEY_FACT'
    prepared,manifest=prepare_source(engine,text,'paper','article',lambda body:body,{'name':'a','schema':{}})
    assert manifest['covered_characters']==len(text)
    from sciencemonitor.analysis_capacity import evidence_schema
    assert all(envelope_size(engine.config['ollama_api'],prompt,evidence_schema())['fits'] for prompt,name in calls)


@pytest.mark.parametrize('heading', ['References', '\nReferences', '6. REFERENCES:\n', '2.1 Bibliography', '参考文献'])
def test_bare_reference_heading_needs_no_scientific_evidence(tmp_path, heading):
    from sciencemonitor.analysis_capacity import complete_manifest
    engine, calls = fake_engine(tmp_path)
    text = ('The observations show a storm-time calcium ion enhancement.\n' * 80) + heading
    scientific_model = engine._run_structured

    def select_science(prompt, schema, name):
        # The actual failed run returned empty facts for its bare References tail.
        if 'section=' in prompt and prompt.split('section=', 1)[1].split(';', 1)[0].lower() in {'references', 'bibliography', '参考文献'}:
            calls.append((prompt, name))
            return {'facts': []}
        return scientific_model(prompt, schema, name)

    engine._run_structured = select_science
    _, manifest = prepare_source(engine, text, '10.1029/2026JA035431', 'deep_read', lambda body: body, {'schema': {}})
    finished = complete_manifest(engine, manifest)
    tail = finished['chunks'][-1]
    assert tail['evidence_status'] == 'references_only'
    assert tail['section_reason'] == 'reference_heading_only'
    assert finished['covered_characters'] == len(text)
    assert finished['coverage_states']['scientific_evidence'] == tail['start']
    assert finished['coverage_states']['references_only'] == len(text) - tail['start']
    assert all('section=References;' not in prompt for prompt, _ in calls)
    calls.clear()
    prepare_source(engine, text, '10.1029/2026JA035431', 'deep_read', lambda body: body, {'schema': {}})
    assert not calls


@pytest.mark.parametrize('text', ['', ' \n', 'Results', 'References\nUnknown citation text', 'References\nThe storm increased density by 30%.'])
def test_heading_exemption_cannot_cover_unknown_or_scientific_body(text):
    from sciencemonitor.source_sections import reference_material
    assert not reference_material(text)


@pytest.mark.parametrize("count, expected", [(60, 1), (74, 2)])
def test_local_split_does_not_shrink_other_sections(tmp_path, count, expected):
    engine, calls = fake_engine(tmp_path)
    engine.config['ollama_api'].update(num_ctx=8192,num_predict=512)
    tail = 'Discussion\n' + ('Interpretable observation in context. ' * count)
    text = 'Results\n' + ('A. ' * 1350) + '\n' + tail
    _,m = prepare_source(engine,text,'sample','article',lambda body:'task\n'+body,{'name':'a','schema':{}})
    assert ''.join(text[c['start']:c['end']] for c in m['chunks']) == text
    from sciencemonitor.analysis_capacity import evidence_schema
    # At this limit, 60 sentences fit in one prompt but 74 need two.
    assert sum(c['section']=='Discussion' for c in m['chunks']) == expected
    assert all(envelope_size(engine.config['ollama_api'], p, evidence_schema())['fits'] for p,_ in calls)
    assert m['covered_characters'] == len(text)
