"""Capacity-aware coverage of all available source intervals with resumable chunks.

UTF-8 byte counting is an intentionally conservative estimate, not a tokenizer.
A manifest proves input coverage, not that a model retained every scientific fact.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

from .config import data_root
from .run_events import active_run
from .source_sections import reference_material, reference_allowed, source_sections

VERSION = 'capacity-v5-section-provenance'
CACHE_NAMESPACE = 'capacity-v4-section-coverage'


class IncompleteAnalysis(RuntimeError):
    pass


def content_hash(text):
    return hashlib.sha256(text.encode()).hexdigest()


def envelope_size(settings, prompt, schema):
    context = int(settings.get('num_ctx') or settings.get('context_window') or 32768)
    output = int(settings.get('num_predict') or settings.get('max_output_tokens') or 4096)
    margin = max(512, context//10)
    # Covers schema serialization, system message and framing beyond the user prompt.
    estimate = len(prompt.encode())+len(json.dumps(schema.get('schema',schema),ensure_ascii=False).encode())+1024
    return dict(context=context, context_basis='configured' if settings.get('num_ctx') or settings.get('context_window') else 'conservative_fallback',
                input_token_estimate=estimate, estimate_method='utf8_bytes_upper_estimate',
                output_reserve=output, safety_margin=margin, fits=estimate+output+margin<=context)


def split_source(text, byte_budget):
    if byte_budget < 128:
        raise IncompleteAnalysis('Context budget too small after instructions, schema and output reserve')
    chunks=[]
    for section in source_sections(text):
        start=section['start']
        while start<section['end']:
            end=min(section['end'],start+byte_budget)
            while len(text[start:end].encode())>byte_budget:
                end=start+max(1,int((end-start)*.8))
            if end<section['end']:
                boundary=text.rfind('\n',start+(end-start)*3//4,end)
                if boundary>start:
                    end=boundary+1
            block=text[start:end]
            chunks.append(dict(start=start,end=end,text=block,section=section['section'],
                               material_type=section['material_type'],
                               section_start=section['start'],section_end=section['end'],
                               section_hash=section['section_hash'],section_rule=section['section_rule'],
                               section_reason=section['section_reason'],
                               content_hash=content_hash(block)))
            start=end
    return chunks


def covered_characters(intervals):
    total=end=0
    for a,b in sorted(intervals):
        if b>a:
            total+=max(0,b-max(a,end))
            end=max(end,b)
    return total


def evidence_schema():
    return {'name':'source_chunk_evidence', 'schema':{'type':'object','properties':{'facts':{'type':'array','minItems':0,'maxItems':6,'items':{
        'type':'object','properties':{'category':{'type':'string','enum':['method','result','limitation','context']},'fragment_id':{'type':'string'}},
        'required':['category','fragment_id'],'additionalProperties':False}}},'required':['facts'],'additionalProperties':False}}


def _atomic_json(path, payload):
    path.parent.mkdir(parents=True,exist_ok=True)
    temp=path.with_suffix('.tmp')
    temp.write_text(json.dumps(payload,ensure_ascii=False,indent=2)+'\n')
    temp.replace(path)


def prepare_source(engine, text, paper_id, kind, prompt_builder, schema):
    settings=dict(engine.config.get(engine.provider,{}))
    if kind == 'deep_read' and settings.get('deep_read_num_predict'):
        settings['num_predict']=settings['deep_read_num_predict']
    budget=envelope_size(settings,prompt_builder(text),schema)
    manifest=dict(version=VERSION,paper_id=paper_id,source_characters=len(text),source_hash=content_hash(text),
                  provider=engine.provider,model=settings.get('model',''),budget=budget,chunks=[],covered_characters=0,
                  strategy='direct',analysis_coverage='pending')
    if engine.provider in {'codex_local','chatgpt_web_manual'}:
        manifest['analysis_coverage']='provider_compressed' if engine.provider=='codex_local' else 'manual_material'
        return text,manifest
    if budget['fits']:
        manifest['covered_characters']=len(text)
        return text,manifest
    manifest['strategy']='chunked'
    return _prepare_chunks(engine,text,kind,prompt_builder,schema,manifest)


def _prepare_chunks(engine,text,kind,prompt_builder,schema,manifest):
    settings=dict(engine.config.get(engine.provider,{}))
    budget=manifest['budget']
    settings['num_predict']=budget['output_reserve']
    # Extra capacity for metadata per chunk and final task instructions.
    byte_budget=int((budget['context']-budget['output_reserve']-budget['safety_margin']-2300)*.7)
    chunks=split_source(text,byte_budget)
    while any(not envelope_size(settings,_selection_prompt(_chunk_header(manifest,c),_source_fragments(c['text'])),evidence_schema())['fits'] for c in chunks):
        byte_budget //= 2
        chunks=split_source(text,byte_budget)
    manifest['chunk_byte_budget']=byte_budget
    signature=engine._analysis_signature('deep_reads' if kind=='deep_read' else 'article_summaries')
    basis='|'.join((CACHE_NAMESPACE,manifest['paper_id'],manifest['source_hash'],signature,kind,str(budget['context']),str(budget['output_reserve']),content_hash(json.dumps(schema,sort_keys=True))))
    key=content_hash(basis)
    folder=data_root(engine.root)/'analysis_chunks'/key
    manifest_path=data_root(engine.root)/'analysis_manifests'/(key+'.json')
    manifest['manifest_path']=str(manifest_path)
    facts=[]
    manifest['chunks']=[dict({k:v for k,v in chunk.items() if k!='text'},chunk_id=f'chunk:{i}:{chunk["content_hash"][:12]}',status='pending',cache_hit=False) for i,chunk in enumerate(chunks)]
    run=active_run()
    if run:
        pending=sum(not reference_allowed(c['text'],c) and _valid_cached_evidence(folder/(record['chunk_id'].replace(':','_')+'.json'),c['text'],c) is None for c,record in zip(chunks,manifest['chunks']))
        run.set_work('model_analysis',pending+1)  # final synthesis remains after all source blocks
    for i,chunk in enumerate(chunks):
        record=manifest['chunks'][i]
        path=folder/(record['chunk_id'].replace(':','_')+'.json')
        try:
            payload=_valid_cached_evidence(path, chunk['text'], chunk)
            if payload is None:
                payload=({'facts':[], 'reference_only':True} if reference_allowed(chunk['text'],chunk) else _request_selections(engine,_chunk_header(manifest,chunk),_source_fragments(chunk['text']),'source_chunk_'+key[:12]+f'_{i}',chunk))
            else:
                record['cache_hit']=True
            entries=payload.get('facts',[])
            if not _valid_evidence(payload,chunk['text'],chunk):
                raise IncompleteAnalysis('Invalid chunk evidence; original source does not support quote')
            _atomic_json(path,payload)
            facts.append(dict(chunk_id=record['chunk_id'],start=chunk['start'],end=chunk['end'],facts=entries))
            record['status']='completed'
            record['evidence_status']='references_only' if payload.get('reference_only') else 'scientific_evidence'
        except Exception as exc:
            record['status']='failed'
            record['error']=type(exc).__name__+': '+str(exc)
            _save_manifest(manifest_path,manifest)
            raise IncompleteAnalysis(f'Incomplete source analysis; resumable manifest: {manifest_path}') from exc
        _save_manifest(manifest_path,manifest)
    aggregate=_reduce_evidence(engine,facts,prompt_builder,schema,settings,key)
    manifest['analysis_coverage']='source_blocks_complete'
    manifest['covered_characters']=covered_characters((c['start'],c['end']) for c in manifest['chunks'] if c['status']=='completed')
    manifest['hierarchical']=aggregate[1]
    _save_manifest(manifest_path,manifest)
    return aggregate[0],manifest


def _save_manifest(path,manifest):
    manifest['covered_characters']=covered_characters((c['start'],c['end']) for c in manifest['chunks'] if c['status']=='completed')
    manifest['coverage_states']={state:sum(c['end']-c['start'] for c in manifest['chunks'] if c.get('evidence_status',c['status'])==state) for state in ('scientific_evidence','references_only','pending','failed')}
    _atomic_json(path,manifest)


def _reduce_evidence(engine,facts,builder,schema,settings,key):
    # Every final/reduction input has explicit provenance to all children it consumes.
    nodes=facts
    for level in range(8):
        text='MULTI_BLOCK_EVIDENCE (all available source intervals analyzed separately; not one simultaneous raw read)\n'+json.dumps(nodes,ensure_ascii=False)
        if envelope_size(settings,builder(text),schema)['fits']:
            return text,level>0
        prefix='Extract the most informative verbatim quotes from evidence; preserve scientific limits. quote must appear in the input.\nSOURCE_BLOCK\n'
        groups=[]
        current=[]
        for node in nodes:
            trial=current+[node]
            if current and not envelope_size(settings,prefix+json.dumps(trial,ensure_ascii=False),evidence_schema())['fits']:
                groups.append(current);current=[]
            current.append(node)
        if current: groups.append(current)
        reduced=[]
        for i,group in enumerate(groups):
            raw=json.dumps(group,ensure_ascii=False)
            prompt='Extract the most informative verbatim quotes from evidence; preserve scientific limits. quote must appear in the input.\nSOURCE_BLOCK\n'+raw
            if not envelope_size(settings,prompt,evidence_schema())['fits']:
                raise IncompleteAnalysis('Evidence node cannot fit reduction capacity')
            cache=data_root(engine.root)/'analysis_chunks'/key/f'reduce_{level}_{content_hash(raw)[:16]}.json'
            fragments=[dict(fragment_id='fact:'+content_hash(f['quote'])[:16],text=f['quote']) for node in group for f in node['facts']]
            payload={'facts':[]} if not fragments else json.loads(cache.read_text()) if cache.exists() else _request_selections(engine,'Select source evidence for hierarchical synthesis.',fragments,f'source_reduce_{key[:12]}_{level}_{i}',dict(material_type='scientific_or_unknown'))
            quotes={f['quote'] for n in group for f in n.get('facts',[])}
            if (not payload.get('facts') and quotes) or any(f.get('quote') not in quotes for f in payload['facts']):
                raise IncompleteAnalysis('Unsupported reduction evidence')
            _atomic_json(cache,payload)
            reduced.append(dict(children=[n.get('chunk_id',n.get('node_id')) for n in group],node_id=f'{level}:{i}',facts=payload['facts']))
        if len(json.dumps(reduced))>=len(json.dumps(nodes)):
            raise IncompleteAnalysis('Evidence reduction did not converge within context capacity')
        nodes=reduced
    raise IncompleteAnalysis('Evidence reduction exceeded bounded depth')


def complete_manifest(engine, manifest, success=True):
    if manifest.get('analysis_coverage') in {'provider_compressed','manual_material'}:
        return manifest
    if success and manifest.get('strategy') == 'chunked' and not valid_chunk_coverage(manifest):
        raise IncompleteAnalysis('Cannot complete a manifest with failed, unknown or uncovered intervals')
    manifest={**manifest,'analysis_coverage':'complete' if success else 'incomplete'}
    if manifest.get('manifest_path'):
        _atomic_json(Path(manifest['manifest_path']),manifest)
    else:
        path=data_root(engine.root)/'analysis_manifests'/(content_hash(json.dumps(manifest,sort_keys=True))+'.json')
        manifest['manifest_path']=str(path)
        _atomic_json(path,manifest)
    run=active_run()
    if run:
        run.emit(operation='analysis_coverage',status='completed' if success else 'failed',analysis_manifest=manifest)
    return manifest


def _valid_evidence(payload, text, material=None):
    if not isinstance(payload,dict) or not isinstance(payload.get('facts'),list): return False
    facts=payload['facts']
    if not facts: return bool(payload.get('reference_only')) and reference_allowed(text,material)
    if payload.get('reference_only'): return False
    fragments={f['fragment_id']:f['text'] for f in _source_fragments(text)}
    return all(isinstance(f,dict) and isinstance(f.get('fragment_id'),str) and isinstance(f.get('category'),str) and f.get('category') in {'method','result','limitation','context'} and isinstance(f.get('quote'),str) and fragments.get(f['fragment_id']) == f['quote'] for f in facts)


def _valid_cached_evidence(path, text, material=None):
    try:
        payload=json.loads(path.read_text())
        return payload if _valid_evidence(payload,text,material) else None
    except (OSError, ValueError):
        return None


def _source_fragments(text):
    import re
    fragments=[]
    # Decimal points and DOI punctuation are not sentence boundaries.
    cuts=[0, *(m.end() for m in re.finditer(r'[。！？!?]|\.(?=\s+[A-Z]|$)|\n',text)), len(text)]
    for left,right in zip(cuts,cuts[1:]):
        for start in range(left,right,500):
            part=text[start:min(start+500,right)]
            fragments.append(dict(fragment_id='f:'+content_hash(part)[:16]+':'+str(len(fragments)),text=part))
    return fragments


def _reference_material(text):
    return reference_material(text)


def _selection_prompt(header, fragments):
    return header+'\nSelect at most 6 fragment IDs covering concrete methods, results and limitations. Never invent IDs; do not output quotations. Return category and fragment_id only. Only locally confirmed reference blocks may have empty facts. Scientific or unknown blocks require supported evidence; do not turn cited work into findings of this paper.\nSOURCE_FRAGMENTS\n'+json.dumps(fragments,ensure_ascii=False)


def _chunk_header(manifest,chunk):
    return f"Select scientific evidence for paper={manifest['paper_id']}; section={chunk['section']}; offsets={chunk['start']}:{chunk['end']}"


def _request_selections(engine, header, fragments, name, material=None):
    catalog={f['fragment_id']:f['text'] for f in fragments}
    if not fragments:raise IncompleteAnalysis('No source fragments; coverage cannot be confirmed')
    prompt=_selection_prompt(header,fragments)
    for attempt in range(2):
        payload=engine._run_structured(prompt,evidence_schema(),name+('_selection_retry' if attempt else ''))
        facts=payload.get('facts') if isinstance(payload,dict) else None
        if isinstance(facts,list) and not facts and reference_allowed(''.join(catalog.values()),material):
            return {'facts':[], 'reference_only':True}
        if isinstance(facts,list) and facts and len(facts)<=6 and all(isinstance(f,dict) and isinstance(f.get('category'),str) and f.get('category') in {'method','result','limitation','context'} and isinstance(f.get('fragment_id'),str) and f.get('fragment_id') in catalog for f in facts):
            return {'facts':[dict(category=f['category'],quote=catalog[f['fragment_id']],fragment_id=f['fragment_id']) for f in facts]}
        path=data_root(engine.root)/'analysis_chunks/rejected'/(content_hash(name+str(attempt))+'.json')
        _atomic_json(path,payload)
        prompt+='\nThe previous IDs were invalid. Return only IDs present above, no more than six.'
    raise IncompleteAnalysis('Chunk selections remain invalid after one repair; rejected payload retained')



def valid_chunk_coverage(manifest):
    if manifest.get('version') != VERSION or not isinstance(manifest.get('chunks'),list) or not manifest['chunks']:
        return False
    end = 0
    for chunk in manifest['chunks']:
        if not isinstance(chunk,dict) or chunk.get('start') != end or not isinstance(chunk.get('end'),int) or chunk['end'] <= end:
            return False
        if chunk.get('status') != 'completed' or chunk.get('evidence_status') not in {'scientific_evidence','references_only'}:
            return False
        if chunk['evidence_status'] == 'references_only' and chunk.get('material_type') != 'references':
            return False
        if not chunk.get('section_hash') or not chunk.get('section_rule'):
            return False
        end = chunk['end']
    return end == manifest.get('source_characters') == manifest.get('covered_characters')


def reusable_analysis(payload, field='coverage', source=None):
    coverage = payload.get(field, {})
    if not isinstance(coverage,dict): return False
    if coverage.get('strategy') == 'chunked' and source is not None and coverage.get('source_hash') != content_hash(source): return False
    return (coverage.get('strategy') != 'chunked' or
            coverage.get('analysis_coverage') == 'complete' and valid_chunk_coverage(coverage))
