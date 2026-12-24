"""Display review evidence without using a pending conclusion for synthesis."""
from __future__ import annotations

from collections import Counter
import re

from .article_summary_meta import row_value
from .report_evidence import report_summary_link
from .summary_coverage import manifest_for, pending_review


def material_type(note):
    return "abstract" if "信息来源/仅摘要" in note.tags else note.source_status


def _review_record(note, project):
    coverage = getattr(getattr(note, "analysis", None), "coverage", None)
    if not coverage and getattr(note, "analysis_manifest", ""):
        coverage = manifest_for(project, note.analysis_manifest, row_value(note.row, "doi"), row_value(note.row, "fingerprint"))
    review = coverage.get("science_review") if isinstance(coverage, dict) else None
    return review if isinstance(review, dict) and review.get("status") in ("quotes_located", "needs_review", "conflict") else {}


def review_reason(note, project):
    if not pending_review(note):
        return "总结的模型、分析记录或终稿内容未通过一致性核验。"
    reasons = []
    if note.analysis_coverage == "incomplete":
        reasons.append("材料分析覆盖不完整")
    if note.science_status == "conflict":
        reasons.append("科学事实存在冲突")
    issues = _review_record(note, project).get("issues", [])
    if isinstance(issues, list):
        for issue in issues:
            if not isinstance(issue, str) or not issue.strip():
                continue
            clean = re.sub(r"\s+", " ", issue).strip()
            if not re.search(r"https?://|[/\\]|[<>{}\[\]]", clean):
                reasons.append(clean)
    return "，".join(dict.fromkeys(reasons)) or "复核原因不可用，请核对笔记和本机分析记录。"


def pending_section(notes, project):
    if not notes:
        return []
    lines = ["### 已生成，待复核", "这些笔记的主题标签参与词云，结论暂未纳入综合、推荐和期刊分析。", ""]
    for i, note in enumerate(notes, 1):
        journal = row_value(note.row, "source_name") or row_value(note.row, "journal_title") or "期刊未知"
        material = {"full_text": "全文", "abstract": "仅摘要"}.get(material_type(note), "来源待核")
        lines.extend([f"{i}. {journal} · {material} · {report_summary_link(note)}",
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
