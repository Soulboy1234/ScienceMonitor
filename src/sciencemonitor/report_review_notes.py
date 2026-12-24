"""Display review evidence without using a pending conclusion for synthesis."""
from __future__ import annotations

from collections import Counter
import re

from .article_summary_meta import row_value
from .report_evidence import report_summary_link
from .summary_coverage import manifest_for, pending_review


def material_type(note):
    return "abstract" if "信息来源/仅摘要" in note.tags else note.source_status


def material_label(note):
    return {"full_text": "全文", "abstract": "仅摘要"}.get(material_type(note), "来源待核")


def _review_record(note, project):
    coverage = getattr(getattr(note, "analysis", None), "coverage", None)
    if not coverage and getattr(note, "analysis_manifest", ""):
        coverage = manifest_for(project, note.analysis_manifest, row_value(note.row, "doi"), row_value(note.row, "fingerprint"))
    review = coverage.get("science_review") if isinstance(coverage, dict) else None
    return review if isinstance(review, dict) and review.get("status") in ("quotes_located", "needs_review", "conflict") else {}


# The original diagnostics belong to the analysis record. Never publish raw model
# output or internal claim IDs in the report, including for older records.
_REASONS = (
    (r"数值|单位|量值|时长", "部分数值或单位无法与原文对应"),
    (r"未定位日期", "原文中未找到相应日期"),
    (r"摘录不匹配|摘录待核|引证缺失|无法唯一定位", "部分摘录不匹配或无法在原文中唯一定位"),
    (r"换序核查不一致|两轮核查对象不同", "两次自动核对得出的判断不同"),
    (r"研究关联|推荐或关联", "原文不足以支持与当前研究的关联判断"),
    (r"缺限定|适用条件|正文请复核|核对限定条件", "未能核对限定条件，结论的适用范围尚不明确"),
    (r"关键结果为空|材料不足|候选事实|未入选核查|逐项核查待复核|边界待核", "部分结论缺少原文支持"),
    (r"人工中转", "人工导入的总结尚未与原文比对"),
)


def issue_labels(issues):
    if not isinstance(issues, list):
        return []
    clean = [s.strip() for s in issues if isinstance(s, str) and not re.search(r"[<>/\\{}\[\]\r\n]", s)]
    return [label for pattern, label in _REASONS if any(re.search(pattern, s) for s in clean)]


def review_reason(note, project):
    if not pending_review(note):
        return "笔记、分析记录或所用模型不一致。"
    reasons = []
    if note.analysis_coverage == "incomplete":
        reasons.append("材料分析覆盖不完整")
    if note.science_status == "conflict":
        reasons.append("科学事实存在冲突")
    review = _review_record(note, project)
    fields = review.get("fields")
    if review.get("brief") and review.get("status") == "needs_review" and isinstance(fields, dict):
        missing = [label for label in ("科学问题", "结果") if label not in fields]
        if missing:
            reasons.append("现有材料不足以确认" + "和".join(missing))
        elif len(fields) < 3:
            reasons.append("未能从原文中确认数据、方法或结论")
    reasons.extend(issue_labels(review.get("issues")))
    return "。".join(reasons[:2]) + "。" if reasons else "复核原因不可用，未找到匹配的分析说明。"


def pending_section(notes, project):
    if not notes:
        return []
    lines = ["### 已生成，待复核", "这些笔记的主题标签参与词云，结论暂未纳入综合、推荐和期刊分析。", ""]
    for i, note in enumerate(notes, 1):
        journal = row_value(note.row, "source_name") or row_value(note.row, "journal_title") or "期刊未知"
        lines.extend([f"{i}. {journal} · {material_label(note)} · {report_summary_link(note)}",
                      f"   - {review_reason(note, project)}"])
    return lines


def has_quote_location(note, project):
    # Count a recorded span, independently of the decision on all claims.
    locations = _review_record(note, project).get("locations")
    return isinstance(locations, list) and any(
        isinstance(loc, dict) and type(loc.get("start")) is int and type(loc.get("end")) is int
        and 0 <= loc["start"] < loc["end"] and isinstance(loc.get("quote"), str)
        and loc["quote"].strip() and len(loc["quote"]) == loc["end"] - loc["start"] for loc in locations
    )


def brief_counts(eligible, project):
    """Count only admitted readings, including validated reuses."""
    from .scientific_brief import SIGNATURE, LABELS
    reviews = [_review_record(note, project) for note in eligible]
    checked = [r for r in reviews if r.get("brief") == SIGNATURE and r.get("reread") and r.get("title_review")]
    if not checked:
        return {}
    return dict(reread_count=len(checked), complete_brief_count=sum(set(r["fields"]) == set(LABELS) for r in checked))


def result_counts(notes, failed, missing, project):
    sources = Counter(material_type(note) for note in notes)
    for item in failed:
        row = dict(item.row)
        sources["full_text" if row.get("summary_full_text") else "abstract" if row.get("abstract") else "unknown"] += 1
    if missing:
        sources["missing"] += len(missing)
    return dict(generated_count=len(notes), source_status=dict(sources),
                quote_location_count=sum(has_quote_location(n, project) for n in notes),
                science_status=dict(Counter(n.science_status for n in notes)),
                analysis_coverage=dict(Counter(n.analysis_coverage for n in notes)))
