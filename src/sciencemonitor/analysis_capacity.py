"""Capacity-aware coverage of all available source intervals with resumable chunks.

UTF-8 byte counting is an intentionally conservative estimate, not a tokenizer.
A manifest proves input coverage, not that a model retained every scientific fact.
"""
from __future__ import annotations

import hashlib
import json
from contextlib import contextmanager
from pathlib import Path
from tempfile import NamedTemporaryFile

from .config import data_root
from .run_events import active_run
from .source_sections import RULE_VERSION, reference_material, reference_allowed, source_sections

VERSION = 'capacity-v5-section-provenance'
CACHE_NAMESPACE = 'local-evidence-v2-local-split'


class IncompleteAnalysis(RuntimeError):
    pass


class ScientificConflict(IncompleteAnalysis):
    """A contradictory synthesis may not be replaced silently with an earlier claim."""


def content_hash(text):
    return hashlib.sha256(text.encode()).hexdigest()


def envelope_size(settings, prompt, schema):
    # Match Ollama's nested options precedence, including overrides of deep_read_num_predict.
    effective = {**settings, **(settings.get('options') or {})}
    context = int(effective.get('num_ctx') or effective.get('context_window') or 32768)
    output = int(effective.get('num_predict') or effective.get('max_output_tokens') or 4096)
    if output < 1 or context < 1:
        raise IncompleteAnalysis("Context and output reserve must be positive")
    margin = max(512, context//10)
    # Covers schema serialization, system message and framing beyond the user prompt.
    estimate = len(prompt.encode())+len(json.dumps(schema.get('schema',schema),ensure_ascii=False).encode())+1024
    estimate += len(str(settings.get('system_prompt') or '').encode())
    return dict(context=context, context_basis='configured' if effective.get('num_ctx') or effective.get('context_window') else 'conservative_fallback',
                input_token_estimate=estimate, estimate_method='utf8_bytes_upper_estimate',
                output_reserve=output, safety_margin=margin, fits=estimate+output+margin<=context)


def split_source(text, byte_budget, *, fits=None):
    if byte_budget < 128:
        raise IncompleteAnalysis('Context budget too small after instructions, schema and output reserve')
    chunks=[]
    for section in source_sections(text):
        start=section['start']
        while start<section['end']:
            # Trim once on a UTF-8 boundary. Only a block that overflows its serialized
            # prompt shrinks, without restarting earlier work or reducing later sections.
            sample = text[start:min(section["end"], start+byte_budget)]
            end = start + len(sample.encode()[:byte_budget].decode(errors="ignore"))
            while True:
                if end < section["end"]:
                    boundary = text.rfind("\n", start+(end-start)*3//4, end)
                    if boundary > start:
                        end = boundary + 1
                if fits is None or fits(section, start, end):
                    break
                if end - start <= 128:
                    raise IncompleteAnalysis("A fragment does not fit its context budget")
                end = start + (end-start)*3//4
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
    with NamedTemporaryFile(mode='w', encoding='utf-8', dir=path.parent, delete=False) as target:
        temp = Path(target.name)
        try:
            json.dump(payload, target, ensure_ascii=False, indent=2)
            target.close()
            temp.replace(path)
        finally:
            temp.unlink(missing_ok=True)


def prepare_source(engine, text, paper_id, kind, prompt_builder, schema):
    settings=dict(engine.config.get(engine.provider,{}))
    if kind == 'deep_read' and settings.get('deep_read_num_predict'):
        settings['num_predict']=settings['deep_read_num_predict']
    budget=envelope_size(settings,prompt_builder(text),schema)
    manifest=dict(version=VERSION,paper_id=paper_id,analysis_kind=kind,source_characters=len(text),source_hash=content_hash(text),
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
    byte_budget = int((budget['context']-budget['output_reserve']-budget['safety_margin']-2300)*.9)

    def header(name, start, end, section_start):
        value = _chunk_header(manifest, dict(section=name, start=start, end=end))
        context = text[max(section_start, start-90):start]
        if context.strip():
            value += '\nPreceding context (not selectable): ' + json.dumps(context, ensure_ascii=False)
        return value

    def fits(section, start, end):
        label = header(section['section'], start, end, section['start'])
        prompt = _selection_prompt(label, _source_fragments(text[start:end]))
        return envelope_size(settings, prompt, evidence_schema())['fits']

    chunks = split_source(text, byte_budget, fits=fits)
    for c in chunks:
        c["header"] = header(c["section"], c["start"], c["end"], c["section_start"])
    manifest['chunk_byte_budget']=byte_budget
    signature=engine._analysis_signature('deep_reads' if kind=='deep_read' else 'article_summaries')
    basis='|'.join((selection_signature(),manifest['paper_id'],manifest['source_hash'],signature,
                    kind,str(budget['context']),str(budget['output_reserve']),str(byte_budget)))
    key=content_hash(basis)
    folder=data_root(engine.root)/'analysis_chunks'/key
    manifest_path=data_root(engine.root)/'analysis_manifests'/(key+'.json')
    previous = _manifest_record(manifest_path)
    if previous.get("analysis_coverage") == "complete" and valid_chunk_coverage(previous):
        # Published notes keep their original provenance across retries and new syntheses.
        manifest_path = manifest_path.with_suffix(".pending.json")
    manifest['manifest_path']=str(manifest_path)
    facts=[]
    manifest['chunks']=[dict({k:v for k,v in chunk.items() if k not in ('text','header')},chunk_id=f'chunk:{i}:{chunk["content_hash"][:12]}',status='pending',cache_hit=False) for i,chunk in enumerate(chunks)]
    force = getattr(engine, 'force_reanalysis', False)
    run=active_run()
    if run:
        pending=sum(not reference_allowed(c['text'],c) and (force or _valid_cached_evidence(folder/(record['chunk_id'].replace(':','_')+'.json'),c['text'],c) is None) for c,record in zip(chunks,manifest['chunks']))
        run.set_work('model_analysis',pending+1)  # final synthesis remains after all source blocks
    for i,chunk in enumerate(chunks):
        record=manifest['chunks'][i]
        path=folder/(record['chunk_id'].replace(':','_')+'.json')
        try:
            payload=None if force else _valid_cached_evidence(path, chunk['text'], chunk)
            if payload is None:
                payload=({'facts':[], 'reference_only':True} if reference_allowed(chunk['text'],chunk) else _request_selections(engine,chunk['header'],_source_fragments(chunk['text']),'source_chunk_'+key[:12]+f'_{i}',chunk))
            else:
                record['cache_hit']=True
            entries=payload.get('facts',[])
            if not _valid_evidence(payload,chunk['text'],chunk):
                raise IncompleteAnalysis('Invalid chunk evidence; original source does not support quote')
            if not record['cache_hit']:
                _atomic_json(path,payload)
            facts.append(dict(chunk_id=record['chunk_id'],start=chunk['start'],end=chunk['end'],facts=entries))
            record['status']='completed'
            record['evidence_status']='references_only' if payload.get('reference_only') else 'scientific_evidence'
        except Exception as exc:
            record['status']='failed'
            record['error']=type(exc).__name__+': '+str(exc)
            manifest['analysis_coverage']='incomplete'
            _save_manifest(manifest_path,manifest)
            if run:
                run.emit(operation="analysis_coverage", status="failed", failed_chunk=record["chunk_id"],
                         reason_code=getattr(exc, "selection_error", type(exc).__name__),
                         selection_attempts=getattr(exc, "selection_attempts", None),
                         analysis_manifest=dict(analysis_coverage="incomplete",coverage_states=manifest["coverage_states"]))
            raise IncompleteAnalysis(f'Incomplete source analysis; resumable manifest: {manifest_path}') from exc
        _save_manifest(manifest_path,manifest)
    with generation_guard(engine, manifest):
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


def _manifest_record(path):
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
        return value if isinstance(value, dict) else {}
    except (OSError, ValueError):
        return {}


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
            payload={'facts':[]} if not fragments else json.loads(cache.read_text()) if cache.exists() and not getattr(engine,'force_reanalysis',False) else _request_selections(engine,'Select source evidence for hierarchical synthesis.',fragments,f'source_reduce_{key[:12]}_{level}_{i}',dict(material_type='scientific_or_unknown'))
            quotes={f['quote'] for n in group for f in n.get('facts',[])}
            if (not payload.get('facts') and quotes) or any(f.get('quote') not in quotes for f in payload['facts']):
                raise IncompleteAnalysis('Unsupported reduction evidence')
            _atomic_json(cache,payload)
            reduced.append(dict(children=[n.get('chunk_id',n.get('node_id')) for n in group],node_id=f'{level}:{i}',facts=payload['facts']))
        if len(json.dumps(reduced))>=len(json.dumps(nodes)):
            raise IncompleteAnalysis('Evidence reduction did not converge within context capacity')
        nodes=reduced
    raise IncompleteAnalysis('Evidence reduction exceeded bounded depth')


@contextmanager
def generation_guard(engine, manifest):
    try:
        yield
    except Exception as exc:
        manifest['failure_kind'] = type(exc).__name__
        complete_manifest(engine, manifest, success=False)
        raise


def complete_manifest(engine, manifest, success=True):
    if manifest.get('analysis_coverage') in {'provider_compressed','manual_material'}:
        return manifest
    if success and manifest.get('strategy') == 'chunked' and not valid_chunk_coverage(manifest):
        raise IncompleteAnalysis('Cannot complete a manifest with failed, unknown or uncovered intervals')
    manifest={**manifest,'analysis_coverage':'complete' if success else 'incomplete'}
    if success and str(manifest.get('manifest_path', '')).endswith(".pending.json"):
        pending = Path(manifest["manifest_path"])
        fingerprint = content_hash(json.dumps(manifest, sort_keys=True))
        path = pending.with_name(fingerprint + ".json")
        manifest["manifest_path"] = str(path)
        _atomic_json(path, manifest)
        pending.unlink(missing_ok=True)
    elif manifest.get('manifest_path'):
        _atomic_json(Path(manifest['manifest_path']),manifest)
    else:
        path=data_root(engine.root)/'analysis_manifests'/(content_hash(json.dumps(manifest,sort_keys=True))+'.json')
        manifest['manifest_path']=str(path)
        _atomic_json(path,manifest)
    run=active_run()
    if run:
        safe = dict(manifest)
        if 'science_review' in safe:
            safe['science_review'] = {k:v for k,v in safe['science_review'].items() if k not in ('locations', 'fields')}
        run.emit(operation='analysis_coverage',status='completed' if success else 'failed',analysis_manifest=safe)
    return manifest


def _valid_evidence(payload, text, material=None):
    if not isinstance(payload,dict) or not isinstance(payload.get('facts'),list): return False
    facts=payload['facts']
    if not facts: return bool(payload.get('reference_only')) and reference_allowed(text,material)
    if payload.get('reference_only') or len(facts) > 6: return False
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
            if not part.strip():
                continue
            fragments.append(dict(fragment_id='f:'+content_hash(part)[:16]+':'+str(len(fragments)),text=part))
    return fragments


def _reference_material(text):
    return reference_material(text)


def _selection_prompt(header, fragments):
    choices = [dict(fragment_id=str(i), text=f['text']) for i, f in enumerate(fragments, 1)]
    return header+'\nSelect at most 6 fragment IDs covering concrete methods, results and limitations. Never invent IDs; do not output quotations. Return category and fragment_id only. Only locally confirmed reference blocks may have empty facts. Scientific or unknown blocks require supported evidence; do not turn cited work into findings of this paper. Pair quantitative results with their subject, case, time and metric. Preserve limits, exclusions and contrasting samples. Prefer authors’ data over earlier studies.\nSOURCE_FRAGMENTS\n'+json.dumps(choices,ensure_ascii=False)


def _chunk_header(manifest,chunk):
    return f"Select scientific evidence for paper={manifest['paper_id']}; section={chunk['section']}; offsets={chunk['start']}:{chunk['end']}"


def selection_signature():
    sample = dict(section='Results', start=0, end=1)
    header = _chunk_header({'paper_id':'example'}, sample)
    return content_hash(json.dumps([CACHE_NAMESPACE, RULE_VERSION, evidence_schema(),
                                    _selection_prompt(header, _source_fragments('A. B.'))], sort_keys=True))


def _request_selections(engine, header, fragments, name, material=None):
    catalog = {str(i): f for i, f in enumerate(fragments, 1)}
    if not catalog:
        raise IncompleteAnalysis('No source fragments; coverage cannot be confirmed')
    prompt = _selection_prompt(header, fragments)
    for attempt in range(2):
        payload = engine._run_structured(prompt, evidence_schema(), name+('_selection_retry' if attempt else ''))
        facts = payload.get('facts') if isinstance(payload, dict) else None
        if facts == [] and reference_allowed(''.join(f['text'] for f in fragments), material):
            return {'facts': [], 'reference_only': True}
        if isinstance(facts, list) and 1 <= len(facts) <= 6 and all(
                isinstance(f,dict) and f.get('category') in ('method','result','limitation','context')
                and isinstance(f.get('fragment_id'), str) and f['fragment_id'] in catalog for f in facts):
            return {'facts': [dict(category=f['category'], quote=catalog[f['fragment_id']]['text'],
                                   fragment_id=catalog[f['fragment_id']]['fragment_id']) for f in facts]}
        path=data_root(engine.root)/'analysis_chunks/rejected'/(content_hash(name+str(attempt))+'.json')
        _atomic_json(path,payload)
        reason = 'empty evidence' if facts == [] else 'invalid selection'
        prompt += f'\nThe previous IDs could not be used ({reason}). Choose 1–6 listed IDs from 1 to {len(catalog)}, as strings. Use context for background.'
    error = IncompleteAnalysis(f'Chunk selections remain invalid after one repair ({reason}); rejected payload retained')
    error.selection_error = reason.replace(" ", "_")
    error.selection_attempts = attempt + 1
    raise error


def valid_chunk_coverage(manifest):
    if manifest.get('version') != VERSION or not isinstance(manifest.get('chunks'),list) or not manifest['chunks']:
        return False
    end = 0
    for chunk in manifest['chunks']:
        if not isinstance(chunk,dict) or any(type(chunk.get(k)) is not int for k in ('start','end')):
            return False
        if chunk['start'] != end or chunk['end'] <= end:
            return False
        if chunk.get('status') != 'completed' or chunk.get('evidence_status') not in ('scientific_evidence','references_only'):
            return False
        if chunk['evidence_status'] == 'references_only' and chunk.get('material_type') != 'references':
            return False
        if not chunk.get('section_hash') or chunk.get('section_rule') != RULE_VERSION:
            return False
        end = chunk['end']
    return end == manifest.get('source_characters') == manifest.get('covered_characters')


def reusable_analysis(payload, field='coverage', source=None, *, root=None):
    coverage = payload.get(field, {})
    if not isinstance(coverage,dict): return False
    if source is not None:
        if coverage.get('source_hash') != content_hash(source): return False
        if coverage.get('analysis_coverage') not in ('complete','manual_material','provider_compressed'): return False
        if root is not None and coverage.get("analysis_coverage") == "complete":
            name = Path(str(coverage.get("manifest_path", ""))).name
            if not name or _manifest_record(data_root(root)/"analysis_manifests"/name) != coverage:
                return False
    if coverage.get('strategy') == 'direct' and coverage.get('analysis_coverage') in ('incomplete','pending'):
        return False
    return (coverage.get('strategy') != 'chunked' or
            coverage.get('analysis_coverage') == 'complete' and valid_chunk_coverage(coverage))
