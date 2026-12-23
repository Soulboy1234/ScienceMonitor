import json
from dataclasses import replace
from datetime import date

from sciencemonitor.pipeline import UpdateResult
from sciencemonitor.reporting import build_report
from tests.test_report_evidence import materials


def test_pending_is_linked_but_not_synthesized(tmp_path, monkeypatch):
    import sciencemonitor.reporting as reporting
    template_dir = reporting.templates_root()
    monkeypatch.setattr(reporting, "templates_root", lambda project: template_dir)
    pending, usable = materials()[:2]
    pending = replace(pending, science_status="needs_review", analysis_coverage="complete",
                      analysis_manifest="review.json", body="待核断言不应展示", one_sentence="待核断言不应展示",
                      tags=["信息来源/仅摘要", "对象/极区/极光"], chinese_title="示例极光论文")
    folder = tmp_path / "data/analysis_manifests"
    folder.mkdir(parents=True)
    manifest = dict(paper_id=pending.row["doi"], analysis_coverage="complete",
                    science_review=dict(status="needs_review", issues=["摘录不匹配"]))
    (folder / "review.json").write_text(json.dumps(manifest))
    seen = []
    def collect(day, window, notes, root, staged):
        seen.extend(notes)
        return "示例词云"
    monkeypatch.setattr(reporting, "build_tag_wordcloud_block", collect)
    md, stats = build_report(date.today(), [pending, pending, usable], root=tmp_path, require_analysis=False)
    assert stats["generated_count"] == 2 and stats["paper_count"] == 2
    assert stats["skipped_summary_count"] == 0 and stats["review_pending_count"] == 1
    assert stats["summarized_count"] == 1 and seen == [pending, usable]
    before, after = md.split("### 已生成，待复核")
    assert "示例极光论文" not in before and "待核断言不应展示" not in md
    assert "示例极光论文" in after and "摘录不匹配" in after and "仅摘要" in after
    manifest["paper_id"] = "10.1000/other"
    (folder / "review.json").write_text(json.dumps(manifest))
    md, stats = build_report(date.today(), [pending], root=tmp_path)
    assert "摘录不匹配" not in md and "复核原因不可用" in md and "暂无可参与综合" in md


def test_source_reasons_and_cap_are_not_stale():
    update = UpdateResult(40, 1, date.today(), 1, ["empty: error"], ("core",),
        source_details=[dict(source_id="core", journal="示例期刊", limit=40, received=40, parsed=39,
                             retained=2, unique=1, capped=True, error=""),
                        dict(source_id="empty", journal="另一份期刊", limit=40, error="抓取超时")])
    md, stats = build_report(date.today(), [], update_result=update)
    assert "示例期刊" in md and "40" in md and "另一份期刊" in md and "抓取超时" in md
    md, stats = build_report(date.today(), [], browser_results={})
    assert "另一份期刊" not in md and "本轮未执行抓取" in md



def test_download_is_not_proof_of_complete_analysis(tmp_path, monkeypatch):
    import sciencemonitor.reporting as reporting
    folder = reporting.templates_root()
    monkeypatch.setattr(reporting, "templates_root", lambda project: folder)
    note = replace(materials()[0], source_status="abstract", analysis_coverage="complete", science_status="needs_review",
                   tags=["信息来源/仅摘要"])
    results = {note.row["doi"].lower(): dict(reason="available", downloaded=True, host="test.example")}
    md, stats = build_report(date.today(), [note], root=tmp_path, browser_results=results)
    assert stats["browser_counts"] == dict(downloaded=1, verified=1, complete=0)
    assert "全文分析未完成，保留原摘要笔记" in md and "暂无可参与综合" in md


def test_wordcloud_has_room_for_every_label():
    from sciencemonitor.reporting import layout_report_wordcloud_items
    items = [("tag_" + str(i), i % 5 + 1, str(i)) for i in range(160)]
    placements, height = layout_report_wordcloud_items(items, width=1000)
    assert len(placements) == len(items)
    for label, count, font, x, y in placements:
        left, top, right, bottom = font.getbbox(label)
        assert 0 <= x + left < x + right < 1000 and 96 < y + top < y + bottom < height


def test_request_counts_and_affected_papers_are_separate(tmp_path):
    from urllib.error import HTTPError
    import pytest
    from sciencemonitor.run_events import RunEvents
    from sciencemonitor.source_backoff import SourcePolicy

    def denied():
        raise HTTPError("https://example.org", 403, "", {}, None)

    with RunEvents(tmp_path) as run:
        run.paper_id = "one"
        policy = SourcePolicy()
        for path in ("first", "second"):
            with pytest.raises(HTTPError):
                policy.request("https://example.org/" + path, denied)
        stats = run.snapshot()
    assert stats["affected_by_host"] == {"example.org": 1}
    assert stats["source_failures_by_host"]["example.org"]["access_denied"] == 2
