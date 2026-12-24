from dataclasses import replace
from pathlib import Path

from tests.test_report_quality_regressions import summaries_for_groups
from sciencemonitor.report_evidence import evidence_catalog, topic_id, validate_claims, render_claims, validate_evidence_payload
from sciencemonitor.reporting_support import report_topic_memberships


def materials():
    return [replace(s, one_sentence=f'热层密度在事件 {i} 增加了 {i+10}%。', body=f'采用仪器 {i} 测量热层密度。') for i,s in enumerate(summaries_for_groups())]


def claim_for(s):
    paper = next(iter(evidence_catalog([s])['papers'].values()))
    frag = next(iter(paper['fragments']))
    return dict(text=paper['fragments'][frag]['text'], evidence=[dict(paper_id=paper['paper_id'], fragment_id=frag)])


def test_ids_survive_reorder_and_alias_doi_upgrade():
    summaries = materials()
    a = evidence_catalog(summaries)
    b = evidence_catalog(list(reversed(summaries)))
    assert a['papers'] == b['papers']
    old = replace(summaries[0], row={**summaries[0].row, 'doi': '', 'fingerprint': 'no-doi'})
    new = replace(old, row={**old.row, 'doi': 'https://doi.org/10.TEST/NEW'})
    merged = evidence_catalog([old, new])
    assert len(merged['papers']) == 1
    assert merged['aliases']['fp:no-doi'] == 'doi:10.test/new'


def test_foreign_and_fabricated_fragment_and_wrong_semantics_are_rejected():
    group = materials()[:2]
    claim = claim_for(group[0])
    assert validate_claims([claim], evidence_catalog(group))[0] == [claim]
    fake = {**claim, 'evidence': [{**claim['evidence'][0], 'fragment_id':'invented'}]}
    assert not validate_claims([fake], evidence_catalog(group))[0]
    wrong = {**claim, 'text':'太阳26周极大值已精确预报。'}
    assert not validate_claims([wrong], evidence_catalog(group))[0]  # IDs legal, unrelated meaning
    assert not validate_claims([claim_for(materials()[3])], evidence_catalog(group))[0]


def test_links_generated_from_evidence_and_papers_with_same_title_stay_distinct():
    group = materials()[:2]
    text = render_claims([claim_for(s) for s in group], group)
    assert text.count('[[') == 2 and 'Paper 1' not in text
    assert len(evidence_catalog(group)['papers']) == 2


def test_topic_members_are_separate_from_claim_evidence_and_journals_enforced():
    summaries = materials()
    label, indices = next(iter(report_topic_memberships(summaries).items()))
    group = [summaries[i-1] for i in indices]
    cat = evidence_catalog(group)
    valid = dict(label=label, topic_id=topic_id(label), paper_indices=indices,
                 member_ids=list(cat['papers']), claims=[claim_for(group[0])], summary='ignored free text')
    checked = validate_evidence_payload({'topic_insights':[valid], 'evidence_sections':[]}, summaries)
    assert checked['topic_insights'][0]['claims'] == valid['claims']
    assert 'ignored' not in checked['topic_insights'][0]['summary']
    wrong = {**valid, 'claims':[claim_for(next(s for s in summaries if s not in group))]}
    assert validate_evidence_payload({'topic_insights':[wrong], 'evidence_sections':[]}, summaries)['topic_insights'] == []
    other = replace(summaries[2], row={**summaries[2].row, 'source_name':'Science'})
    payload = dict(topic_insights=[], evidence_sections=[dict(section='journal:Science',claims=[claim_for(summaries[0])])])
    assert not validate_evidence_payload(payload, [summaries[0], other])['evidence_sections']


def test_manual_import_rejects_wrong_evidence_without_losing_original_response(tmp_path):
    import json
    import pytest
    from datetime import date
    from sciencemonitor.llm import AnalysisEngine
    from sciencemonitor.chatgpt_web_manual import ManualResponsePending, import_manual_response
    engine=AnalysisEngine(tmp_path);engine.provider='chatgpt_web_manual'
    summaries=materials()
    label,indices=next(iter(report_topic_memberships(summaries).items()))
    group=[summaries[i-1] for i in indices]
    payload=dict(overview_bullets=['概览一','概览二'],daily_suggestions=['建议一','建议二'],preference_overview='',work_implication='',
                 preference_paper_indices=[],work_implication_paper_indices=[],journal_insights=[],evidence_sections=[],
                 topic_insights=[dict(label=label,topic_id=topic_id(label),member_ids=list(evidence_catalog(group)['papers']),
                     paper_indices=indices,summary='可追踪片段',claims=[claim_for(group[0])])])
    day=date(2026,11,16)
    with pytest.raises(ValueError, match="复核"):
        engine.analyze_report(day,summaries)
    # Exercise the manual import protocol independently of the automatic admission gate.
    def manual_request():
        return engine._run_structured(engine._build_manual_report_prompt(day,summaries),engine._report_schema(summaries),
                                      "report_synthetic",manual_context=engine._manual_context_for_report(day,summaries))
    with pytest.raises(ManualResponsePending) as pending:
        manual_request()
    bundle=pending.value.bundle
    result=import_manual_response(tmp_path,request_id=bundle.request_id,response_text=json.dumps(payload,ensure_ascii=False))
    previous=result.response_json_path.read_text()
    payload['topic_insights'][0]['claims'][0]['text']='太阳26周预报证明热层密度增加。'
    with pytest.raises(ValueError,match='证据校验失败'):
        import_manual_response(tmp_path,request_id=bundle.request_id,response_text=json.dumps(payload,ensure_ascii=False))
    assert result.response_json_path.read_text()==previous
    analysis=engine._report_from_payload(validate_evidence_payload(manual_request(),summaries),summaries)
    assert analysis.topic_insights[0].claims


def test_oversized_report_batches_keep_journal_and_topic_boundaries(tmp_path):
    from tests.test_report_quality_regressions import engine_for_batch
    from sciencemonitor.report_batches import bounded_report_payload
    from unittest.mock import patch
    from datetime import date
    engine=engine_for_batch(tmp_path)
    summaries=materials()
    def respond(prompt,schema,name,**kwargs):
        catalog=__import__('json').loads(prompt.split('\n',1)[1])
        return {'claims': [
            {'text': '', 'evidence': [{'paper_id': paper['paper_id'], 'fragment_id': next(iter(paper['fragments']))}]}
            for paper in catalog['papers'].values()
        ]}
    with patch.object(engine, '_run_structured', side_effect=respond) as generate:
        payload = bounded_report_payload(engine, date(2026, 11, 16), summaries, 'fixed')
    assert generate.call_count == 1
    checked = validate_evidence_payload(payload, summaries)
    assert checked['topic_insights']
    assert any(item['section'].startswith('journal:') for item in checked['evidence_sections'])
    for item in checked['topic_insights']:
        assert all(ref['paper_id'] in item['member_ids'] for claim in item['claims'] for ref in claim['evidence'])
    assert all(len(item['claims']) <= 4 for item in checked['evidence_sections'])
