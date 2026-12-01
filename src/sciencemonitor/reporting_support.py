from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass

from .article_summary_meta import JOURNAL_ABBREVIATIONS, abbreviate_journal_name
from .models import ArticleSummaryResult
from .report_quality import unique_summaries


THEME_ALLOWED_ROOTS = {"对象", "事件"}
THEME_GENERIC_TAGS = {
    "对象",
    "对象/热层",
    "对象/电离层",
    "对象/极区",
    "对象/磁层",
    "对象/太阳",
    "对象/太阳风",
    "对象/其他行星",
    "对象/高能粒子",
    "对象/重力波",
    "对象/波动",
    "对象/动力学过程",
    "对象/周期扰动",
    "对象/日地耦合",
    "事件",
}
THEME_BLOCKED_PREFIXES = (
    "对象/日地耦合",
    "对象/物理机制",
    "对象/现象",
    "对象/空间天气",
    "对象/评估",
    "对象/卫星",
)
THEME_BLOCKED_DISPLAYS = {"日地耦合", "数据分析", "统计研究"}
TOPIC_WEAK_OBJECT_DISPLAYS = {
    "地磁",
    "高能粒子/电子",
    "太阳/日球层",
    "磁层/弓激波",
}
REPORT_JOURNAL_DISPLAY_NAMES = {short: full for full, short in JOURNAL_ABBREVIATIONS.items()}


@dataclass(frozen=True)
class ReportThemeBucket:
    tag: str
    display: str
    count: int
    journals: tuple[str, ...]
    summaries: tuple[ArticleSummaryResult, ...]


def display_report_theme(tag: str) -> str:
    parts = [part.strip() for part in str(tag or "").split("/") if part.strip()]
    if len(parts) <= 1:
        return str(tag or "").strip()
    if parts[0] not in THEME_ALLOWED_ROOTS:
        return "/".join(parts)
    return "/".join(parts[1:])


def _theme_root(tag: str) -> str:
    return str(tag or "").split("/", 1)[0].strip()


def _theme_depth(tag: str) -> int:
    return len([part for part in str(tag or "").split("/") if part.strip()])


def _is_status_tag(tag: str) -> bool:
    clean = str(tag or "").strip()
    return not clean or clean.startswith("信息来源/") or clean in {"综述", "Todo", "重要", "展望", "科学思考"}


def _is_theme_candidate(tag: str) -> bool:
    clean = str(tag or "").strip()
    if not clean or _is_status_tag(clean):
        return False
    if _theme_root(clean) not in THEME_ALLOWED_ROOTS:
        return False
    if clean in THEME_GENERIC_TAGS:
        return False
    if any(clean == prefix or clean.startswith(prefix + "/") for prefix in THEME_BLOCKED_PREFIXES):
        return False
    display = display_report_theme(clean)
    if display in THEME_BLOCKED_DISPLAYS:
        return False
    return True


def _summary_row_value(summary: ArticleSummaryResult, key: str) -> str:
    try:
        return str(summary.row[key] or "")
    except Exception:
        return ""


def normalize_report_journal_name(name: object) -> str:
    clean = str(name or "").strip()
    if not clean:
        return "未知期刊"
    return abbreviate_journal_name(clean)


def display_report_journal_name(name: object) -> str:
    clean = str(name or "").strip()
    if not clean:
        return "未知期刊"
    normalized = normalize_report_journal_name(clean)
    return REPORT_JOURNAL_DISPLAY_NAMES.get(normalized, clean)


def _prefer_more_specific_tags(tags: list[str]) -> list[str]:
    ordered = sorted({tag for tag in tags if tag}, key=lambda item: (_theme_depth(item), len(item)), reverse=True)
    selected: list[str] = []
    for tag in ordered:
        if any(existing.startswith(f"{tag}/") for existing in selected):
            continue
        selected.append(tag)
    return list(reversed(selected))


def theme_tags_for_summary(summary: ArticleSummaryResult) -> list[str]:
    candidates = [tag for tag in summary.tags if _is_theme_candidate(tag)]
    specific = _prefer_more_specific_tags(candidates)
    if specific:
        return specific[:4]
    fallback = [tag for tag in summary.tags if _is_theme_candidate(tag) and _theme_depth(tag) >= 2]
    return _prefer_more_specific_tags(fallback)[:3]


def collect_report_theme_buckets(
    summaries: list[ArticleSummaryResult],
    *,
    min_count: int = 1,
) -> list[ReportThemeBucket]:
    grouped: dict[str, list[ArticleSummaryResult]] = defaultdict(list)
    for summary in summaries:
        for tag in theme_tags_for_summary(summary):
            grouped[tag].append(summary)

    buckets: list[ReportThemeBucket] = []
    for tag, items in grouped.items():
        unique_items = unique_summaries(items)
        if len(unique_items) < min_count:
            continue
        counts = Counter(normalize_report_journal_name(_summary_row_value(item, "source_name") or _summary_row_value(item, "journal_title")) for item in unique_items)
        journals = tuple(journal for journal, _ in counts.most_common())
        buckets.append(
            ReportThemeBucket(
                tag=tag,
                display=display_report_theme(tag),
                count=len(unique_items),
                journals=journals,
                summaries=tuple(unique_items),
            )
        )

    def _bucket_key(bucket: ReportThemeBucket) -> tuple[int, int, int, str]:
        display = bucket.display
        specificity_bonus = 1 if "/" in display else 0
        return (bucket.count, specificity_bonus, _theme_depth(bucket.tag), display)

    return sorted(buckets, key=_bucket_key, reverse=True)


def topic_recommendation_buckets(summaries: list[ArticleSummaryResult]) -> list[ReportThemeBucket]:
    buckets = collect_report_theme_buckets(summaries, min_count=2)
    selected: list[ReportThemeBucket] = []
    for bucket in buckets:
        if bucket.tag.startswith("对象/") and bucket.count < 3 and bucket.display in TOPIC_WEAK_OBJECT_DISPLAYS:
            continue
        selected.append(bucket)
    return selected


REPORT_TOPIC_LIMIT = 4


def report_topic_memberships(summaries: list[ArticleSummaryResult]) -> dict[str, list[int]]:
    """Use the same ordered buckets for the prompt, validation and rendered report."""
    positions = {id(summary): index for index, summary in enumerate(summaries, 1)}
    return {bucket.display: [positions[id(item)] for item in bucket.summaries]
            for bucket in topic_recommendation_buckets(summaries)[:REPORT_TOPIC_LIMIT]}


def validate_report_topic_memberships(payload: dict, summaries: list[ArticleSummaryResult]) -> dict:
    return validate_topic_payload(payload, report_topic_memberships(summaries))


def validate_topic_payload(payload: dict, expected: dict[str, list[int]]) -> dict:
    from .report_references import REFERENCE_VERSION, explicit_references
    import logging

    validated, issues = [], []
    items = payload.get("topic_insights", [])
    if not isinstance(items, list):
        items = []
        issues.append({"reason_code":"invalid_topic_list", "fallback":True, "foreign_indices":[]})
    for item in items:
        if not isinstance(item, dict):
            issues.append({"reason_code": "invalid_topic", "fallback": True, "foreign_indices": []})
            continue
        indices, label = item.get("paper_indices"), item.get("label")
        allowed = expected.get(label, []) if isinstance(label, str) else []
        refs, syntax = explicit_references(item.get("summary", ""))
        members_ok = (bool(allowed) and isinstance(indices, list)
                      and all(type(i) is int for i in indices) and sorted(indices) == sorted(allowed))
        foreign = sorted(refs - set(allowed))
        if members_ok and not foreign and not syntax:
            validated.append(item)
        else:
            issue = {"label": label, "allowed_indices": allowed, "foreign_indices": foreign,
                     "reason_code": "invalid_members" if not members_ok else "foreign_reference" if foreign else "malformed_reference",
                     "syntax": syntax, "fallback": True}
            issues.append(issue)
            logging.getLogger(__name__).warning("Report reference rejected: %s", issue)
    previous = payload.get("reference_validation", {}).get("issues", [])
    return {**payload, "topic_insights": validated,
            "reference_validation": {"version": REFERENCE_VERSION, "issues": previous + [i for i in issues if i not in previous]}}


def report_topic_prompt_lines(summaries: list[ArticleSummaryResult]) -> list[str]:
    return ["绑定主题与论文编号：", *[f"- {label}: paper_indices={indices}" for label, indices in report_topic_memberships(summaries).items()],
            "主题分析只能使用该组编号的论文，完整返回 paper_indices；不得借用其他组结论。"]
