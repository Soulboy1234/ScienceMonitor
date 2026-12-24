from __future__ import annotations

from collections import Counter, defaultdict
from html import escape
from datetime import date, datetime, timedelta
from pathlib import Path
import re

from .output_guard import publish, snapshot
from .article_summary_markdown import build_tag_line
from .article_summary_meta import build_doi_url, display_title, get_override, row_value
from .article_summary_text import article_summary_quality_score, build_apa_citation
from .chatgpt_web_manual import ManualResponsePending
from .config import UserPreferenceProfile, can_delete_output_path, load_master_plan_preferences, project_root, reports_root, templates_root
from .llm import AnalysisEngine, AnalysisQuotaExceeded, ReportAnalysis
from .models import ArticleSummaryResult, SkippedArticleSummary
from .report_evidence import (MAX_BRIEF_CHARS, paper_identity, render_claim_lines, render_legacy_text,
                              conclusion_key, report_summary_link, section_budget, section_text, select_claims)
from .report_review_notes import brief_counts, material_label, material_type, pending_section, result_counts
from .weekly_diagnostics import add_update_diagnostics, browser_lines
from .report_quality import usable_conclusion, unique_summaries, generic_conclusion
from .report_references import explicit_references
from .scientific_brief import read_fields
from .summary_coverage import partition_summaries, pending_review  # Compatibility re-export
from .reporting_support import (ReportThemeBucket, REPORT_TOPIC_LIMIT, collect_report_theme_buckets,
                                display_report_journal_name, display_report_theme, normalize_report_journal_name,
                                theme_tags_for_summary, topic_recommendation_buckets)
from .reporting_template import (
    join_report_lines, LEGACY_NOTE, MATERIAL_NOTE,
    load_report_template,
    render_report_template,
    run_report_review_loop as _run_report_review_loop,
    validate_report_markdown,
)

REPORT_DIRECT_THEME_RULES: dict[str, dict[str, tuple[str, ...] | set[str]]] = {
    "行星际驱动": {"tags": {"对象/行星际环境"}, "phrases": ("行星际驱动", "interplanetary driver", "太阳风驱动")},
    "热层密度": {
        "tags": {"对象/热层/密度"},
        "phrases": ("热层密度", "thermospheric density", "thermospheric mass density", "neutral density"),
        "negative_phrases": ("不是直接研究热层密度", "未直接展开其对热层密度", "未讨论热层密度"),
    },
    "热层风": {
        "tags": {"对象/热层/风场", "对象/热层/风场/垂直风"},
        "phrases": ("热层风", "热层中性风", "thermospheric wind", "neutral wind"),
    },
    "卫星影响": {
        "tags": {"应用/卫星影响"},
        "phrases": ("satellite drag", "orbit decay", "orbital decay", "轨道衰减", "卫星阻力", "卫星运行", "轨道环境"),
        "required_any": ("卫星", "satellite", "轨道", "orbit", "drag"),
    },
    "业务化与预报": {
        "tags": {"应用/预测"},
        "phrases": ("预报", "forecast", "forecasting", "prediction", "nowcast", "业务化", "operational"),
    },
    "应用影响": {"tags": set(), "phrases": ("通信", "导航", "电网", "任务安全", "风险评估", "业务系统")},
}
LOW_QUALITY_TOPIC_PATTERNS = (r"^该文主要涉及", r"建议结合原标题和摘要确认", r"^本主题主要涉及")
LOW_QUALITY_PREFERENCE_PATTERNS = (
    r"如果你在跟踪", r"建议结合原标题和摘要确认", r"值得先看摘要", r"与当前工作相关的内容很多",
    r"assistant to=final", r"codex_output_schema", r"##errmsg##", r"json invalid", r"let'?s fix", r"oops need proper final",
)
REPORT_TERM_NORMALIZATIONS = {
    "thermospheric forcing": "热层外部强迫",
    "热层外部强迫外部驱动": "热层外部强迫",
}
REPORT_WORDCLOUD_FONT_CANDIDATES = (
    "/System/Library/Fonts/STHeiti Light.ttc",
    "/System/Library/Fonts/Hiragino Sans GB.ttc",
    "/Library/Fonts/Arial Unicode.ttf",
    "/System/Library/Fonts/Supplemental/Arial Unicode.ttf",
)
REPORT_WORDCLOUD_COLORS = ("#173F5F", "#20639B", "#12766F", "#8A580D", "#AE4123", "#6E376E")
REPORT_WORDCLOUD_EXCLUDED_PREFIXES = (
    "信息来源/", "方法/", "对象/物理机制", "对象/现象", "对象/空间天气", "对象/评估", "对象/卫星",
)
REPORT_WORDCLOUD_EMBED_RE = re.compile(r"!\[\[research_reports/assets/(?P<name>[^|\]]+ 标签词云\.png)(?:\|[^\]]+)?\]\]")
REPORT_WORDCLOUD_WIDTH = 1400
REPORT_WORDCLOUD_MIN_FONT = 32
REPORT_WORDCLOUD_MAX_FONT = 76


def build_report(
    report_date: date,
    summaries: list[ArticleSummaryResult],
    missing_source_rows: list | None = None,
    skipped_summary_rows: list[SkippedArticleSummary] | None = None,
    window_days: int = 7,
    analysis_engine: AnalysisEngine | None = None,
    root: Path | None = None,
    require_analysis: bool = True, *, changes=None, update_result=None, browser_results=None,
) -> tuple[str, dict]:
    notes = unique_summaries(summaries)
    summaries, pending = partition_summaries(notes, analysis_engine)
    skipped_summary_rows = list(skipped_summary_rows or [])
    project = root or getattr(analysis_engine, "root", None) or project_root()
    template_text = load_report_template(templates_root(project) / "daily_report_template.md")
    preferences = analysis_engine.user_preferences if analysis_engine else load_master_plan_preferences()
    missing_source_rows = missing_source_rows or []
    rows = [item.row for item in notes] + list(missing_source_rows) + [item.row for item in skipped_summary_rows]
    report_analysis = resolve_report_analysis(report_date, summaries, analysis_engine)
    eligible_journals = build_journal_counts([s.row for s in summaries])
    if require_analysis and summaries:
        if analysis_engine is None:
            raise RuntimeError("周报生成已不再支持规则法。请提供可用的 LLM 分析后端。")
        if not analysis_engine.report_enabled():
            raise RuntimeError("当前分析后端不可用，周报生成无法继续。请先在设置里切换到可用的 LLM 后端。")
        if report_analysis is None:
            raise RuntimeError("周报生成需要有效的 LLM 分析结果，但当前未成功返回结果。请检查 provider 配置、模型可用性或额度。")

    journal_counts = build_journal_counts(rows)
    theme_buckets = collect_report_theme_buckets(summaries, min_count=1)
    topic_buckets = topic_recommendation_buckets(summaries)
    highlight_summaries = select_highlights(summaries, preferences=preferences, limit=3)
    # Reserve full five-part briefs for the journal index. Other sections may
    # still cite the independently checked one-sentence finding or the note.
    seen_conclusions = {conclusion_key(paper_identity(s)[0], s.body) for s in summaries if read_fields(s.body)}
    all_source_names = [journal for journal, _ in journal_counts]
    staged = changes if changes is not None else {}
    tag_wordcloud_block = build_tag_wordcloud_block(report_date, window_days, notes, project, staged)

    stats = {
        "report_date": report_date.isoformat(),
        "window_days": window_days,
        "paper_count": len(rows),
        "summarized_count": len(summaries),
        "review_pending_count": len(pending),
        **brief_counts(summaries, project),
        **result_counts(notes, skipped_summary_rows, missing_source_rows, project),
        "wordcloud_note_count": len(notes),
        "wordcloud_tag_count": len(collect_report_tag_frequencies(notes)),
        "browser_results": browser_results or {},
        "missing_source_count": len(missing_source_rows),
        "skipped_summary_count": len(skipped_summary_rows),
        "journal_count": len(journal_counts),
        "theme_count": len(theme_buckets),
        "topic_recommendation_count": min(REPORT_TOPIC_LIMIT, len(topic_buckets)),
        "topic_candidate_count": len(topic_buckets),
        "highlight_count": len(highlight_summaries),
        "report_batch_fallbacks": sum(bool(item.get("fallback")) for item in getattr(report_analysis, "batch_diagnostics", [])),
        "report_selection_limits": sum("limit" in item for item in getattr(report_analysis, "batch_diagnostics", [])),
    }

    report_info_lines = build_report_info_section(
        report_date, window_days, journal_counts, summarized_count=len(summaries),
        review_pending_count=len(pending), missing_source_count=len(missing_source_rows),
        skipped_summary_count=len(skipped_summary_rows),
    )
    scoped = (not summaries or len(summaries) < len(rows) or browser_results is not None or update_result is not None
              or any(n.science_status != "unknown" or n.source_status != "unknown" for n in notes))
    overview_table_lines = build_overview_table_section(theme_buckets, empty=not summaries)
    scope = _synthesis_basis(summaries, len(rows)) if scoped else ""
    objective_overview_lines = build_objective_overview_section(
        summaries, theme_buckets, eligible_journals, report_analysis=report_analysis, seen=seen_conclusions,
        basis=scope)
    preference_overview_lines = build_preference_overview_section(summaries, preferences, report_analysis=report_analysis, scoped=scoped)
    recommended_papers_lines = build_recommended_papers_section(highlight_summaries, seen=seen_conclusions) if summaries else ["- 暂无可供推荐的总结。"]
    recommended_process_lines = build_recommended_processes_section(theme_buckets, report_analysis=report_analysis, scoped=scoped)
    work_implications_lines = build_work_implications_section(
        summaries, preferences, report_analysis=report_analysis, seen=seen_conclusions, scoped=scoped)
    topic_lines = build_topic_recommendations_section(
        topic_buckets, report_analysis=report_analysis, preferences=preferences, seen=seen_conclusions,
        sample_size=len(summaries) if scoped else None)
    journal_roundup_lines = build_journal_roundup_section(
        summaries, eligible_journals, report_analysis=report_analysis, preferences=preferences, scoped=scoped)
    missing_source_lines = format_missing_source_section(missing_source_rows, skipped_summary_rows)
    sources = stats["source_status"]
    if not scoped and sources.get("unknown") == len(rows):
        template_text = template_text.replace(MATERIAL_NOTE, LEGACY_NOTE)
        report_info_lines.insert(2, f"- 可用总结的材料：全文 0 篇，仅摘要 0 篇，其他或未知 {len(notes)} 篇。")
    else:
        report_info_lines.insert(2, _material_counts_line(sources))
    if update_result or browser_results is not None:
        add_update_diagnostics(report_info_lines, stats, update_result)
    if scoped:
        located = stats["quote_location_count"]
        complete = stats["analysis_coverage"].get("complete", 0)
        report_info_lines.insert(3, f"- 已生成 {len(notes)} 篇笔记，其中分析覆盖完整 {complete} 篇，有至少一处原文引文定位记录的笔记 {located} 篇。")
        if rows:
            report_info_lines.insert(4, f"- 纳入综合 {len(summaries)}/{len(rows)} 篇。方向分布、推荐与期刊分析只依据可用总结，词云统计已生成笔记的标签。")
        if summaries:
            for lines in (recommended_papers_lines, topic_lines, journal_roundup_lines):
                lines.insert(0, f"本栏依据窗口内可综合的 {scope}。")
    if failures := stats["report_batch_fallbacks"]:
        report_info_lines.insert(5, f"- 综合时有 {failures} 处证据选取失败或未通过校验，相关内容仅采用可用总结。")
    extra = pending_section(pending, project)
    if browser_results:
        extra.extend(["", *browser_lines(browser_results, notes, stats)])
    if not extra:
        template_text = re.sub(r"{{\s*review_notes_block\s*}}\n*", "", template_text)
    elif not re.search(r"{{\s*review_notes_block\s*}}", template_text):
        heading = "### 未完成或未获取摘要/全文的文献"
        template_text = template_text.replace(heading, "{{review_notes_block}}\n\n" + heading)

    markdown = render_report_template(
        template_text,
        {
            "report_date": report_date.isoformat(),
            "window_days": str(window_days),
            "journals": "、".join(all_source_names) if all_source_names else "暂无",
            "report_info_block": join_report_lines(report_info_lines),
            "tag_wordcloud_block": tag_wordcloud_block,
            "overview_table_block": join_report_lines(overview_table_lines),
            "objective_overview_block": join_report_lines(objective_overview_lines),
            "preference_overview_block": join_report_lines(preference_overview_lines),
            "recommended_papers_block": join_report_lines(recommended_papers_lines),
            "recommended_processes_block": join_report_lines(recommended_process_lines),
            "work_implications_block": join_report_lines(work_implications_lines),
            "theme_recommendations_block": join_report_lines(topic_lines),
            "journal_roundup_block": join_report_lines(journal_roundup_lines),
            "review_notes_block": join_report_lines(extra),
            "missing_sources_block": join_report_lines(missing_source_lines),
            "generated_at": f"{datetime.utcnow().isoformat(timespec='seconds')} UTC",
        },
    )
    markdown, review_issues = _run_report_review_loop(markdown)
    validation_issues = review_issues + validate_report_markdown(markdown)
    if validation_issues:
        raise ValueError("Report output failed template validation: " + "；".join(validation_issues))
    if changes is None and staged:
        publish(project, staged)
    return markdown, stats


def build_tag_wordcloud_block(
    report_date: date,
    window_days: int,
    summaries: list[ArticleSummaryResult],
    project: Path, changes,
) -> str:
    asset_root = reports_root(project) / "assets"
    asset_root.mkdir(parents=True, exist_ok=True)
    asset_name = f"{report_date.isoformat()} 标签词云.png"
    asset_path = asset_root / asset_name
    frequencies = collect_report_tag_frequencies(summaries)
    if not frequencies:
        return "- 本周暂无可视化标签。"
    from tempfile import TemporaryDirectory
    prior = snapshot(asset_path)
    with TemporaryDirectory() as directory:
        target = Path(directory) / asset_name
        render_report_tag_wordcloud(target, frequencies,
            date_range_label=build_report_date_range_label(report_date, window_days),
            seed=report_date.toordinal())
        changes[asset_path] = prior, target.read_bytes()
    return f"![[research_reports/assets/{asset_name}|960]]"


def collect_report_tag_frequencies(summaries: list[ArticleSummaryResult]) -> Counter[str]:
    return Counter(clean for summary in summaries for tag in summary.tags
                   if (clean := str(tag or "").strip()) and should_include_report_wordcloud_tag(clean))


def build_report_wordcloud_display_labels(frequencies: Counter[str]) -> list[tuple[str, int, str]]:
    tags = list(frequencies.keys())
    segments_map = {tag: [segment for segment in tag.split("/") if segment] for tag in tags}
    chosen: dict[str, str] = {}
    for tag in tags:
        segments = segments_map[tag]
        for depth in range(1, len(segments) + 1):
            candidate = "/".join(segments[-depth:])
            if sum(1 for other, other_segments in segments_map.items() if "/".join(other_segments[-depth:]) == candidate) == 1:
                chosen[tag] = candidate
                break
        else:
            chosen[tag] = tag
    return sorted(((display, frequencies[tag], tag) for tag, display in chosen.items()), key=lambda item: (-item[1], item[0], item[2]))


def should_include_report_wordcloud_tag(tag: str) -> bool:
    clean = str(tag or "").strip()
    if not clean:
        return False
    return not any(clean.startswith(prefix) for prefix in REPORT_WORDCLOUD_EXCLUDED_PREFIXES)


def build_report_date_range_label(report_date: date, window_days: int) -> str:
    start_date = report_date - timedelta(days=max(window_days - 1, 0))
    return f"统计范围：{start_date.isoformat()} 至 {report_date.isoformat()}"


def render_report_tag_wordcloud(
    asset_path: Path,
    frequencies: Counter[str],
    *,
    date_range_label: str,
    seed: int,
) -> None:
    from PIL import Image, ImageDraw

    width = REPORT_WORDCLOUD_WIDTH
    items = build_report_wordcloud_display_labels(frequencies)
    placements, height = layout_report_wordcloud_items(items, width=width)
    image = Image.new("RGB", (width, height), "#FBFAF7")
    draw = ImageDraw.Draw(image)
    header_font = load_report_wordcloud_font(28)
    subheader_font = load_report_wordcloud_font(18)
    draw.text((32, 20), "周报标签词云", fill="#173F5F", font=header_font)
    draw.text((32, 58), date_range_label, fill="#56667A", font=subheader_font)
    draw.line((28, 96, width - 28, 96), fill="#D9D6CF", width=2)
    for label, count, font, x, y in placements:
        color = REPORT_WORDCLOUD_COLORS[(len(label) + count) % len(REPORT_WORDCLOUD_COLORS)]
        draw.text((x, y), label, fill=color, font=font)
    image.save(asset_path)


def cleanup_unused_report_tag_wordclouds(project: Path, *, keep_names: set[str] | None = None) -> None:
    asset_root = reports_root(project) / "assets"
    if not asset_root.exists():
        return
    referenced = referenced_report_tag_wordcloud_names(project) | set(keep_names or set())
    for candidate in asset_root.glob("* 标签词云.png"):
        if candidate.name in referenced:
            continue
        if can_delete_output_path(candidate, project):
            candidate.unlink(missing_ok=True)


def referenced_report_tag_wordcloud_names(project: Path) -> set[str]:
    report_root = reports_root(project)
    names: set[str] = set()
    for markdown_path in report_root.glob("*.md"):
        text = markdown_path.read_text(encoding="utf-8")
        for match in REPORT_WORDCLOUD_EMBED_RE.finditer(text):
            names.add(str(match.group("name") or "").strip())
    return names


def load_report_wordcloud_font(size: int):
    from PIL import ImageFont

    for candidate in REPORT_WORDCLOUD_FONT_CANDIDATES:
        path = Path(candidate)
        if path.exists():
            return ImageFont.truetype(str(path), size=size)
    return ImageFont.load_default()


def layout_report_wordcloud_items(items, *, width):
    """Flow labels by measured ink bounds. Size the canvas to include every row."""
    if not items:
        return [], 116
    counts = [count for _, count, _ in items]
    low, high = min(counts), max(counts)
    fonts, rows, row, used = {}, [], [], 0
    gap, available = 30, width - 64
    for label, count, _ in items:
        weight = (count - low) / (high - low) if high != low else 0.5
        size = round(REPORT_WORDCLOUD_MIN_FONT + weight * (REPORT_WORDCLOUD_MAX_FONT - REPORT_WORDCLOUD_MIN_FONT))
        while True:
            if size not in fonts:
                fonts[size] = load_report_wordcloud_font(size)
            font = fonts[size]
            left, top, right, bottom = font.getbbox(label)
            length = right - left
            if length <= available or size == 1:
                break
            size = max(1, int(size * available / length))
        if row and used + gap + length > available:
            rows.append((row, used))
            row, used = [], 0
        used += length + (gap if row else 0)
        row.append((label, count, font, left, top, length, bottom - top))
    rows.append((row, used))
    placements, y = [], 134
    for row, used in rows:
        height = max(item[-1] for item in row)
        x = (width - used) // 2
        for label, count, font, left, top, length, h in row:
            placements.append((label, count, font, x - left, y + (height - h) // 2 - top))
            x += length + gap
        y += height + 24
    return placements, y + 16


def build_journal_counts(rows: list) -> list[tuple[str, int]]:
    counts: Counter[str] = Counter()
    for row in rows:
        journal = normalize_report_journal_name(row_value(row, "source_name", "") or row_value(row, "journal_title", "") or "未知期刊")
        counts[journal] += 1
    return sorted(counts.items(), key=lambda item: (-item[1], item[0]))


def build_report_info_section(
    report_date: date,
    window_days: int,
    journal_counts: list[tuple[str, int]],
    *,
    summarized_count: int,
    missing_source_count: int,
    skipped_summary_count: int,
    review_pending_count: int = 0,
) -> list[str]:
    start_date = report_date - timedelta(days=max(window_days - 1, 0))
    review = f"已生成待复核 {review_pending_count} 篇，" if review_pending_count else ""
    lines = [
        f"- 调研时间：{start_date.isoformat()} 至 {report_date.isoformat()}。",
        (
            f"- 窗口内共 {summarized_count + review_pending_count + skipped_summary_count + missing_source_count} 篇，{review}"
            f"总结可用 {summarized_count} 篇，未完成 {skipped_summary_count + missing_source_count} 篇"
            f"（分析未完成 {skipped_summary_count} 篇，材料缺失 {missing_source_count} 篇）。"
        ),
        "",
        "| 期刊 | 窗口内文章数 |",
        "| --- | ---: |",
    ]
    if not journal_counts:
        lines.append("| 暂无 | 0 |")
        return lines
    for journal, count in journal_counts:
        lines.append(f"| {escape_table_cell(journal)} | {count} |")
    return lines


def _synthesis_basis(summaries, total):
    usable = Counter(material_type(note) for note in summaries)
    other = len(summaries) - usable["full_text"] - usable["abstract"]
    counts = f"全文 {usable['full_text']} 篇，仅摘要 {usable['abstract']} 篇"
    if other:
        counts += f"，其他 {other} 篇"
    return f"{len(summaries)}/{total} 篇（{counts}）"


def _material_counts_line(sources):
    return (f"- 窗口内材料包括全文 {sources.get('full_text', 0)} 篇，仅摘要 {sources.get('abstract', 0)} 篇，"
            f"缺失 {sources.get('missing', 0)} 篇，未知 {sources.get('unknown', 0)} 篇。")


def build_overview_table_section(theme_buckets: list[ReportThemeBucket], *, empty=False) -> list[str]:
    lines = [
        "| 重点方向 | 文章数 | 重点期刊 |",
        "| --- | ---: | --- |",
    ]
    if not theme_buckets:
        lines.append("| 暂无可用总结 | 0 | — |" if empty else "| 暂无明显方向 | 0 | 暂无 |")
        return lines
    for bucket in theme_buckets[:6]:
        journal_text = "、".join(bucket.journals[:3]) if bucket.journals else "暂无"
        lines.append(f"| {escape_table_cell(bucket.display)} | {bucket.count} | {escape_table_cell(journal_text)} |")
    return lines


def build_objective_overview_section(
    summaries: list[ArticleSummaryResult],
    theme_buckets: list[ReportThemeBucket],
    journal_counts: list[tuple[str, int]],
    *,
    report_analysis: ReportAnalysis | None = None,
    seen=None, basis="",
) -> list[str]:
    if not summaries:
        return ["- 本周暂无可参与综合的单篇总结。"]
    top_themes = "、".join(f"{bucket.display}（{bucket.count}篇）" for bucket in theme_buckets[:4]) or "暂无明显聚集方向"
    top_journals = "、".join(f"{journal}（{count}篇）" for journal, count in journal_counts[:3]) or "暂无明显集中期刊"
    if basis:
        themes = f"涉及方向包括 {top_themes}。" if theme_buckets else ""
        lines = [f"- 本次综合依据 {basis}。{themes}"]
    else:
        lines = [f"- 本周新论文主要分布在 {top_themes}，重点集中于 {top_journals}。"]
    budget = section_budget("overview")
    claims = report_analysis.evidence_sections.get("overview", []) if report_analysis else []
    chosen = select_claims(claims, budget)
    rendered = render_claim_lines(chosen, summaries, brief=True, seen=seen)
    covered = {ref["paper_id"] for claim in chosen for ref in claim["evidence"]} if rendered else set()
    lines.extend(f"- {item}" for item in rendered)
    if not chosen and report_analysis and report_analysis.overview_bullets:
        for bullet in report_analysis.overview_bullets[:2]:
            checked = render_legacy_text(bullet, summaries, report_analysis.reference_papers)
            if 0 < len(checked) <= MAX_BRIEF_CHARS:
                lines.append(f"- {checked}")
        return lines
    candidates = unique_summaries([*(item for bucket in theme_buckets for item in bucket.summaries), *summaries])
    remaining = [item for item in candidates if paper_identity(item)[0] not in covered]
    lines.extend(f"- {_brief_paper(item, seen)}" for item in remaining[:budget - len(rendered)])
    return lines


def build_preference_overview_section(
    summaries: list[ArticleSummaryResult],
    preferences: UserPreferenceProfile,
    *,
    report_analysis: ReportAnalysis | None = None,
    scoped=False,
) -> list[str]:
    relevant_pool = select_preference_hits(summaries, preferences, limit=8)
    if not relevant_pool:
        if scoped:
            return ["- 可用总结不足以判断与当前研究的关联。"]
        return ["- 本周与当前研究主线直接重合的内容不多，尚未出现明显聚焦于热层密度、热层风、卫星环境或业务化预报的问题链条。"]
    linked_summaries = select_supervised_llm_preference_links(
        report_analysis.preference_paper_indices if report_analysis else [], summaries, preferences, limit=3,
    ) or relevant_pool[:3]
    llm_line = supervise_preference_section_text(
        section_text(report_analysis, "preference_overview", relevant_pool,
                     report_analysis.preference_overview if report_analysis else ""),
        relevant_pool, preferences, section="preference_overview",
    )
    theme_text = "、".join(preference_themes_for_summaries(linked_summaries, preferences))
    lines = [f"- {llm_line or f'与当前工作最贴近的内容主要落在 {theme_text}。'}"]
    for summary in linked_summaries:
        matched = "、".join(matched_preference_themes(summary, preferences)) or "当前研究偏好"
        lines.append(f"- {linked_paper_title(summary)}（关联方向：{matched}）")
    return lines


def build_recommended_papers_section(highlight_summaries: list[ArticleSummaryResult], *, seen=None) -> list[str]:
    if not highlight_summaries:
        return ["1. 可用总结中暂无满足推荐阈值的重点论文。"]
    lines: list[str] = []
    for index, summary in enumerate(highlight_summaries, start=1):
        lines.extend(format_highlight_block(index, summary, seen=seen))
    return lines


def build_recommended_processes_section(
    theme_buckets: list[ReportThemeBucket],
    *,
    report_analysis: ReportAnalysis | None = None,
    scoped=False,
) -> list[str]:
    budget = section_budget("daily_suggestions")
    if report_analysis and report_analysis.daily_suggestions:
        legacy = [render_legacy_text(normalize_report_phrase(item), report_analysis.reference_papers,
                                    report_analysis.reference_papers) for item in report_analysis.daily_suggestions[:budget]]
        if lines := [f"- {item}" for item in legacy if 0 < len(item) <= MAX_BRIEF_CHARS]:
            return lines
    claims = report_analysis.evidence_sections.get("daily_suggestions", []) if report_analysis else []
    selected = {ref["paper_id"] for claim in claims for ref in claim["evidence"]}
    buckets = sorted(theme_buckets, key=lambda bucket: (
        not bucket.tag.startswith("事件/"),
        not any(paper_identity(summary)[0] in selected for summary in bucket.summaries),
        -bucket.count,
    ))
    lines, labels, papers = [], set(), set()
    for bucket in buckets:
        if bucket.display in labels:
            continue
        candidate = next((summary for summary in bucket.summaries if paper_identity(summary)[0] not in papers), None)
        if candidate is None:
            continue
        labels.add(bucket.display)
        papers.add(paper_identity(candidate)[0])
        lines.append(f"- {bucket.display}（{linked_paper_title(candidate)}）")
        if len(lines) >= budget:
            break
    return lines or (["- 可用总结中没有可列出的事件或物理过程。"] if scoped else ["- 本周暂无明确需要额外跟踪的共同事件或物理过程。"])


def build_work_implications_section(
    highlight_summaries: list[ArticleSummaryResult],
    preferences: UserPreferenceProfile,
    *,
    report_analysis: ReportAnalysis | None = None,
    seen=None,
    scoped=False,
) -> list[str]:
    relevant_pool = select_preference_hits(highlight_summaries, preferences, limit=8)
    if not relevant_pool:
        if scoped:
            return ["- 可用总结不足以提出具体建议。"]
        return ["- 本周暂未看到足以直接推进当前主线工作的集中证据；后续仍可优先跟踪热层密度、热层风、卫星环境和预报建模四类条目。"]
    evidence = report_analysis.evidence_sections.get("work_implication", []) if report_analysis else []
    relevant_ids = {paper_identity(summary)[0] for summary in relevant_pool}
    evidence = [claim for claim in evidence if has_work_implication_signal(claim["text"])
                and all(ref["paper_id"] in relevant_ids for ref in claim["evidence"])]
    if methods := render_claim_lines(evidence, relevant_pool, brief=True, seen=seen, limit=section_budget("work_implication")):
        return [f"- 方法或验证线索：{method}" for method in methods]
    linked_summaries = select_supervised_llm_preference_links(
        report_analysis.work_implication_paper_indices if report_analysis else [],
        highlight_summaries,
        preferences,
        limit=2,
    ) or relevant_pool[:2]
    title_text = "；".join(linked_paper_title(summary) for summary in linked_summaries)
    llm_line = supervise_preference_section_text(
        render_legacy_text(report_analysis.work_implication, relevant_pool, report_analysis.reference_papers) if report_analysis else "",
        relevant_pool,
        preferences,
        section="work_implication",
    )
    if llm_line:
        return [f"- {llm_line}可优先细读：{title_text}。"]
    if scoped:
        return ["- 可用总结不足以提出具体建议。"]
    return ["- 本周材料尚不足以提出有依据的具体方法建议或待验证问题。"]


def format_highlight_block(index: int, summary: ArticleSummaryResult, *, seen=None) -> list[str]:
    row = summary.row
    tags = build_tag_line(summary.tags)
    recommendation_reason = build_report_recommendation_reason(summary)
    if seen is not None:
        key = conclusion_key(paper_identity(summary)[0], recommendation_reason)
        if len(recommendation_reason) > MAX_BRIEF_CHARS or key in seen:
            recommendation_reason = "查看论文笔记中的具体推荐依据。"
        else:
            seen.add(key)
    return [
        f"{index}. 英文题目：{display_title(row)}",
        f"   - 所在期刊：{normalize_report_journal_name(row['source_name'] or row['journal_title'])}",
        f"   - 中文题目：{linked_paper_title(summary)}",
        f"   - 推荐理由：{recommendation_reason}",
        f"   - 标签： {tags}",
        f"   - 网址：{build_doi_url(row['doi'], row['url'])}",
    ]


def build_report_recommendation_reason(summary: ArticleSummaryResult) -> str:
    reason = normalize_report_phrase(str(summary.recommendation or "")).strip()
    if generic_conclusion(reason) or not render_legacy_text(reason, [summary]):
        reason = ""
    fields = read_fields(summary.body)
    if reason and reason in (fields.get("结果"), fields.get("结论")):
        return reason
    if len(reason) >= 24 and not any(re.search(pattern, reason, re.I) for pattern in LOW_QUALITY_PREFERENCE_PATTERNS):
        return reason.rstrip("。；;，, ") + "。"
    evidence = normalize_report_phrase(usable_conclusion(summary)).strip()
    return (evidence.rstrip("。；;，, ") + "。") if evidence else "暂无足够证据形成具体推荐理由。"


def build_topic_recommendations_section(
    buckets: list[ReportThemeBucket],
    *,
    report_analysis: ReportAnalysis | None = None,
    preferences: UserPreferenceProfile,
    seen=None,
    sample_size=None,
) -> list[str]:
    if not buckets:
        if sample_size is not None:
            return ["- 可用总结不足两篇，无法判断共同主题。" if sample_size < 2 else "- 纳入综合的论文中没有符合推荐条件的共同主题。"]
        return ["- 无共同主题。当前收录论文尚未在同一具体科学问题下形成多篇聚类。"]
    lines: list[str] = []
    for index, bucket in enumerate(buckets[:REPORT_TOPIC_LIMIT], start=1):
        lines.extend(format_topic_section(index, bucket, report_analysis=report_analysis, preferences=preferences, seen=seen))
    return lines


def format_topic_section(
    index: int,
    bucket: ReportThemeBucket,
    *,
    report_analysis: ReportAnalysis | None = None,
    preferences: UserPreferenceProfile,
    seen=None,
) -> list[str]:
    related_summaries = unique_summaries(bucket.summaries)
    journals = "、".join(bucket.journals[:3]) if bucket.journals else "暂无"
    insight = next((item for item in report_analysis.topic_insights if item.label == bucket.display), None) if report_analysis else None
    claims = render_claim_lines(insight.claims, related_summaries, brief=True, seen=seen, limit=3) if insight else []
    if insight and not insight.claims:
        legacy = render_legacy_text(insight.summary, related_summaries, report_analysis.reference_papers)
        if len(legacy) <= MAX_BRIEF_CHARS and not is_low_quality_topic_summary(legacy):
            claims = [legacy]
    lines = [
        f"### 主题 {index}：{bucket.display}",
        f"- 推荐理由：纳入综合的论文中有 {bucket.count} 篇围绕这一问题展开，重点分布在 {journals}。",
    ]
    lines.extend(f"- {claim}" for claim in claims)
    if not claims and not any(usable_conclusion(summary) for summary in related_summaries):
        lines.append("- 现有总结不足以支持共同结论。")
    lines.append("- 相关文章：")
    lines.extend(f"  - {linked_paper_title(summary)}" for summary in related_summaries)
    return lines


def build_journal_roundup_section(
    summaries: list[ArticleSummaryResult],
    journal_counts: list[tuple[str, int]],
    *,
    report_analysis: ReportAnalysis | None = None,
    preferences: UserPreferenceProfile,
    scoped=False,
) -> list[str]:
    source_groups: dict[str, list[ArticleSummaryResult]] = defaultdict(list)
    source_display_names: dict[str, str] = {}
    for summary in summaries:
        raw_source_name = summary.row["source_name"] or summary.row["journal_title"]
        source_key = normalize_report_journal_name(raw_source_name)
        source_groups[source_key].append(summary)
        source_display_names.setdefault(source_key, display_report_journal_name(raw_source_name))
    lines: list[str] = []
    if not source_groups:
        return ["- 暂无可用于期刊分析的总结。"]
    sorted_journals = [journal for journal, _ in journal_counts if journal in source_groups]
    for journal in sorted_journals:
        lines.extend(
            format_journal_section(
                source_display_names.get(journal, display_report_journal_name(journal)),
                source_groups[journal],
                report_analysis=report_analysis,
                preferences=preferences,
                journal_key=journal, scoped=scoped,
            )
        )
    return lines


def format_journal_section(
    source_name: str,
    summaries: list[ArticleSummaryResult],
    *,
    report_analysis: ReportAnalysis | None = None,
    preferences: UserPreferenceProfile,
    journal_key: str | None = None,
    scoped=False,
) -> list[str]:
    summaries = unique_summaries(summaries)
    theme_counts = Counter(display_report_theme(tag) for summary in summaries for tag in theme_tags_for_summary(summary))
    focus_directions = [label for label, _ in theme_counts.most_common(3)]
    lines = [
        f"### {source_name}",
        f"- 纳入综合的文章数：{len(summaries)}" if scoped else f"- 窗口内文章数：{len(summaries)}",
        f"- 重点方向：{'、'.join(focus_directions) if focus_directions else '暂无明显聚焦方向'}",
    ]
    entries = [(s, read_fields(s.body)) for s in summaries]
    has_briefs = any(fields for _, fields in entries)
    lines.append("#### 逐篇速览" if has_briefs else "- 相关文章：")
    for note, fields in entries:
        if not fields:
            prefix = "- " if has_briefs else "  - "
            lines.append(prefix + _brief_paper(note, None, show_missing=True))
            continue
        lines.append(f"- {linked_paper_title(note)} · {material_label(note)}")
        lines.extend(f"    - **{label}** {value}" for label, value in fields.items())
    return lines


def _brief_paper(summary, seen, *, show_missing=False):
    link = linked_paper_title(summary)
    conclusion = _compact_brief_conclusion(summary, usable_conclusion(summary))
    if not conclusion:
        return f"{link}（现有总结不足以提取可靠结论）" if show_missing else link
    key = conclusion_key(paper_identity(summary)[0], conclusion)
    if seen is not None and key in seen:
        return link
    if seen is not None:
        seen.add(key)
    return f"{link} — {conclusion}"


def _compact_brief_conclusion(summary, conclusion: str) -> str:
    text = re.sub(r"\s+", " ", str(conclusion or "")).strip()
    if not text or read_fields(text):
        return ""
    if len(text) > MAX_BRIEF_CHARS or "\n" in str(conclusion or ""):
        one_sentence = re.sub(r"\s+", " ", str(summary.one_sentence or "")).strip()
        if (
            len(one_sentence) >= 12
            and not generic_conclusion(one_sentence)
            and not any(explicit_references(one_sentence))
        ):
            text = one_sentence
    if len(text) <= MAX_BRIEF_CHARS:
        return text
    window = text[:MAX_BRIEF_CHARS]
    sentence_end = max(window.rfind(mark) for mark in "。！？；")
    if sentence_end >= MAX_BRIEF_CHARS // 2:
        return window[: sentence_end + 1]
    return window[:-1].rstrip("，、；;：: ") + "…"


def format_missing_source_section(rows: list, skipped_summary_rows: list[SkippedArticleSummary] | None = None) -> list[str]:
    skipped_summary_rows = skipped_summary_rows or []
    if not rows and not skipped_summary_rows:
        return ["- 无。"]
    lines: list[str] = []
    if skipped_summary_rows:
        lines.append("#### 未完成单篇总结的文献")
        for index, item in enumerate(skipped_summary_rows, start=1):
            citation = build_report_apa_citation(item.row)
            reason = item.reason or "单篇总结生成未完成。"
            diagnostics = _missing_source_diagnostics(item.row)
            if any("网页未通过正文质量验证" in value for value in diagnostics):
                reason += " 网页未通过正文质量检查，可补充论文 PDF 后重试。"
            lines.append(f"{index}. {citation}")
            lines.append(f"   - 原因：{reason}")
            if diagnostics or item.error:
                technical = "；".join(diagnostics) or "详见本机运行记录。"
                lines.append("   <details><summary>技术详情</summary>")
                lines.append(f"   {escape(technical)}")
                lines.append("   </details>")
    if rows:
        if lines:
            lines.append("")
        lines.append("#### 未获取摘要/全文的文献（来源材料缺失）")
        for index, row in enumerate(rows, start=1):
            citation = build_report_apa_citation(row)
            lines.append(f"{index}. {citation}")
            diagnostics = _missing_source_diagnostics(row)
            if diagnostics:
                lines.append(f"   - 来源诊断：{'；'.join(diagnostics)}")
            manual_links = _missing_source_manual_links(row)
            if manual_links:
                lines.append(f"   - 人工检索：{' / '.join(manual_links)}")
    return lines


def _missing_source_diagnostics(row) -> list[str]:
    values: list[str] = []
    for key in ("summary_source_diagnostics", "summary_source_error"):
        raw = str(row_value(row, key, "") or "")
        for item in raw.splitlines():
            clean = re.sub(r"\s+", " ", item).strip()
            if re.search(r"Traceback|(?:^|\s)(?:/|[A-Za-z]:[\\/])|file://|/Users/|/home/|/tmp/|\.py[\"]:?", clean):
                clean = "详见本机运行记录。"
            if clean and clean not in values:
                values.append(clean)
    return values[:8]


def _missing_source_manual_links(row) -> list[str]:
    raw_urls = str(row_value(row, "summary_manual_search_urls", "") or "")
    urls = [item.strip() for item in raw_urls.splitlines() if item.strip()]
    if not urls:
        doi = str(row_value(row, "doi", "") or "").strip()
        url = str(row_value(row, "url", "") or "").strip()
        if doi:
            urls.append(build_doi_url(doi, url))
        if url and url not in urls:
            urls.append(url)
    links: list[str] = []
    seen_labels: set[str] = set()
    for url in urls:
        label = _manual_search_label(url)
        if label in seen_labels and label not in {"DOI", "ScienceDirect"}:
            continue
        seen_labels.add(label)
        links.append(f"[{label}]({url})")
        if len(links) >= 5:
            break
    return links


def _manual_search_label(url: str) -> str:
    lowered = str(url or "").lower()
    if "doi.org/" in lowered:
        return "DOI"
    if "sciencedirect.com" in lowered:
        return "ScienceDirect"
    if "scholar.google" in lowered:
        return "Google Scholar"
    if "researchgate.net" in lowered:
        return "ResearchGate"
    if "google.com/search" in lowered:
        return "Google"
    match = re.search(r"https?://([^/]+)", str(url or ""))
    return match.group(1) if match else "链接"


def build_report_apa_citation(row) -> str:
    citation = build_apa_citation(row)
    raw_journal = str(row_value(row, "source_name", "") or row_value(row, "journal_title", "") or "")
    normalized_journal = normalize_report_journal_name(raw_journal)
    if raw_journal and normalized_journal != raw_journal:
        citation = citation.replace(f". {raw_journal}. ", f". {normalized_journal}. ")
    return citation


def linked_paper_title(summary: ArticleSummaryResult) -> str:
    return report_summary_link(summary)


def select_preference_hits(
    summaries: list[ArticleSummaryResult],
    preferences: UserPreferenceProfile,
    limit: int = 3,
) -> list[ArticleSummaryResult]:
    ranked = [summary for summary in summaries if preference_match_score(summary, preferences) > 0]
    ranked.sort(key=lambda item: (preference_match_score(item, preferences), article_summary_quality_score(item)), reverse=True)
    return ranked[:limit]


def preference_themes_for_summaries(
    summaries: list[ArticleSummaryResult],
    preferences: UserPreferenceProfile,
) -> list[str]:
    themes: list[str] = []
    for summary in summaries:
        matched = matched_preference_themes(summary, preferences)
        for item in matched:
            if item not in themes:
                themes.append(item)
    return themes[:4]


def matched_preference_themes(
    summary: ArticleSummaryResult,
    preferences: UserPreferenceProfile,
) -> list[str]:
    text = build_summary_match_text(summary)
    tags = {str(tag or "").strip() for tag in summary.tags if str(tag or "").strip()}
    allowed_themes = set(preferences.priority_themes or REPORT_DIRECT_THEME_RULES.keys())
    matched: list[str] = []
    for theme, rule in REPORT_DIRECT_THEME_RULES.items():
        if theme not in allowed_themes:
            continue
        positive_tags = set(rule.get("tags", set()))
        tag_match = bool(positive_tags.intersection(tags))
        phrases = [item.lower() for item in rule.get("phrases", ())]
        if not tag_match and not any(phrase in text for phrase in phrases):
            continue
        required_any = [item.lower() for item in rule.get("required_any", ())]
        if required_any and not any(item in text for item in required_any):
            continue
        negative_phrases = [item.lower() for item in rule.get("negative_phrases", ())]
        if negative_phrases and any(item in text for item in negative_phrases):
            continue
        if has_negated_preference_match(text, phrases):
            continue
        matched.append(theme)
    return matched


def preference_match_score(summary: ArticleSummaryResult, preferences: UserPreferenceProfile) -> int:
    return len(matched_preference_themes(summary, preferences))


def build_summary_match_text(summary: ArticleSummaryResult) -> str:
    return " ".join(
        [
            display_title(summary.row).lower(),
            summary.chinese_title.lower(),
            summary.one_sentence.lower(),
            summary.body.lower(),
        ]
    )


def has_negated_preference_match(text: str, phrases: list[str]) -> bool:
    for phrase in phrases:
        escaped = re.escape(phrase)
        if re.search(rf"(未直接展开|未讨论|不涉及|不直接研究|不能外推(?:到)?|未展开).{{0,16}}{escaped}", text):
            return True
        if re.search(rf"{escaped}.{{0,8}}(并非重点|未直接展开|未讨论|不涉及|不直接研究)", text):
            return True
    return False


def is_low_quality_topic_summary(text: str) -> bool:
    clean = normalize_report_phrase(text).strip()
    if not clean:
        return True
    if generic_conclusion(clean) or any(re.search(pattern, clean) for pattern in LOW_QUALITY_TOPIC_PATTERNS):
        return True
    if clean.count("对象/") + clean.count("事件/") + clean.count("方法/") >= 2:
        return True
    return False


def normalize_report_phrase(text: str) -> str:
    clean = str(text or "").strip()
    for source, target in REPORT_TERM_NORMALIZATIONS.items():
        clean = clean.replace(source, target)
    return clean


def supervise_preference_section_text(
    text: str,
    preferred: list[ArticleSummaryResult],
    preferences: UserPreferenceProfile,
    *,
    section: str,
) -> str | None:
    clean = normalize_report_phrase(text).strip()
    if not clean:
        return None
    lowered = clean.lower()
    if any(pattern in lowered for pattern in LOW_QUALITY_PREFERENCE_PATTERNS):
        return None
    if "[[" in clean or "]]" in clean:
        return None
    if "{" in clean or "}" in clean:
        return None
    if len(clean) < 18:
        return None
    allowed_themes = set(preference_themes_for_summaries(preferred, preferences))
    if not allowed_themes:
        return None
    if mentions_disallowed_preference_themes(clean, allowed_themes):
        return None
    if section == "work_implication" and not has_work_implication_signal(clean):
        return None
    if section == "preference_overview" and "直接" not in clean and "相关" not in clean and "贴近" not in clean:
        clean = f"与当前工作直接相关的内容主要体现在{clean.rstrip('。')}"
    return clean.rstrip("。；;，, ") + "。"


def mentions_disallowed_preference_themes(text: str, allowed_themes: set[str]) -> bool:
    for theme in REPORT_DIRECT_THEME_RULES:
        if theme in text and theme not in allowed_themes:
            return True
    return False


def has_work_implication_signal(text: str) -> bool:
    signals = ("启发", "借鉴", "可用于", "可优先", "值得继续", "可作为", "可帮助", "建议")
    return any(signal in text for signal in signals)


def select_supervised_llm_preference_links(
    indices: list[int],
    summaries: list[ArticleSummaryResult],
    preferences: UserPreferenceProfile,
    *,
    limit: int,
) -> list[ArticleSummaryResult]:
    selected: list[ArticleSummaryResult] = []
    seen: set[str] = set()
    for idx in indices:
        if idx < 1 or idx > len(summaries):
            continue
        summary = summaries[idx - 1]
        if preference_match_score(summary, preferences) <= 0:
            continue
        key = str(summary.row["doi"] or summary.note_title)
        if key in seen:
            continue
        selected.append(summary)
        seen.add(key)
        if len(selected) >= limit:
            break
    return selected


def select_highlights(
    summaries: list[ArticleSummaryResult],
    preferences: UserPreferenceProfile,
    limit: int = 4,
) -> list[ArticleSummaryResult]:
    ranked = sorted(summaries, key=lambda item: highlight_priority(item, preferences), reverse=True)
    selected: list[ArticleSummaryResult] = []
    seen_theme_tags: set[str] = set()

    for summary in ranked:
        if article_summary_quality_score(summary) <= 1:
            continue
        preferred_tags = set(theme_tags_for_summary(summary))
        if preferred_tags and preferred_tags.isdisjoint(seen_theme_tags):
            selected.append(summary)
            seen_theme_tags.update(preferred_tags)
        elif len(selected) < 2:
            selected.append(summary)
            seen_theme_tags.update(preferred_tags)
        if len(selected) >= limit:
            break
    return selected[:limit]


def highlight_priority(summary: ArticleSummaryResult, preferences: UserPreferenceProfile) -> tuple[float, float, float, str]:
    row = summary.row
    specificity_bonus = len(theme_tags_for_summary(summary)) * 5
    override_bonus = 5 if get_override(row) else 0
    relevance = float(row["relevance_score"])
    preference_bonus = preference_match_score(summary, preferences) * 8
    quality_bonus = article_summary_quality_score(summary) * 4
    return (specificity_bonus + override_bonus + preference_bonus + quality_bonus + relevance, quality_bonus, relevance, row["published_date"])


def escape_table_cell(text: str) -> str:
    return str(text or "").replace("|", "\\|")


def write_report(report_root: Path, report_date: date, markdown: str, *, project=None, changes=None, originals=None) -> Path:
    report_root.mkdir(parents=True, exist_ok=True)
    dated_path = report_root / f"{report_date.isoformat()} 周报.md"
    latest_path = report_root / "latest.md"
    originals = originals or {p:snapshot(p) for p in (dated_path,latest_path)}
    stamp = re.compile(r"(?m)^- 生成时间：.*$")
    old = originals[dated_path]
    if old and stamp.sub("",old.decode()) == stamp.sub("",markdown):
        markdown = old.decode()
    publish(project or report_root.parent, {**(changes or {}), **{p:(value,markdown.encode()) for p,value in originals.items()}})
    return dated_path


def resolve_report_analysis(
    report_date: date,
    summaries: list[ArticleSummaryResult],
    analysis_engine: AnalysisEngine | None,
) -> ReportAnalysis | None:
    if not summaries:
        from .run_events import active_run
        if run := active_run():
            run.replace_work("report", {k: v for k, v in run.work.get("report", {}).items() if k != "report_synthesis"})
            run.emit(operation="report_synthesis", status="skipped", reason_code="no_eligible_summaries")
        return None
    if analysis_engine is None:
        return None
    try:
        return analysis_engine.analyze_report(report_date, summaries)
    except ManualResponsePending:
        raise
    except AnalysisQuotaExceeded:
        raise
    except Exception:
        return None
