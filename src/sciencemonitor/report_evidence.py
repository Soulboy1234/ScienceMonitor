"""Versioned extractive report claims. IDs alone do not establish entailment.

This first contract deliberately accepts only text present in cited fragments.
Paraphrases need scientific review; they fall back to the original summaries.
"""
from __future__ import annotations

import hashlib
import json
import re
from urllib.parse import quote

from .article_summary_markdown import obsidian_link, obsidian_target
from .article_summary_meta import display_title, row_value
from .report_references import explicit_references

CONTRACT_VERSION = 'report-evidence-v3-complete-selection'
SECTION_BUDGETS = {'overview': 8, 'daily_suggestions': 4, 'preference_overview': 3, 'work_implication': 2}
SECTION_INTENTS = {
    'overview': '窗口内有代表性的、对象与结果明确的论文，每篇一条',
    'daily_suggestions': '值得跟踪的具体事件或物理过程，引用直接观测或分析该过程的论文',
    'preference_overview': '优先匹配当前研究偏好，保留论文中特定对象、变量或方法',
    'work_implication': '只选支持可借鉴方法或待验证问题的材料，无依据时留空',
}
MAX_BRIEF_CHARS = 420


def section_budget(section):
    return SECTION_BUDGETS.get(section, 3)


def select_claims(claims, limit):
    selected, seen_papers = [], set()
    # Prefer the complete compact field before the complete body. Keep the
    # model's ordering within each category.
    ordered = sorted(claims, key=lambda claim: not all(
        ref['fragment_id'].startswith('one_sentence:') for ref in claim['evidence']
    ))
    for claim in ordered:
        papers = {ref['paper_id'] for ref in claim['evidence']}
        if not papers & seen_papers:
            selected.append(claim)
            seen_papers.update(papers)
        if len(selected) == limit:
            break
    return selected



def digest(text):
    return hashlib.sha256(text.encode()).hexdigest()[:16]


def normalized_doi(value):
    return re.sub(r'^(?:https?://(?:dx\.)?doi\.org/|doi:\s*)', '', str(value or '').strip(), flags=re.I).lower()


def paper_identity(summary):
    doi = normalized_doi(row_value(summary.row, 'doi'))
    fingerprint = row_value(summary.row, 'fingerprint')
    fallback = 'title:'+digest('|'.join(row_value(summary.row,k).strip().lower() for k in ('title','published_date','authors')))
    canonical = 'doi:'+doi if doi else 'fp:'+fingerprint if fingerprint else fallback
    aliases = [canonical, fallback]
    if fingerprint:
        aliases.append('fp:'+fingerprint)
    return canonical, aliases


def topic_id(label):
    return 'topic:'+digest(label)


def _source_boundary(summary):
    return 'abstract' if '信息来源/仅摘要' in summary.tags else getattr(summary, 'source_status', 'unknown')


def evidence_catalog(summaries):
    identities = [paper_identity(s) for s in summaries]
    aliases = {}
    # DOI identities win when a DOI-less record has the same bibliographic alias.
    for canonical, keys in sorted(identities, key=lambda pair: pair[0].startswith('doi:')):
        for key in keys:
            # A shared fingerprint must not merge different explicit DOIs.
            if key in aliases and aliases[key].startswith('doi:') and canonical.startswith('doi:'):
                if aliases[key] != canonical:
                    continue
            aliases[key] = canonical
    papers = {}
    for summary, (original, keys) in zip(summaries, identities):
        canonical = original if original.startswith('doi:') else next((aliases[k] for k in keys if aliases.get(k, '').startswith('doi:')), aliases.get(original, original))
        for key in keys:
            if not key.startswith('doi:') or key == canonical:
                aliases[key] = canonical
        fragments = {}
        for field in ('one_sentence', 'body'):
            text = str(getattr(summary, field, '') or '').strip()
            if field == "body" and text.startswith("「科学问题」"):
                from .scientific_brief import read_fields
                if read_fields(text):
                    continue  # The result already has its own complete, evidence-bound field.
            # A complete field is the smallest trusted semantic unit. Sentence/line
            # splitting can detach conditions, negations, decimals and PDF wraps.
            if text:
                fid = field+':'+digest(text)
                fragments[fid] = dict(text=text, source_boundary=_source_boundary(summary), field=field)
        papers[canonical] = dict(paper_id=canonical, title=row_value(summary.row,'title'), fragments=fragments)
    return dict(version=CONTRACT_VERSION, papers=dict(sorted(papers.items())), aliases=aliases)


def _plain(text):
    return re.sub(r'(?<=[\u4e00-\u9fff]) +| +(?=[\u4e00-\u9fff])', '', re.sub(r'\s+', ' ', str(text or '')).strip())


def conclusion_key(paper_id, text):
    return paper_id, _plain(text).rstrip('。')


def validate_claims(claims, catalog):
    accepted, issues = [], []
    if not isinstance(claims, list):
        return [], ['claims_not_array']
    for claim in claims:
        if not isinstance(claim, dict) or not isinstance(claim.get('text'), str) or not isinstance(claim.get('evidence'), list) or not claim['evidence']:
            issues.append('empty_claim_or_evidence')
            continue
        fragments, refs = [], []
        for ref in claim['evidence']:
            if not isinstance(ref, dict) or not isinstance(ref.get('paper_id'), str) or not isinstance(ref.get('fragment_id'), str):
                break
            pid = catalog['aliases'].get(ref.get('paper_id'), ref.get('paper_id'))
            frag = catalog['papers'].get(pid, {}).get('fragments', {}).get(ref.get('fragment_id'))
            if frag is None:
                break
            fragments.append(frag['text'])
            refs.append(dict(paper_id=pid, fragment_id=ref['fragment_id']))
        else:
            text = claim['text'].strip() or fragments[0]
            # Deterministic conservative entailment policy: exact extract, not a generated quote.
            if not any(explicit_references(text)) and all(_plain(text) == _plain(fragment) for fragment in fragments):
                accepted.append(dict(text=fragments[0], evidence=refs))
                continue
        issues.append('foreign_fragment_or_unsupported_text')
    return accepted, issues


def section_members(summaries):
    from .reporting_support import normalize_report_journal_name, report_topic_memberships
    sections = {name:list(summaries) for name in ('overview', 'daily_suggestions', 'preference_overview', 'work_implication')}
    for label, indices in report_topic_memberships(summaries).items():
        sections[topic_id(label)] = [summaries[i-1] for i in indices]
    for summary in summaries:
        journal = normalize_report_journal_name(row_value(summary.row, 'source_name') or row_value(summary.row, 'journal_title'))
        sections.setdefault('journal:'+journal, []).append(summary)
    return sections


def _checked_items(payload, context):
    for field in ('topic_insights', 'evidence_sections'):
        items = payload.get(field, [])
        for item in (items if isinstance(items,list) else [None]):
            item = item if isinstance(item,dict) else {}
            key = item.get('topic_id' if field == 'topic_insights' else 'section')
            cat = context.get(key, evidence_catalog([])) if isinstance(key,str) else evidence_catalog([])
            claims, errors = validate_claims(item.get('claims'),cat)
            if not isinstance(key,str) or key not in context or (field == 'evidence_sections' and key.startswith('topic:')):
                errors.append('unknown_section')
            if field == 'topic_insights':
                members = item.get('member_ids')
                members = [cat['aliases'].get(m,m) for m in members] if isinstance(members,list) and all(isinstance(m,str) for m in members) else []
                if key != topic_id(str(item.get('label',''))) or sorted(members) != sorted(cat['papers']) or not claims:
                    errors.append('invalid_topic_identity_or_members')
            yield field, item, key, claims, errors


def validate_evidence_payload(payload, summaries):
    if 'evidence_sections' not in payload:
        return payload  # legacy numbering validation remains in effect
    output = dict(topic_insights=[], evidence_sections=[])
    issues = list((payload.get('evidence_validation') or {}).get('issues', []))
    grouped = {}
    for field,item,key,claims,errors in _checked_items(payload,import_context(summaries)):
        invalid_group = bool(set(errors) & {'invalid_topic_identity_or_members', 'unknown_section'})
        if errors:
            # The report's approved label and membership determine the group, never a conflicting model ID.
            affected = topic_id(str(item.get('label', ''))) if field == 'topic_insights' else key
            issues.append(dict(section=affected, reasons=errors, fallback=invalid_group or not claims))
        if claims and not invalid_group:
            _, accumulated = grouped.setdefault((field, key), (item, []))
            accumulated.extend(claims)
    for (field, key), (item, claims) in grouped.items():
        budget = section_budget(key)
        if len(claims) > budget:
            issues.append(dict(section=key, reasons=['section_claim_budget'], returned=len(claims), limit=budget, fallback=False))
        claims = select_claims(claims, budget)
        output[field].append({**item, 'claims':claims, 'summary':'；'.join(c['text'] for c in claims)})
    return {**payload,**output,'overview_bullets':[], 'daily_suggestions':[], 'preference_overview':'',
            'work_implication':'', 'journal_insights':[], 'evidence_validation':dict(version=CONTRACT_VERSION,issues=issues)}


def report_paper_link(path, label):
    target = obsidian_target(path)
    if any(char in target for char in "#[]|") or any(char in label for char in "[]|"):
        # Obsidian treats a literal # in a wikilink as a heading separator.
        safe_label = label.replace("[", r"\[").replace("]", r"\]")
        return f"[{safe_label}](../{quote(target, safe='/')}.md)"
    return obsidian_link(path, label)


def report_summary_link(summary):
    """Render a report article link with the Chinese summary title when available."""
    label = str(getattr(summary, 'chinese_title', '') or '').strip() or display_title(summary.row)
    return report_paper_link(summary.output_path, label)


def render_claim_lines(claims, summaries, *, brief=False, seen=None, limit=None):
    catalog = evidence_catalog(summaries)
    valid, errors = validate_claims(claims, catalog)
    if errors:
        return []
    by_id = {}
    for summary in summaries:
        pid = paper_identity(summary)[0]
        by_id.setdefault(catalog['aliases'].get(pid, pid), summary)
    lines = []
    for claim in (select_claims(valid, limit) if limit is not None else valid):
        links = []
        keys = {conclusion_key(ref['paper_id'], claim['text']) for ref in claim['evidence']}
        linked_only = brief and (len(claim['text']) > MAX_BRIEF_CHARS or '\n' in claim['text'])
        if seen is not None and keys & seen:
            linked_only = True
        for ref in claim['evidence']:
            summary = by_id.get(ref['paper_id'])
            if summary is None:
                return []
            link = report_summary_link(summary)
            if link not in links:
                links.append(link)
        lines.append(' / '.join(links) if linked_only else claim['text']+'（'+'；'.join(links)+'）')
        if seen is not None and not linked_only:
            seen.update(keys)
    return lines


def render_claims(claims, summaries):
    return '；'.join(render_claim_lines(claims, summaries))


def evidence_prompt_lines(summaries):
    cat = evidence_catalog(summaries)
    groups = {key:list(evidence_catalog(items)['papers']) for key,items in section_members(summaries).items()}
    return ['证据契约 '+CONTRACT_VERSION+'：优先选择 evidence 中的片段 ID 并令 claim.text 为空字符串，代码取回完整字段；若提供非空 text，必须等于代码提供的完整片段文本（允许排版空白归一化），不得截取子串、删去限定；每个引用均须独立支持完整文本；不能把其他组事实改写到合法ID下。',
            '主题同时返回 topic_id/member_ids/claims，成员是全部成员，evidence 是本条实际证据；fragment_id 仅可从代码提供的片段中选择。',
            'evidence_sections 对应概览/建议/偏好/启发/期刊；无支持时留空，代码回退。不写 Paper N、外部链接或自造引文。',
            '栏目职责与最多条数：'+json.dumps({key: [intent, section_budget(key)] for key, intent in SECTION_INTENTS.items()}, ensure_ascii=False),
            '期刊和主题作为索引，避免在多个栏目复述同一论文结论；优先完整 one_sentence，过长原文请只保留该论文入口。',
            '期刊栏目 section 必须逐字使用允许成员中的 journal: 键，只引用该期刊的成员。没有有效证据时省略该栏目。',
            '允许成员：'+json.dumps(groups, ensure_ascii=False), '可引用的原始片段（source_boundary 说明证据边界）：'+json.dumps(cat, ensure_ascii=False)]


def claim_schema():
    return dict(type='object', properties=dict(text=dict(type='string', description='Prefer empty string: select evidence IDs and let code retrieve complete original text. Nonempty text must equal every complete cited fragment.'), evidence=dict(type='array', minItems=1,
                items=dict(type='object', properties=dict(paper_id=dict(type='string'),fragment_id=dict(type='string')),
                           required=['paper_id','fragment_id'],additionalProperties=False))),
                required=['text','evidence'], additionalProperties=False)


def render_legacy_text(text, allowed, all_papers=()):
    from .report_references import PREFIX, NUMBERS
    refs, errors = explicit_references(text)
    if errors or (refs and (not all_papers or min(refs) < 1 or max(refs) > len(all_papers))):
        return ''
    allowed_ids = set(evidence_catalog(allowed)['papers'])
    if any(paper_identity(all_papers[n-1])[0] not in allowed_ids for n in refs):
        return ''
    result, cursor = [], 0
    for prefix in PREFIX.finditer(text):
        token = NUMBERS.match(text[prefix.end():])
        if token is None:
            return ''
        numbers, _ = explicit_references(text[prefix.start():prefix.end()+token.end()])
        result.append(text[cursor:prefix.start()])
        result.append('；'.join(report_summary_link(all_papers[n-1]) for n in sorted(numbers)))
        cursor = prefix.end()+token.end()
    result.append(text[cursor:])
    return ''.join(result)


def section_text(analysis, section, summaries, legacy=''):
    if analysis is None:
        return ''
    claims = analysis.evidence_sections.get(section)
    if claims is not None:
        return render_claims(claims, summaries)
    return render_legacy_text(legacy, summaries, analysis.reference_papers)


def import_context(summaries):
    return {key:evidence_catalog(items) for key,items in section_members(summaries).items()}


def validate_imported_evidence(payload, context):
    if not isinstance(context,dict) or any(not isinstance(cat,dict) or cat.get('version') != CONTRACT_VERSION for cat in context.values()):
        return [dict(section=None,reasons=['obsolete_evidence_context_regenerate_request'])]
    return [dict(section=key,reasons=errors) for _,_,key,_,errors in _checked_items(payload,context) if errors]
