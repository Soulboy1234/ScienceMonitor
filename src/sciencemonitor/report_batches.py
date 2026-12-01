"""Select evidence once across capacity-bounded groups, then route it by membership."""
from __future__ import annotations

import hashlib
import json

from .analysis_capacity import envelope_size
from .report_evidence import (
    MAX_BRIEF_CHARS,
    SECTION_INTENTS,
    claim_schema,
    evidence_catalog,
    section_budget,
    section_members,
    select_claims,
    topic_id,
    validate_claims,
)
from .reporting_support import report_topic_memberships

BATCH_LIMIT = 4
SCHEMA = {
    'name': 'report_section_claims',
    'schema': {
        'type': 'object',
        'properties': {'claims': {'type': 'array', 'maxItems': BATCH_LIMIT, 'items': claim_schema()}},
        'required': ['claims'],
        'additionalProperties': False,
    },
}


def _catalog(items):
    catalog = evidence_catalog(items)
    for paper in catalog['papers'].values():
        paper['fragments'] = {
            fid: frag for fid, frag in paper['fragments'].items()
            if len(frag['text']) <= MAX_BRIEF_CHARS and '\n' not in frag['text']
        }
    return catalog


def _prompt(catalog):
    return (
        f"为周报选择最多 {BATCH_LIMIT} 条。{SECTION_INTENTS['overview']}。"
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


def _batch_claims(engine, items, cache_key):
    settings = engine.config.get(engine.provider, {})
    batches, current = [], []
    for item in items:
        if current and not envelope_size(settings, _prompt(_catalog(current + [item])), SCHEMA)['fits']:
            batches.append(current)
            current = []
        current.append(item)
    if current:
        batches.append(current)
    claims, diagnostics = [], []
    for batch in batches:
        catalog = _catalog(batch)
        prompt = _prompt(catalog)
        if not envelope_size(settings, prompt, SCHEMA)['fits']:
            diagnostics.append(dict(reason='single_summary_exceeds_capacity', fallback=True))
            continue
        key = hashlib.sha256((cache_key + prompt).encode()).hexdigest()[:24]
        part = engine._read_json_cache('report_parts', key)
        if part is None:
            try:
                part = engine._run_structured(prompt, SCHEMA, f'report_part_{key}',
                                              reasoning_effort=engine._analysis_reasoning_effort('report'))
            except Exception as exc:
                if type(exc).__name__ not in {'AnalysisProviderInvalidOutput', 'AnalysisProviderTimeout', 'IncompleteAnalysis'}:
                    raise
                diagnostics.append(dict(reason=type(exc).__name__, fallback=True))
                continue
            engine._write_json_cache('report_parts', key, part)
        selected, issues = checked_batch_claims(part, catalog)
        claims.extend(selected)
        diagnostics.extend(issues)
    return claims, diagnostics


def bounded_report_payload(engine, report_date, summaries, cache_key):
    claims, diagnostics = _batch_claims(engine, summaries, cache_key)
    labels = {topic_id(label): (label, indices) for label, indices in report_topic_memberships(summaries).items()}
    payload = dict(topic_insights=[], evidence_sections=[], batch_diagnostics=diagnostics)
    for section, items in section_members(summaries).items():
        # General result selections do not establish a research implication.
        if section == 'work_implication':
            continue
        members = list(evidence_catalog(items)['papers'])
        eligible = [claim for claim in claims if all(ref['paper_id'] in members for ref in claim['evidence'])]
        budget = section_budget(section)
        if len(eligible) > budget:
            diagnostics.append(dict(section=section, reason='section_claim_budget', returned=len(eligible), limit=budget, fallback=False))
        selected = select_claims(eligible, budget)
        if not selected:
            continue
        if section in labels:
            label, indices = labels[section]
            payload['topic_insights'].append(dict(label=label, topic_id=section, paper_indices=indices,
                                                 member_ids=members, claims=selected))
        else:
            payload['evidence_sections'].append(dict(section=section, claims=selected))
    return payload
