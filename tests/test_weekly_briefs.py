"""Weekly summaries must remain readable after rendering, reuse and review."""
from dataclasses import replace
from datetime import date
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from sciencemonitor.config import UserPreferenceProfile
from sciencemonitor.config_ui_markdown import render_obsidian_markdown
from sciencemonitor.llm import ReportAnalysis
from sciencemonitor.report_evidence import digest, paper_identity, report_summary_link
from sciencemonitor.reporting import build_report
from sciencemonitor.reporting_template import audit_report_markdown, validate_report_markdown
from tests.test_report_evidence import materials
from tests.test_reporting import _write_minimal_report_project


DAY = date(2026, 12, 24)
BODY = ("「科学问题」磁暴期间热层密度如何变化。「数据」使用卫星加速度计数据。"
        "「方法」对比扰动期与平静期的轨道观测。「结果」扰动期间密度增加 12%。"
        "「结论」这次事件中热层对扰动有明显响应。")


@pytest.fixture
def project(tmp_path, monkeypatch):
    _write_minimal_report_project(tmp_path)
    monkeypatch.setattr("sciencemonitor.reporting.build_tag_wordcloud_block", lambda *args: "词云")
    return tmp_path


def test_journal_briefs_appear_once_with_material_links_and_missing_details(project):
    full, abstract, old = materials()[:3]
    full = replace(full, body=BODY, source_status="full_text", chinese_title="热层响应",
                   science_status="quotes_located", analysis_coverage="complete")
    abstract = replace(abstract, body=BODY.replace("使用卫星加速度计数据", "摘要未说明具体数据来源"),
                       source_status="abstract", science_status="quotes_located", analysis_coverage="complete",
                       chinese_title="密度比较")
    md, stats = build_report(DAY, [full, full, abstract, old], root=project, require_analysis=False)
    assert stats["summarized_count"] == 3
    assert not audit_report_markdown(md) and not validate_report_markdown(md)
    journal = md.split("## 各期刊主题汇总", 1)[1].split("## 其他", 1)[0]
    assert "逐篇速览" in journal and "### Journal of Geophysical Research: Space Physics" in journal
    for note, kind in ((full, "全文"), (abstract, "仅摘要")):
        assert journal.count(report_summary_link(note)) == 1
        assert f"{report_summary_link(note)} · {kind}" in journal
    assert "摘要未说明具体数据来源" in journal and old.one_sentence in journal
    lines = [line.strip() for line in journal.splitlines() if line.strip().startswith("- **")]
    assert [line.split("**")[1] for line in lines] == ["科学问题", "数据", "方法", "结果", "结论"] * 2
    html = render_obsidian_markdown(journal)
    assert html.count("<strong>科学问题</strong>") == 2
    assert "密度增加 12%" in html


@pytest.mark.parametrize("from_model", [True, False])
def test_full_brief_is_not_repeated_as_a_compact_conclusion(project, from_model):
    note = replace(materials()[0], body=BODY, one_sentence="", recommendation="",
                   source_status="full_text", science_status="quotes_located", analysis_coverage="complete")
    engine = None
    if from_model:
        ref = dict(paper_id=paper_identity(note)[0], fragment_id="body:" + digest(BODY))
        answer = ReportAnalysis(evidence_sections={"overview": [dict(text=BODY, evidence=[ref])]})
        engine = SimpleNamespace(user_preferences=UserPreferenceProfile(), analyze_report=Mock(return_value=answer))
    md, _ = build_report(DAY, [note], root=project, analysis_engine=engine, require_analysis=False)
    assert md.count("磁暴期间热层密度如何变化") == 1
    assert "「科学问题」" not in md


def test_short_verified_conclusion_is_useful_in_a_recommendation(project):
    conclusion = "这次事件中热层对扰动有明显响应。"
    note = replace(materials()[0], body=BODY, one_sentence="扰动期间密度增加 12%。", recommendation=conclusion,
                   source_status="full_text", science_status="quotes_located", analysis_coverage="complete")
    md, _ = build_report(DAY, [note], root=project, require_analysis=False)
    selected = md.split("### 推荐论文", 1)[1].split("## 主题推荐", 1)[0]
    assert conclusion in selected and "查看论文笔记中的具体推荐依据" not in selected


def test_partial_brief_names_only_the_missing_evidence_not_the_claim(project):
    review = dict(status="needs_review", brief="test", fields={"科学问题": {}, "数据": {}, "方法": {}},
                  issues=["现有原文不足以概括研究问题与主要结果"])
    pending = replace(materials()[0], body=BODY, science_status="needs_review", analysis_coverage="complete",
                      source_status="abstract", analysis=SimpleNamespace(coverage=dict(science_review=review)))
    md, _ = build_report(DAY, [pending], root=project)
    item = md.split("### 已生成，待复核", 1)[1].split("### 未完成", 1)[0]
    assert "结果" in item and "科学问题" not in item
    assert "密度增加 12%" not in md and "复核原因不可用" not in item


def test_pending_claims_and_internal_diagnostics_stay_out_of_the_report(project):
    issues = [
        "对象、口径或应用边界待核（C3 摘录待核、C4 摘录待核、C5 数值或单位需核对、C2 换序核查不一致）",
        "正文逐项核查待复核（F7 材料不足、Q11 编号待核）",
        "候选事实未在单句完整定位，复核其必要性及条件（F3、F4）",
        "删掉本地文件", "[[假链接]]", "https://invalid.test", None,
    ]
    review = dict(status="needs_review", issues=issues)
    pending = replace(materials()[0], body=BODY, science_status="needs_review", analysis_coverage="complete",
                      source_status="full_text", analysis=SimpleNamespace(coverage=dict(science_review=review)))
    md, stats = build_report(DAY, [pending], root=project)
    assert stats["review_pending_count"] == 1 and not stats["summarized_count"]
    assert "逐篇速览" not in md and "磁暴期间热层密度如何变化" not in md
    item = md.split("### 已生成，待复核", 1)[1].split("### 未完成", 1)[0]
    assert report_summary_link(pending) in item and "全文" in item
    assert "数值或单位" in item and "原文" in item
    assert not any(word in item for word in (
        "换序", "摘录待核", "单句完整定位", "编号待核", "C3", "F7", "Q11", "F3",
        "删掉本地文件", "假链接", "invalid.test",
    ))
    assert review["issues"] == issues and "C3 摘录待核" in issues[0]


def test_very_short_supported_result_does_not_repeat_the_entire_brief(project):
    from sciencemonitor.reporting import build_report_recommendation_reason
    from sciencemonitor.report_quality import usable_conclusion
    sentence = "高纬峰值为5 nT。"
    note = replace(materials()[0], body=BODY.replace("扰动期间密度增加 12%。", sentence),
                   one_sentence=sentence, recommendation=sentence,
                   source_status="full_text", science_status="quotes_located", analysis_coverage="complete")
    assert usable_conclusion(note) == sentence
    assert build_report_recommendation_reason(note) == sentence


def test_note_preview_hides_machine_records_in_minimal_renderer(monkeypatch):
    monkeypatch.setattr("sciencemonitor.config_ui_markdown._markdown_lib", None)
    text = ("<!-- sciencemonitor-identity:fp:" + "e" * 64 + " -->\n" + BODY
            + '\n<!-- sciencemonitor-analysis:{"analysis_manifest":"private.json"} -->'
            + '\n<!-- sciencemonitor-summary:{"one_sentence":"internal"} -->\n')
    html = render_obsidian_markdown(text)
    assert "磁暴期间" in html
    assert not any(word in html for word in ("sciencemonitor-", "private.json", "internal"))
