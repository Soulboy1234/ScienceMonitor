"""Select evidence once across capacity-bounded groups, then route it by membership."""
from __future__ import annotations

from copy import deepcopy
import hashlib
import json

from .analysis_capacity import envelope_size
from .report_evidence import (MAX_BRIEF_CHARS, SECTION_INTENTS, claim_schema, evidence_catalog, section_budget,
                              section_members, select_claims, topic_id, validate_claims)
from .reporting_support import report_topic_memberships

BATCH_LIMIT = 4
SCHEMA = {
    'name': 'report_section_claims',
    'schema': {
        'type': 'object',
        'properties': {key: {'type': 'array', 'maxItems': limit, 'items': claim_schema()}
                       for key, limit in [('claims', BATCH_LIMIT), ('work_implication', 2)]},
        'required': ['claims', 'work_implication'],
        'additionalProperties': False,
    },
}


def _selection_schema(provider, catalog):
    """Constrain generated IDs as well as validating paper/fragment pairs after decoding."""
    if provider != "ollama_api":
        return SCHEMA
    papers = {k: v for k, v in catalog["papers"].items() if v["fragments"]}
    if not papers:
        return SCHEMA
    schema = deepcopy(SCHEMA)
    fragments = sorted({fid for paper in papers.values() for fid in paper["fragments"]})
    for section in schema["schema"]["properties"].values():
        claim = section["items"]["properties"]
        claim["text"] = {"type": "string", "enum": [""]}
        claim["evidence"]["maxItems"] = 1
        ref = claim["evidence"]["items"]["properties"]
        ref["paper_id"]["enum"] = list(papers)
        ref["fragment_id"]["enum"] = fragments
    return schema


def _catalog(items):
    catalog = evidence_catalog(items)
    for paper in catalog['papers'].values():
        paper['fragments'] = {
            fid: frag for fid, frag in paper['fragments'].items()
            if len(frag['text']) <= MAX_BRIEF_CHARS and '\n' not in frag['text']
        }
    return catalog


def _prompt(catalog, themes=(), target=""):
    if target:
        field = "work_implication" if target == "work_implication" else "claims"
        task = (f"周报只重选 {target} 的证据，{SECTION_INTENTS.get(target, '仅选本组论文支持的结果')}。"
                f"用 {field} 返回最多 {min(BATCH_LIMIT, section_budget(target))} 条，另一字段返回空数组。")
    else:
        task = (f"为周报选择最多 {BATCH_LIMIT} 条。{SECTION_INTENTS['overview']}。"
                f"work_implication 单独选取至多 2 条。{SECTION_INTENTS['work_implication']}。")
    return (
        f"{task}重点方向 {'、'.join(themes)}。"
        "优先选 one_sentence 的真实 paper_id 和 fragment_id，text 留空由程序取回原文。"
        "不得摘写、改写、删除否定或限定条件。摘要证据不可当作全文。没有证据可留空。\n"
        + json.dumps(catalog, ensure_ascii=False)
    )


def checked_batch_claims(part, catalog):
    raw = part.get('claims') if isinstance(part, dict) else None
    valid, errors = validate_claims(raw, catalog)
    diagnostics = []
    if errors:
        diagnostics.append(dict(reason=errors, fallback=not valid))
    if isinstance(raw, list) and len(raw) > BATCH_LIMIT:
        diagnostics.append(dict(reason='batch_claim_budget', returned=len(raw), limit=BATCH_LIMIT, fallback=False))
    return select_claims(valid, BATCH_LIMIT), diagnostics


def _batch_claims(engine, items, cache_key, target=""):
    settings = engine.config.get(engine.provider, {})
    themes = getattr(getattr(engine,"user_preferences",None), "priority_themes", ())
    batches, current = [], []
    for item in items:
        trial = _catalog(current + [item])
        if current and not envelope_size(settings, _prompt(trial, themes, target), _selection_schema(engine.provider, trial))['fits']:
            batches.append(current)
            current = []
        current.append(item)
    if current:
        batches.append(current)
    claims, implications, diagnostics = [], [], []
    for batch in batches:
        catalog = _catalog(batch)
        if target and not any(p["fragments"] for p in catalog["papers"].values()):
            continue
        prompt = _prompt(catalog, themes, target)
        schema = _selection_schema(engine.provider, catalog)
        if not envelope_size(settings, prompt, schema)['fits']:
            diagnostics.append(dict(reason='single_summary_exceeds_capacity', fallback=True))
            continue
        key = hashlib.sha256((cache_key + prompt + json.dumps(schema, sort_keys=True)).encode()).hexdigest()[:24]
        part = None if target else engine._read_json_cache('report_parts', key)
        if part is not None and (not isinstance(part, dict) or checked_batch_claims(part, catalog)[1]
                                 or validate_claims(part.get('work_implication'), catalog)[1]):
            part = None
        if part is None:
            try:
                part = engine._run_structured(prompt, schema, f'report_part_{key}',
                                              reasoning_effort=engine._analysis_reasoning_effort('report'))
            except Exception as exc:
                if type(exc).__name__ not in {'AnalysisProviderInvalidOutput', 'AnalysisProviderTimeout', 'IncompleteAnalysis'}:
                    raise
                diagnostics.append(dict(reason=type(exc).__name__, fallback=True))
                continue
        selected, issues = checked_batch_claims(part, catalog)
        independent, invalid = validate_claims(part.get('work_implication', []) if isinstance(part,dict) else None, catalog)
        if invalid:
            issues.append(dict(reason=invalid, fallback=True))
        if not target and not issues and isinstance(part,dict) and 'work_implication' in part:
            engine._write_json_cache('report_parts', key, part)
        implications.extend(select_claims(independent, 2))
        claims.extend(selected)
        diagnostics.extend(issues)
    return claims, implications, diagnostics


def bounded_report_payload(engine, report_date, summaries, cache_key, *, repair=None):
    groups = section_members(summaries)
    labels = {topic_id(label): (label, indices) for label, indices in report_topic_memberships(summaries).items()}
    if repair:
        previous, issues = repair
        # Only a real section or exact topic label can establish whom to ask again.
        def failed_section(issue):
            if issue.get("fallback"):
                return str(issue.get("section") or topic_id(str(issue.get("label", ""))))

        targets = {failed_section(issue) for issue in issues}
        groups = {k: v for k, v in groups.items() if k in targets}
        if not groups:
            return None
        diagnostics = [i for i in issues if failed_section(i) not in groups]
        payload = {**previous, "batch_diagnostics": diagnostics, "reference_validation": {}, "evidence_validation": {}}
    else:
        claims, implications, diagnostics = _batch_claims(engine, summaries, cache_key)
        payload = dict(topic_insights=[], evidence_sections=[], batch_diagnostics=diagnostics)
    for section, items in groups.items():
        if repair:
            claims, implications, problems = _batch_claims(engine, items, cache_key, section)
            diagnostics.extend(dict(i, section=section) for i in problems)
        pool = implications if section == 'work_implication' else claims
        members = list(evidence_catalog(items)['papers'])
        eligible = [claim for claim in pool if all(ref['paper_id'] in members for ref in claim['evidence'])]
        budget = section_budget(section)
        if len(eligible) > budget:
            diagnostics.append(dict(section=section, reason='section_claim_budget', returned=len(eligible), limit=budget, fallback=False))
        selected = select_claims(eligible, budget)
        if not selected:
            if repair and not any(i.get("fallback") for i in problems):
                diagnostics.append(dict(section=section, reason="no_valid_selection", fallback=True))
            continue
        if section in labels:
            label, indices = labels[section]
            payload['topic_insights'].append(dict(label=label, topic_id=section, paper_indices=indices,
                                                 member_ids=members, claims=selected))
        else:
            payload['evidence_sections'].append(dict(section=section, claims=selected))
    return payload
