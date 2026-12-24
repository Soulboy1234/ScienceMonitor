"""A reviewed title belongs to the reading, not its historical filename."""
import json
from pathlib import Path

import pytest

from sciencemonitor import article_summaries as summaries
from sciencemonitor.article_fetch import SummarySourceMaterial
from sciencemonitor.article_summary_markdown import extract_summary_body
from sciencemonitor.report_evidence import report_summary_link
from sciencemonitor.summary_coverage import FIELDS, MARKER, body_hash, pending_review
from tests.test_brief_abstract_fallback import TEMPLATE, paper
from tests.test_scientific_brief import SOURCE, local


@pytest.fixture
def reading(paper, monkeypatch):
    generate, engine, row, skipped, calls = paper
    monkeypatch.setenv("SCIENCEMONITOR_OUTPUT_ROOT", str(engine.root / "out"))
    material = SummarySourceMaterial(scientific_text=SOURCE, summary_text=SOURCE, source_kind="provided_pdf")
    monkeypatch.setattr(summaries, "resolve_summary_source_material", lambda **kw: material)
    return generate, engine, row, calls


@pytest.mark.parametrize("filename", ["原有笔记名", "A 2026 - SW - 日全食旧译名"])
def test_reuse_reads_checked_translation_before_scientific_checks(reading, filename, monkeypatch):
    generate, engine, row, calls = reading
    row["title"] = "Storm response during an annular solar eclipse"
    [first] = generate()
    path = first.output_path.rename(first.output_path.with_name(filename + ".md"))
    text = path.read_text().replace("- 「好句子」", "- 「好句子」\n\t1. 我的摘记") + "\n保留这条批注\n"
    path.write_text(text)
    correct = "日环食期间的磁暴响应"
    ask = engine._run_structured

    def revise(prompt, schema, name, **kw):
        if schema["name"] == "brief_title_review":
            return dict(faithful=False, title=correct)
        if schema["name"] == "brief_title_check":
            return dict(supported=True)
        return ask(prompt, schema, name, **kw)

    monkeypatch.setattr(engine, "_run_structured", revise)
    engine.force_reanalysis = True
    [fresh] = generate(reuse_existing_summaries=False)
    engine.force_reanalysis = False
    assert fresh.output_path == path and fresh.chinese_title == correct
    published = path.read_bytes()
    assert "保留这条批注" in published.decode() and "我的摘记" in published.decode()
    calls.clear()
    monkeypatch.setattr(engine, "analyze_article", lambda *a, **kw: pytest.fail("unnecessary analysis"))
    [hot] = generate()
    assert not calls and hot.output_path == path and path.read_bytes() == published
    assert hot.chinese_title == fresh.chinese_title and hot.note_title == fresh.note_title
    assert report_summary_link(hot) == report_summary_link(fresh)
    assert not pending_review(hot, engine)


@pytest.mark.parametrize("changed", ["title", "identity", "route", "body", "incomplete"])
def test_unbound_title_never_replaces_existing_label(reading, changed):
    generate, engine, row, calls = reading
    [note] = generate()
    path = note.output_path.rename(note.output_path.with_name("A 2026 - SW - 旧译名.md"))
    manifest = Path(note.analysis.coverage["manifest_path"])
    record = json.loads(manifest.read_text())
    if changed == "title":
        record["science_review"].setdefault("title_review", {})["title"] = "未经核实的新译名"
    elif changed == "identity":
        record["paper_id"] = "10.1000/different"
    elif changed == "route":
        record["model_route"] = "other"
    elif changed == "incomplete":
        path.write_text(path.read_text().replace('"analysis_coverage": "complete"', '"analysis_coverage": "incomplete"'))
    else:
        path.write_text(path.read_text().replace("「数据」", "「数据」改动"))
    manifest.write_text(json.dumps(record))
    original = path.read_bytes()
    loaded = summaries.load_existing_summary_result(
        {row["doi"]: path}, row, TEMPLATE.read_text(), engine.root, persist_repairs=False)
    assert loaded.chinese_title == "旧译名" and original == path.read_bytes()


def reject_field(engine, monkeypatch, label):
    engine.force_reanalysis = True
    ask = engine._run_structured

    def reject(prompt, schema, name, **kw):
        answer = ask(prompt, schema, name, **kw)
        if schema["name"] == "brief_check" and label in answer:
            answer[label] = False
        return answer

    monkeypatch.setattr(engine, "_run_structured", reject)


@pytest.mark.parametrize("field", ["方法", "结果", "repair_error", "unfinished", "lost_manifest"])
def test_incomplete_refresh_preserves_published_note_and_manifest(reading, field, monkeypatch):
    generate, engine, row, calls = reading
    [old] = generate()
    original = old.output_path.read_bytes() + "\n人工批注\n".encode()
    old.output_path.write_bytes(original)
    manifest = Path(old.analysis.coverage["manifest_path"])
    prior = manifest.read_bytes()
    if field in ("repair_error", "unfinished", "lost_manifest"):
        analyze = engine.analyze_article

        def unfinished(*a, **kw):
            analysis = analyze(*a, **kw)
            if field == "repair_error":
                analysis.coverage["science_review"]["repair_error"] = "AnalysisProviderTimeout"
            elif field == "unfinished":
                analysis.coverage["science_review"].pop("reread")
            else:
                analysis.coverage["manifest_path"] = str(manifest.with_name("missing.json"))
            return analysis

        monkeypatch.setattr(engine, "analyze_article", unfinished)
    else:
        reject_field(engine, monkeypatch, field)
    monkeypatch.setattr(summaries, "save_note", lambda *a, **kw: pytest.fail("unsafe replacement"))
    [saved] = generate(reuse_existing_summaries=False)
    assert saved.output_path.read_bytes() == original
    assert manifest.read_bytes() == prior and saved.body == old.body and not pending_review(saved, engine)


def test_old_brief_survives_partial_upgrade_without_joining_synthesis(reading, monkeypatch):
    generate, engine, row, calls = reading
    [old] = generate()
    before = old.output_path.read_bytes()
    monkeypatch.setattr("sciencemonitor.scientific_brief.SIGNATURE", "next-revision")
    reject_field(engine, monkeypatch, "方法")
    [fallback] = generate()
    assert pending_review(fallback, engine)
    assert old.output_path.read_bytes() == before


def test_refresh_cannot_trade_existing_data_for_a_new_method(reading, monkeypatch):
    generate, engine, row, calls = reading
    with monkeypatch.context() as patch:
        reject_field(engine, patch, "方法")
        [old] = generate()
    assert set(old.analysis.coverage["science_review"]["fields"]) == {"科学问题", "数据", "结果", "结论"}
    before = old.output_path.read_bytes()
    reject_field(engine, monkeypatch, "数据")
    [fallback] = generate(reuse_existing_summaries=False)
    assert fallback.body == old.body and old.output_path.read_bytes() == before


def test_new_note_can_publish_supported_subset(reading, monkeypatch):
    generate, engine, row, calls = reading
    reject_field(engine, monkeypatch, "方法")
    [note] = generate()
    assert note.output_path.exists() and "方法" not in note.analysis.coverage["science_review"]["fields"]
    assert "现有材料未能明确这一项" in note.body


@pytest.mark.parametrize("edit", ["inline", "removed_label", "continuation"])
@pytest.mark.parametrize("reuse", [True, False])
def test_editing_published_body_protects_note_from_refresh(reading, edit, reuse, monkeypatch):
    generate, engine, row, calls = reading
    [note] = generate()
    text = note.output_path.read_text()
    if edit == "inline":
        text = text.replace("「数据」", "「数据」根据个人笔记，")
    elif edit == "removed_label":
        text = text.replace("「数据」", "我重新核对后认为，")
    else:
        text = text.replace("- 「补充信息」", "\t我对结果的理解。\n- 「补充信息」")
    original = text.replace("\n", "\r\n").encode()
    note.output_path.write_bytes(original)
    monkeypatch.setattr(engine, "analyze_article", lambda *a, **kw: pytest.fail("manual edit must be detected first"))
    [saved] = generate(reuse_existing_summaries=reuse)
    assert saved.output_path.read_bytes() == original and pending_review(saved, engine)


@pytest.mark.parametrize("extra", ["", "- 「补充信息」\n- 「文中引用」\n----\n记录时间戳: 2025-01-01\n"])
def test_force_refresh_preserves_handwritten_note_without_machine_boundaries(reading, extra, monkeypatch):
    generate, engine, row, calls = reading
    [note] = generate()
    original = ("- [DOI](https://doi.org/10.1000/brief)\n- 我的手写笔记。\n" + extra).encode()
    note.output_path.write_bytes(original)
    monkeypatch.setattr(engine, "analyze_article", lambda *a, **kw: pytest.fail("manual note must be detected first"))
    results = generate(reuse_existing_summaries=False)
    assert note.output_path.read_bytes() == original and all(pending_review(s, engine) for s in results)


@pytest.mark.parametrize("version", ["unmarked", "body_only", "earlier_brief"])
def test_untouched_legacy_body_still_upgrades_and_retains_annotations(reading, version, monkeypatch):
    generate, engine, row, calls = reading
    [note] = generate()
    text = note.output_path.read_text()
    if version == "unmarked":
        text = FIELDS.sub("", MARKER.sub("", text)).replace(note.body, "旧版纯文本。")
    elif version == "body_only":
        text = text.replace(note.body, "旧版纯文本。").replace(note.analysis.coverage["reviewed_hash"], body_hash("旧版纯文本。"))
    else:
        monkeypatch.setattr("sciencemonitor.scientific_brief.SIGNATURE", "after-upgrade")
    note.output_path.write_text(text.replace("- 「好句子」", "- 「好句子」\n\t1. 题目：我的备注"))
    [upgraded] = generate()
    assert upgraded.analysis and not pending_review(upgraded, engine)
    assert "我的备注" in upgraded.output_path.read_text()
    assert extract_summary_body(upgraded.output_path.read_text()) == upgraded.body


def test_annotation_does_not_switch_to_legacy_parser(reading, monkeypatch):
    generate, engine, row, calls = reading
    [note] = generate()
    text = note.output_path.read_text() + "\n题目：我的批注\n- 正文内容\n1. 个人摘记\n"
    note.output_path.write_text(text)
    monkeypatch.setattr(engine, "analyze_article", lambda *a, **kw: pytest.fail("unnecessary analysis"))
    [hot] = generate()
    assert hot.body == note.body and hot.output_path.read_text() == text
    assert extract_summary_body("题目：旧标题\n- 正文内容\n1. 旧正文") == "旧正文"
