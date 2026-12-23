"""Display review evidence without using a pending conclusion for synthesis."""
from __future__ import annotations

from collections import Counter
import json
from pathlib import Path
import re

from .article_summary_meta import row_value
from .config import data_root
from .report_evidence import report_summary_link
from .summary_coverage import pending_review
from .utils import canonical_doi


def material_type(note):
    return "abstract" if "信息来源/仅摘要" in note.tags else note.source_status


def _review_record(note, project):
    coverage = getattr(note.analysis, "coverage", None)
    if not coverage and note.analysis_manifest:
        name = Path(note.analysis_manifest).name
        folder = data_root(project) / "analysis_manifests"
        path = folder / name
        if not name.endswith(".json") or path.is_symlink():
            return {}
        try:
            coverage = json.loads(path.read_text(encoding="utf-8"))
        except (ValueError, OSError):
            return {}
        doi = canonical_doi(row_value(note.row, "doi") or "")
        if not isinstance(coverage, dict) or not doi or canonical_doi(str(coverage.get("paper_id") or "")) != doi:
            return {}
    review = coverage.get("science_review") if isinstance(coverage, dict) else None
    return review if isinstance(review, dict) and review.get("status") in ("needs_review", "conflict") else {}


def review_reason(note, project):
    if not pending_review(note):
        return "总结的模型来源不符或未核实。"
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


def result_counts(notes, failed, missing):
    sources = Counter(material_type(note) for note in notes)
    for item in failed:
        row = dict(item.row)
        sources["full_text" if row.get("summary_full_text") else "abstract" if row.get("abstract") else "unknown"] += 1
    if missing:
        sources["missing"] += len(missing)
    return dict(generated_count=len(notes), source_status=dict(sources),
                science_status=dict(Counter(n.science_status for n in notes)),
                analysis_coverage=dict(Counter(n.analysis_coverage for n in notes)))
