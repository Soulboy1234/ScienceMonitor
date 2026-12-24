"""A label in a note or a cache cannot supersede its supporting review."""
from types import SimpleNamespace
import pytest
from sciencemonitor.summary_coverage import pending_review, note_needs_reanalysis, preserve_coverage_marker


@pytest.mark.parametrize("coverage", ["manual_material","unknown","incomplete"])
def test_quote_label_cannot_override_unverified_material(coverage):
    note = SimpleNamespace(analysis_coverage=coverage, science_status="quotes_located")
    assert pending_review(note)


def test_quote_label_missing_its_manifest_is_stale(tmp_path):
    p = tmp_path/"test.md"
    p.write_text(preserve_coverage_marker("test", dict(analysis_coverage="complete",science_status="quotes_located")))
    assert note_needs_reanalysis(p, tmp_path)


def reviewed_notes(engine, notes):
    """Build the local records used by focused report tests, without starting a provider."""
    from dataclasses import replace
    from sciencemonitor.analysis_capacity import VERSION, complete_manifest, content_hash
    from sciencemonitor.science_review import REVIEW_VERSION
    from sciencemonitor.summary_coverage import attach_analysis_metadata, body_hash
    from sciencemonitor.task_model import route_key

    result = []
    for n in notes:
        text = dict(n.row).get("abstract") or "Independent synthetic measurement."
        review = dict(version=REVIEW_VERSION, status="quotes_located", issues=[], fact_gaps=[],
                      selected_claims=1, checked_claims=1, unselected_claims=0, relation_status="matched",
                      locations=[dict(index=1,start=0,end=len(text),quote=text)])
        record = complete_manifest(engine, dict(version=VERSION, paper_id=n.row["doi"] or n.row["fingerprint"],
            analysis_kind="article", strategy="direct", model_route=route_key(engine), provider=engine.provider,
            source_hash=content_hash(text), source_characters=len(text), covered_characters=len(text),
            chunks=[], science_review=review, reviewed_hash=body_hash(n.body,n.one_sentence,n.recommendation)))
        record["note_contract"] = engine._article_cache_key(n.row)
        analysis = SimpleNamespace(coverage=record)
        md, meta = attach_analysis_metadata(n.rendered_markdown,analysis,None,n.tags,n.body,n.one_sentence,n.recommendation)
        result.append(replace(n, rendered_markdown=md, analysis=analysis, **meta))
    return result


@pytest.mark.parametrize("field,value", [
    ("version","retired"),("relation_status","needs_review"),("issues",["unknown"]),
    ("unselected_claims",1),("checked_claims",0),("locations",[]),("status","conflict"),
    ("locations",[{"start":-1,"end":5,"quote":"abcdef"}]),("fact_gaps",["missing"])
])
def test_manifest_overrules_an_optimistic_label_before_cache_or_model(tmp_path, field, value, monkeypatch):
    import json
    from datetime import date
    from tests.test_report_quality_regressions import engine_for_batch
    from tests.test_reporting import _sample_summary
    engine = engine_for_batch(tmp_path)
    [note] = reviewed_notes(engine,[_sample_summary()])
    assert not pending_review(note,engine)
    path = tmp_path/"data/analysis_manifests"/note.analysis_manifest
    data = json.loads(path.read_text())
    data["science_review"][field] = value
    path.write_text(json.dumps(data))
    monkeypatch.setattr(engine, "_read_json_cache", lambda *a: pytest.fail("inadmissible note reached report cache"))
    with pytest.raises(ValueError):
        engine.analyze_report(date(2026,12,24),[note])


def test_automatic_report_rejects_untracked_or_edited_claims(tmp_path):
    from dataclasses import replace
    from tests.test_report_quality_regressions import engine_for_batch
    from tests.test_reporting import _sample_summary
    engine = engine_for_batch(tmp_path)
    example = _sample_summary()
    [note] = reviewed_notes(engine,[example])
    assert pending_review(example, engine)
    assert pending_review(replace(note, recommendation="未获核验的推荐"),engine)
    assert pending_review(replace(note, body="另一篇论文。"),engine)
    assert pending_review(replace(note, rendered_markdown=note.rendered_markdown.replace(note.one_sentence, "未获核验的结论")),engine)


def test_article_cache_stays_pending_and_edited_payload_is_rejected(tmp_path,monkeypatch):
    from tests.test_report_quality_regressions import engine_for_batch
    from tests.test_reporting import _sample_summary
    from sciencemonitor.run_events import RunEvents,finish_summary
    from unittest.mock import Mock
    import json
    engine=engine_for_batch(tmp_path)
    row=_sample_summary().row
    payload=dict(body="本文研究电离层的变化。",one_sentence="研究电离层的变化。",supplement="仅有摘要",
                 recommendation="后续仍需验证。",chinese_title="电离层变化",tags=[],evidence_quotes=[row['abstract']])
    def generate(prompt,schema,*args,**kwargs):
        return dict(payload) if schema["name"]=="article_analysis" else {}
    calls=Mock(side_effect=generate)
    monkeypatch.setattr(engine,"_run_structured",calls)
    monkeypatch.setattr(engine,"_normalize_tags",lambda tags:tags)
    first=engine.analyze_article(row,0)
    assert first.coverage["science_review"]["status"]=="needs_review"
    calls.reset_mock()
    events=[]
    with RunEvents(tmp_path, callback=events.append,total=1) as run:
        run.paper_id=row['doi']
        hot=engine.analyze_article(row,0)
        assert hot.coverage["science_review"]["status"]=="needs_review" and not calls.called
        note=SimpleNamespace(tags=[],source_status="abstract",analysis=hot,analysis_coverage="complete",
                             science_status="needs_review",analysis_manifest="")
        finish_summary(row,"updated",note,engine=engine)
        assert run.actions["article_cache_hits"] == 1
        assert events[-1]["quote_location_count"]==events[-1]["review_pending_count"]==1
        assert events[-1]["summarized_count"]==0
    [cached]=(engine.cache_root/'articles').glob('*.json')
    data=json.loads(cached.read_text())
    data['recommendation']="主张已被替换。"
    cached.write_text(json.dumps(data))
    assert engine.analyze_article(row,0).recommendation == payload['recommendation']
    assert calls.called


def test_final_text_cannot_certify_itself_after_render_changes(tmp_path):
    from dataclasses import replace
    from tests.test_report_quality_regressions import engine_for_batch
    from tests.test_reporting import _sample_summary
    from sciencemonitor.summary_coverage import attach_analysis_metadata
    from sciencemonitor.article_summary_text import sanitize_generation_text
    engine = engine_for_batch(tmp_path)
    original = '仅当 x < 3 且 y > 5 时模型收敛。'
    [note] = reviewed_notes(engine,[replace(_sample_summary(), body=original)])
    damaged = '仅当 x 5 时模型收敛。'
    text, _ = attach_analysis_metadata("",note.analysis,None,note.tags,damaged,note.one_sentence,note.recommendation)
    assert pending_review(replace(note, body=damaged, rendered_markdown=text),engine)
    assert sanitize_generation_text(original) == original
    assert sanitize_generation_text('<b>条件</b> x<3 且 y>5')=='条件 x<3 且 y>5'


def test_quote_crossing_into_reference_only_interval_cannot_certify_a_note(tmp_path):
    from tests.test_report_quality_regressions import engine_for_batch
    from tests.test_reporting import _sample_summary
    from sciencemonitor.summary_coverage import reviewed_article
    from sciencemonitor.source_sections import RULE_VERSION
    from sciencemonitor.analysis_capacity import valid_chunk_coverage
    engine = engine_for_batch(tmp_path)
    [note] = reviewed_notes(engine,[_sample_summary()])
    record = note.analysis.coverage
    record['strategy']='chunked'
    chunk=dict(status="completed", section_rule=RULE_VERSION, section_hash="synthetic")
    record['chunks']=[dict(chunk,start=0,end=14,evidence_status="scientific_evidence",material_type="scientific_or_unknown"),
                      dict(chunk,start=14,end=record["source_characters"],evidence_status="references_only",material_type="references")]
    assert valid_chunk_coverage(record)
    assert not reviewed_article(record)


@pytest.mark.parametrize("field,value", [
    ("evidence_status", []), ("start", False), ("end", 12.0),
])
def test_corrupt_chunk_cannot_disrupt_or_certify_report(field, value):
    from sciencemonitor.analysis_capacity import valid_chunk_coverage, VERSION
    from sciencemonitor.source_sections import RULE_VERSION
    chunk = dict(status="completed", section_rule=RULE_VERSION, section_hash="abc",
                 evidence_status="scientific_evidence", start=0, end=12)
    chunk[field] = value
    assert not valid_chunk_coverage(dict(version=VERSION, chunks=[chunk],
                                         covered_characters=12, source_characters=12))


@pytest.mark.parametrize("field,value", [
    ("unselected_claims",False), ("checked_claims",True), ("checked_claims",1.0),
])
def test_claim_counts_require_actual_numbers(tmp_path, field, value):
    from tests.test_report_quality_regressions import engine_for_batch
    from tests.test_reporting import _sample_summary
    from sciencemonitor.summary_coverage import reviewed_article
    [note] = reviewed_notes(engine_for_batch(tmp_path), [_sample_summary()])
    record = note.analysis.coverage
    record["science_review"][field] = value
    assert not reviewed_article(record)
