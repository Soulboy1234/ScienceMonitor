"""Weekly report coverage, evidence limits and retry behaviour."""
from dataclasses import replace
from datetime import date
import json
from types import SimpleNamespace
from unittest.mock import Mock, patch

import pytest
from tests.test_weekly_admission import reviewed_notes

from sciencemonitor.config import UserPreferenceProfile
from sciencemonitor.llm_contracts import build_report_prompt, build_report_schema
from sciencemonitor.reporting import build_report
from sciencemonitor.run_events import RunEvents
from sciencemonitor.task_model import route_key
from sciencemonitor.reporting_template import audit_report_markdown, validate_report_markdown
from tests.test_report_evidence import materials, claim_for
from tests.test_report_quality_regressions import engine_for_batch
from tests.test_reporting import _write_minimal_report_project


DAY = date(2026, 12, 24)


@pytest.fixture
def project(tmp_path, monkeypatch):
    _write_minimal_report_project(tmp_path)
    monkeypatch.setattr("sciencemonitor.reporting.build_tag_wordcloud_block", lambda *args: "词云")
    return tmp_path


def reviewed(note, status="needs_review"):
    review = dict(status=status, issues=[] if status == "quotes_located" else ["核对限定条件"],
                  locations=[dict(start=1, end=15, quote="A test phrase.")])
    return replace(note, science_status=status, source_status="abstract", analysis_coverage="complete",
                   analysis=SimpleNamespace(coverage=dict(science_review=review)))


@pytest.mark.parametrize("count", [0, 1, 2])
def test_empty_or_pending_only_does_not_start_synthesis_or_claim_absence(project, count):
    notes = [reviewed(n) for n in materials()[:count]]
    engine = SimpleNamespace(user_preferences=UserPreferenceProfile(), analyze_report=Mock())
    events = []
    with RunEvents(project, callback=events.append) as run:
        run.replace_work("report", dict(report_synthesis=1, index_sync=1))
        md, stats = build_report(DAY, notes, root=project, analysis_engine=engine)
        assert not run.actions["report_synthesis"]
        assert not run.remaining["report_synthesis"] and run.remaining["index_sync"] == 1
    assert [(e["status"], e["reason_code"]) for e in events if e["operation"] == "report_synthesis"] == [
        ("skipped", "no_eligible_summaries")]
    engine.analyze_report.assert_not_called()
    assert not validate_report_markdown(md) and not audit_report_markdown(md)
    assert stats["review_pending_count"] == stats["quote_location_count"] == count
    assert not stats["summarized_count"] and "暂无可参与综合" in md
    assert not any(t in md for t in ("无共同主题", "暂无期刊", "本周与当前研究主线", "本周暂未看到", "暂无明显方向"))
    if notes:
        assert "已生成，待复核" in md and "核对限定条件" in md
        assert notes[0].one_sentence not in md


@pytest.mark.parametrize(("usable", "total"), [(1, 1), (1, 3), (2, 4)])
def test_limited_sections_count_only_eligible_notes_and_separate_quote_locations(project, usable, total):
    notes = [reviewed(n, "quotes_located" if i < usable else "needs_review")
             for i, n in enumerate(materials()[:total])]
    md, stats = build_report(DAY, notes, root=project, require_analysis=False)
    assert stats["quote_location_count"] == total
    assert stats["summarized_count"] == usable
    assert f"纳入综合 {usable}/{total} 篇" in md
    assert f"至少一处原文引文定位记录的笔记 {total} 篇" in md
    assert not any(t in md for t in ("无共同主题", "本周与当前研究主线", "本周暂未看到", "重点集中于"))
    if usable == 1:
        assert "无法判断共同主题" in md
    if usable < total:
        assert f"纳入综合的文章数：{usable}" in md
        assert notes[-1].one_sentence not in md


@pytest.mark.parametrize("different_doi", [True, False])
def test_manifest_needs_matching_identity_and_well_formed_locations(project, different_doi):
    note = replace(reviewed(materials()[0]), analysis=None, analysis_manifest="detail.json")
    path = project / "data/analysis_manifests/detail.json"
    path.parent.mkdir(parents=True)
    review = dict(status="needs_review", locations=[dict(start=0, end=8, quote="mismatch" if different_doi else "")])
    path.write_text(json.dumps(dict(paper_id="other" if different_doi else note.row["doi"], science_review=review)))
    _, stats = build_report(DAY, [note], root=project)
    assert stats["quote_location_count"] == 0


def test_no_topics_and_exact_journal_keys_are_explicit():
    notes = materials()[:1]
    schema = build_report_schema(notes)
    props = schema["schema"]["properties"]
    prompt = build_report_prompt(DAY, notes, UserPreferenceProfile())
    assert props["topic_insights"]["maxItems"] == 0 and "topic_insights 必须为 []" in prompt
    assert "journal:JGR.SP" in props["evidence_sections"]["items"]["properties"]["section"]["enum"]
    assert "期刊栏目" in prompt and "journal:JGR.SP" in prompt


@pytest.mark.parametrize("domain", ["batch_diagnostics", "reference_validation", "evidence_validation"])
def test_cached_fallback_always_retries_and_fresh_fallback_never_becomes_a_hit(tmp_path, domain):
    engine = engine_for_batch(tmp_path)
    notes = reviewed_notes(engine, materials()[:1])
    good = dict(topic_insights=[], evidence_sections=[dict(section="overview", claims=[claim_for(notes[0])])])
    issues = [dict(fallback=True)]
    bad = {**good, domain: issues if domain == "batch_diagnostics" else dict(issues=issues)}
    with patch.object(engine, "_read_json_cache", return_value=bad), \
         patch.object(engine, "_run_structured", side_effect=[bad, good]) as generate, \
         patch.object(engine, "_write_json_cache") as write:
        answer = engine.analyze_report(DAY, notes)
        assert answer.batch_diagnostics == issues
        write.assert_not_called()
        answer = engine.analyze_report(DAY, notes)
        assert answer.evidence_sections and not answer.batch_diagnostics
        assert generate.call_count == 2
        write.assert_called_once()


def test_invalid_journal_is_rejected_but_valid_section_survives(tmp_path):
    engine = engine_for_batch(tmp_path)
    notes = reviewed_notes(engine, materials()[:1])
    bad = dict(topic_insights=[], evidence_sections=[
        dict(section="overview", claims=[claim_for(notes[0])]),
        dict(section="journal:foreign", claims=[claim_for(notes[0])]),
    ])
    with patch.object(engine, "_run_structured", return_value=bad), patch.object(engine, "_write_json_cache") as write:
        result = engine.analyze_report(DAY, notes)
    assert set(result.evidence_sections) == {"overview"}
    assert result.batch_diagnostics[0]["fallback"]
    write.assert_not_called()


def test_ollama_report_uses_schema_but_still_rejects_foreign_sections(tmp_path):
    engine = engine_for_batch(tmp_path)
    notes = reviewed_notes(engine, materials()[:1])
    raw = dict(overview_bullets=[], daily_suggestions=[], preference_overview="", work_implication="",
               preference_paper_indices=[], work_implication_paper_indices=[], topic_insights=[], journal_insights=[],
               evidence_sections=[dict(section="journal:foreign", claims=[claim_for(notes[0])])])
    with patch("sciencemonitor.llm_api_support.local_chat",
               return_value={"message": {"content": json.dumps(raw)}}) as chat:
        result = engine.analyze_report(DAY, notes)
    sent = chat.call_args.args[1]
    assert sent["format"] == build_report_schema(notes)["schema"]
    assert '"topic_insights": []' in sent["messages"][1]["content"]
    assert not result.evidence_sections and result.batch_diagnostics[0]["fallback"]


def test_direct_report_call_cannot_include_pending_note(tmp_path):
    engine = engine_for_batch(tmp_path)
    with patch.object(engine, "_read_json_cache") as read, patch.object(engine, "_run_structured") as generate:
        with pytest.raises(ValueError):
            engine.analyze_report(DAY, [replace(reviewed(materials()[0]), model_route=route_key(engine))])
    read.assert_not_called()
    generate.assert_not_called()


@pytest.mark.parametrize("bad", [
    dict(evidence_sections=None), dict(evidence_sections=[], batch_diagnostics=None),
    dict(evidence_sections=[], reference_validation=dict(issues=["malformed"])),
    dict(evidence_sections=[], evidence_validation=dict(issues=None)),
])
def test_malformed_cache_is_discarded_before_retry(tmp_path, bad):
    engine = engine_for_batch(tmp_path)
    clean = dict(topic_insights=[], evidence_sections=[])
    with patch.object(engine, "_read_json_cache", return_value=bad), \
         patch.object(engine, "_run_structured", return_value=clean) as generate:
        assert not engine.analyze_report(DAY, reviewed_notes(engine, materials()[:1])).batch_diagnostics
        generate.assert_called_once()


def test_report_with_no_recommendations_limits_finding_to_sample(project, monkeypatch):
    monkeypatch.setattr("sciencemonitor.reporting.select_highlights", lambda *a, **kw: [])
    md, _ = build_report(DAY, [reviewed(materials()[0], "quotes_located")], root=project, require_analysis=False)
    assert "本周暂无满足" not in md and "可用总结中暂无满足" in md


def test_each_section_scopes_one_abstract_among_pending_full_texts(project):
    notes=[reviewed(materials()[0],"quotes_located")]
    notes.extend(replace(reviewed(n),source_status="full_text") for n in materials()[1:3])
    md,stats=build_report(DAY, notes, root=project,require_analysis=False)
    assert stats['generated_count']==3
    for heading in ("### 整体观察","### 推荐论文","## 主题推荐","## 各期刊主题汇总"):
        section=md.split(heading+"\n",1)[1].split("\n#",1)[0]
        assert "1/3 篇" in section and "仅摘要 1 篇" in section and "全文 0 篇" in section
