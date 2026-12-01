from __future__ import annotations

import json
import re
from datetime import date
from sqlite3 import Row

from .models import ArticleSummaryResult
from .prompt_assets import render_prompt_asset, prompt_requirement_lines
from .research_preferences import UserPreferenceProfile
from .reporting_support import normalize_report_journal_name, report_topic_memberships, report_topic_prompt_lines
from .utils import clean_abstract_text, clean_title_text


ARTICLE_PROMPT_REQUIREMENTS = prompt_requirement_lines('article_prompt_requirements.md')

REPORT_PROMPT_REQUIREMENTS = prompt_requirement_lines('report_prompt_requirements.md')

DEEP_READ_PROMPT_REQUIREMENTS = prompt_requirement_lines('deep_read_prompt_requirements.md')

ARTICLE_ANALYSIS_REQUIRED_FIELDS = [
    "chinese_title",
    "tags",
    "body",
    "supplement",
    "recommendation",
    "one_sentence",
]

REPORT_ANALYSIS_REQUIRED_FIELDS = [
    "overview_bullets",
    "daily_suggestions",
    "preference_overview",
    "work_implication",
    "preference_paper_indices",
    "work_implication_paper_indices",
    "topic_insights",
    "journal_insights",
]

DEEP_READ_ANALYSIS_REQUIRED_FIELDS = [
    "chinese_title",
    "tags",
    "paper_type",
    "one_sentence_overview",
    "why",
    "how",
    "key_results",
    "contribution",
    "limitations",
    "reproducibility",
    "relation",
    "final_conclusion",
    "relation_to_my_work",
    "follow_up_questions",
    "needs_manual_review",
    "knowledge_position",
]

OLLAMA_DEEP_READ_EVIDENCE_V2_REQUIRED_FIELDS = [
    "research_problem",
    "introduction_gap",
    "method_chain",
    "hard_findings",
    "secondary_findings",
    "reasonable_inferences",
    "open_questions",
    "contribution_points",
    "limitations",
    "reproducibility_notes",
    "relation_to_my_work_evidence",
    "manual_review_points",
]


def _prepare_article_source_text_for_prompt(value: str, *, preserve_blocks: bool) -> str:
    if not preserve_blocks:
        return clean_abstract_text(value)
    lines = [re.sub(r"\s+", " ", line).strip() for line in str(value or "").splitlines()]
    return "\n".join(line for line in lines if line).strip()


def build_article_prompt(row: Row, user_preferences: UserPreferenceProfile, *, conserve_tokens: bool = True) -> str:
    cleaned_title = clean_title_text(str(row["title"] or ""))
    preference_lines: list[str] = []
    if user_preferences.priority_themes:
        preference_lines.append(f"用户重点：{'、'.join(user_preferences.priority_themes[:6])}。")
    if user_preferences.priority_alerts:
        preference_lines.append(f"优先提醒：{'；'.join(user_preferences.priority_alerts[:4])}。")
    source_kind = str(row["summary_source_kind"] or "").strip().lower() if "summary_source_kind" in row.keys() else ""
    full_text_kinds = {"html_full_text", "local_pdf_full_text", "downloaded_pdf", "provided_pdf"}
    source_label = {
        "html_full_text": "网页全文整理稿",
        "local_pdf_full_text": "本地PDF全文整理稿",
        "downloaded_pdf": "公开PDF全文整理稿",
        "provided_pdf": "本地PDF全文整理稿",
        "page_abstract": "网页摘要",
        "crossref_abstract": "Crossref摘要",
        "stored_abstract": "存量摘要",
        "openalex_abstract": "OpenAlex摘要",
        "semantic_scholar_abstract": "Semantic Scholar摘要",
        "arxiv_abstract": "arXiv摘要",
        "publisher_redirect_only": "出版商跳转页（未取得摘要或全文）",
    }.get(source_kind, "未标明")
    source_text = str(row["abstract"] or "")
    if not conserve_tokens and source_kind in full_text_kinds and "summary_full_text" in row.keys():
        source_text = str(row["summary_full_text"] or source_text)
    cleaned_source_text = _prepare_article_source_text_for_prompt(
        source_text,
        preserve_blocks=source_kind in full_text_kinds,
    )
    max_chars = 7000 if source_kind in full_text_kinds else 2200
    if conserve_tokens and len(cleaned_source_text) > max_chars:
        suffix = "\n..." if source_kind in full_text_kinds else " ..."
        cleaned_source_text = cleaned_source_text[:max_chars].rsplit(" ", 1)[0].strip() + suffix
    if source_kind and source_kind not in full_text_kinds:
        preference_lines.append("当前仅有摘要级资料，请把结论限定在摘要明确写出的内容。")
    elif source_kind in full_text_kinds:
        material_label = "从全文提取的证据整理稿" if conserve_tokens else "完整可用正文"
        preference_lines.append(f"当前已有全文级材料，来源文本是{material_label}，请优先根据文中明确写出的研究问题、数据、方法和结果概括。")
    topic_line = row["topic_labels"].replace(chr(10), ", ")
    return "\n".join(
        [
            "请为一篇空间物理相关论文生成中文文献卡片字段。",
            "要求：",
            *ARTICLE_PROMPT_REQUIREMENTS,
            "",
            *preference_lines,
            "",
            f"期刊：{row['source_name']}",
            f"日期：{row['published_date']}",
            f"题目：{cleaned_title}",
            f"作者：{row['authors'].replace(chr(10), ', ')}",
            f"主题标签：{topic_line or '未提供'}",
            f"资料来源：{source_label}",
            f"来源文本：{cleaned_source_text or '资料缺失'}",
        ]
    )


def build_report_prompt(
    report_date: date,
    summaries: list[ArticleSummaryResult],
    user_preferences: UserPreferenceProfile,
) -> str:
    blocks = [
        "请基于下面近7天已经完成的单篇空间物理论文总结，为周报生成中文分析。",
        "要求：",
        *REPORT_PROMPT_REQUIREMENTS,
        "",
        f"报告日期：{report_date.isoformat()}",
        f"论文数：{len(summaries)}",
        "",
        "当前用户研究偏好：",
    ]
    if user_preferences.research_focus:
        blocks.extend(f"- {item}" for item in user_preferences.research_focus[:6])
    if user_preferences.priority_alerts:
        blocks.append("特别提醒主题：")
        blocks.extend(f"- {item}" for item in user_preferences.priority_alerts[:8])
    from .report_evidence import evidence_prompt_lines
    blocks.extend(evidence_prompt_lines(summaries))
    blocks.extend(report_topic_prompt_lines(summaries))
    blocks.extend(["", "单篇总结清单："])
    for index, summary in enumerate(summaries, start=1):
        row = summary.row
        core_body = re.sub(r"\s+", " ", str(summary.body or "")).strip()
        if len(core_body) > 220:
            core_body = core_body[:220].rsplit(" ", 1)[0].strip() + " ..."
        tags = ", ".join(summary.tags[:8])
        blocks.extend(
            [
                f"[{index}] 期刊：{row['source_name']}",
                f"题目：{row['title']}",
                f"中文概括：{summary.chinese_title}",
                f"日期：{row['published_date']}",
                f"主题：{row['topic_labels'].replace(chr(10), ', ')}",
                f"标签：{tags}",
                f"核心信息：{summary.one_sentence} {core_body}".strip(),
                "",
            ]
        )
    blocks.extend(
        [
            "输出字段提醒：",
            "1. overview_bullets 用于客观概览。",
            "2. daily_suggestions 用于值得继续关注的事件、过程或方法趋势。",
            "3. preference_overview 单独对应“与当前工作相关的重点”，只写直接相关内容。",
            "4. work_implication 单独对应“对当前工作的可能启发”，写具体启发，不要重复上一字段。",
            "5. preference_paper_indices 用整数编号返回最能支撑 preference_overview 的论文序号。",
            "6. work_implication_paper_indices 用整数编号返回最能支撑 work_implication 的论文序号。",
        ]
    )
    return "\n".join(blocks)


def build_manual_article_prompt(row: Row) -> str:
    cleaned_title = clean_title_text(str(row["title"] or ""))
    topic_line = row["topic_labels"].replace(chr(10), "、")
    lines = [
        "任务：为这篇论文生成单篇中文文献卡片。",
        "你需要先自行尝试通过 DOI、网页或题目检索论文。",
        "如果本轮用户另外上传了 PDF，请优先以 PDF 为准。",
        "如果拿不到全文，允许退回摘要级总结，但必须在 supplement 中明确写出“仅基于摘要/元数据整理”，并在 tags 中加入“信息来源/仅摘要”。",
        "不要编造正文中不存在的机制、应用价值或定量结果。",
        "",
        "检索线索：",
        f"- 题目：{cleaned_title or '未提供'}",
        f"- DOI：{row['doi'] or '未提供'}",
        f"- 网页：{row['url'] or '未提供'}",
        f"- 期刊：{row['source_name'] or '未提供'}",
        f"- 日期：{row['published_date'] or '未提供'}",
        f"- 作者：{row['authors'].replace(chr(10), ', ') or '未提供'}",
        f"- 主题标签：{topic_line or '未提供'}",
        "",
        "输出要求补充：",
        "1. chinese_title 用简洁中文研究笔记风格，不直译。",
        "2. tags 用短标签，优先层级名词；闭集优先、实体优先、证据优先，不要写 对象/物理机制、对象/现象、对象/空间天气、对象/评估、对象/卫星 这类抽象概述标签。",
        "3. body 直接写研究对象、数据/方法和关键结果，不先写泛泛背景。",
        "4. recommendation 只给与阅读价值直接相关的建议，不扩写到无证据的应用前景。",
    ]
    return "\n".join(lines)


def build_manual_report_prompt(report_date: date, summaries: list[ArticleSummaryResult]) -> str:
    # Manual relay shares the exact summary evidence boundary and field contract.
    return "任务：基于已提供单篇总结生成人工中转周报。\n" + build_report_prompt(report_date, summaries, UserPreferenceProfile())


def _deep_read_preference_lines(user_preferences: UserPreferenceProfile, *, lead: str) -> list[str]:
    lines: list[str] = []
    if user_preferences.research_focus:
        lines.append(lead)
        lines.extend(f"- {item}" for item in user_preferences.research_focus[:6])
    return lines


def _deep_read_related_summary_lines(related_summary: dict[str, str] | None, *, lead: str) -> list[str]:
    lines: list[str] = []
    if related_summary:
        lines.extend(
            [
                lead,
                f"- 中文概括：{related_summary.get('chinese_title', '')}",
                f"- 标签：{related_summary.get('tags', '')}",
                f"- 概括：{related_summary.get('one_sentence', '')}",
            ]
        )
    return lines


def build_deep_read_prompt(
    metadata: dict[str, str],
    full_text: str,
    related_summary: dict[str, str] | None,
    user_preferences: UserPreferenceProfile,
    evidence_context: str = "",
) -> str:
    preference_lines: list[str] = []
    if user_preferences.research_focus:
        preference_lines.append("用户研究主线仅用于补充“和我已有工作的关系”，不要改写论文本身的研究目标、关键结果或新意：")
        preference_lines.extend(f"- {item}" for item in user_preferences.research_focus[:6])

    related_lines: list[str] = []
    if related_summary:
        related_lines.extend(
            [
                "已有单篇总结可作为辅助背景：",
                f"- 中文概括：{related_summary.get('chinese_title', '')}",
                f"- 标签：{related_summary.get('tags', '')}",
                f"- 概括：{related_summary.get('one_sentence', '')}",
            ]
        )

    introduction_excerpt = _extract_introduction_excerpt(full_text, max_chars=4200)
    introduction_lines: list[str] = []
    if introduction_excerpt:
        introduction_lines.extend(["Introduction / 引言相关内容：", introduction_excerpt, ""])
    evidence_lines: list[str] = []
    if evidence_context:
        evidence_lines.extend(
            [
                "Ollama 深度解读证据预分析（仅作为辅助提纲；最终结论仍必须回到全文核对）：",
                evidence_context.strip(),
                "",
            ]
        )

    return render_prompt_asset('build_deep_read_prompt.md', {
        'slot_0': DEEP_READ_PROMPT_REQUIREMENTS,
        'slot_1': preference_lines,
        'slot_2': _deep_read_metadata_lines(metadata),
        'slot_7': related_lines,
        'slot_8': introduction_lines,
        'slot_9': evidence_lines,
        'slot_10': full_text,
    })




def build_ollama_deep_read_evidence_prompt_v2(
    metadata: dict[str, str],
    full_text: str,
    related_summary: dict[str, str] | None,
    user_preferences: UserPreferenceProfile,
) -> str:
    preference_lines = _deep_read_preference_lines(
        user_preferences,
        lead="用户研究主线只用于判断“和我已有工作的关系”，不能改写论文本身的研究目标、结论或贡献：",
    )
    related_lines = _deep_read_related_summary_lines(
        related_summary,
        lead="已有单篇总结可作为辅助背景，但不能替代全文证据：",
    )
    return render_prompt_asset('build_ollama_deep_read_evidence_prompt_v2.md', {
        'slot_0': preference_lines,
        'slot_1': _deep_read_metadata_lines(metadata),
        'slot_6': related_lines,
        'slot_7': full_text,
    })


def build_ollama_deep_read_final_prompt_v2(
    metadata: dict[str, str],
    final_context: str,
    related_summary: dict[str, str] | None,
    user_preferences: UserPreferenceProfile,
    *,
    evidence_context: str,
) -> str:
    preference_lines = _deep_read_preference_lines(
        user_preferences,
        lead="用户研究主线仅用于“和我已有工作的关系”，不要把间接背景扩写成论文目标或硬结论：",
    )
    related_lines = _deep_read_related_summary_lines(
        related_summary,
        lead="已有单篇总结可作为辅助背景：",
    )
    return render_prompt_asset('build_ollama_deep_read_final_prompt_v2.md', {
        'slot_0': DEEP_READ_PROMPT_REQUIREMENTS,
        'slot_1': preference_lines,
        'slot_2': _deep_read_metadata_lines(metadata),
        'slot_7': related_lines,
        'slot_8': evidence_context.strip(),
        'slot_9': final_context,
    })


def build_ollama_deep_read_revision_prompt_v2(
    metadata: dict[str, str],
    current_payload: dict,
    issues: list[str],
    evidence_context: str,
    user_preferences: UserPreferenceProfile,
) -> str:
    preference_lines = _deep_read_preference_lines(
        user_preferences,
        lead="用户研究主线只用于修正“和我已有工作的关系”的边界：",
    )
    return render_prompt_asset('build_ollama_deep_read_revision_prompt_v2.md', {
        'slot_0': [f"- {issue}" for issue in issues],
        'slot_1': preference_lines,
        'slot_2': f"题目：{metadata.get('title', '')}",
        'slot_3': f"期刊：{metadata.get('journal', '')}",
        'slot_4': f"DOI：{metadata.get('doi', '')}",
        'slot_5': evidence_context.strip(),
        'slot_6': json.dumps(current_payload, ensure_ascii=False, indent=2),
    })


def build_manual_deep_read_prompt(
    metadata: dict[str, str],
    related_summary: dict[str, str] | None,
) -> str:
    lines = [
        "任务：为这篇论文生成中文深度解读。",
        "你需要优先通过 DOI、网页或题目自行检索全文；如果本轮用户另外上传了 PDF，请优先以 PDF 为准。",
        "如果无法可靠获得全文，不要假装完成深读。请在相关字段中明确写出“未能可靠获取全文，需用户提供 PDF 后再继续”。",
        "关键结果字段内部固定分成四段：硬结论、次级结论、合理推论、需进一步研究讨论的结论。",
        "“为什么做”直接写作者要解决的问题和引言中的空白，不要写“不是……而是……”。",
        "",
        "检索线索：",
        f"- 题目：{metadata.get('title', '') or '未提供'}",
        f"- DOI：{metadata.get('doi', '') or '未提供'}",
        f"- 网页：{metadata.get('url', '') or '未提供'}",
        f"- 期刊：{metadata.get('journal', '') or '未提供'}",
        f"- 日期：{metadata.get('published_date', '') or '未提供'}",
        f"- 作者：{metadata.get('authors', '') or '未提供'}",
    ]
    if related_summary:
        lines.extend(
            [
                "",
                "已有单篇总结可作为辅助线索，但不能替代你自己查全文：",
                f"- 中文概括：{related_summary.get('chinese_title', '') or '未提供'}",
                f"- 标签：{related_summary.get('tags', '') or '未提供'}",
                f"- 一句话总结：{related_summary.get('one_sentence', '') or '未提供'}",
            ]
        )
    return "\n".join(lines)


def structured_schema(name, properties, required=None):
    return {"name":name, "schema":{"type":"object", "properties":properties,
            "required":list(properties) if required is None else required, "additionalProperties":False}}


def text_array(minimum=None, maximum=None):
    spec = {"type":"array", "items":{"type":"string"}}
    if minimum is not None:
        spec["minItems"] = minimum
    if maximum is not None:
        spec["maxItems"] = maximum
    return spec


def build_deep_read_schema() -> dict:
    fields = {name:{"type":"string"} for name in DEEP_READ_ANALYSIS_REQUIRED_FIELDS}
    fields["tags"] = text_array(3, 10)
    return structured_schema("deep_read_analysis", fields)


def build_ollama_deep_read_evidence_schema_v2() -> dict:
    text_or_items = {"oneOf":[{"type":"string"}, text_array(1, 5)]}
    return structured_schema("ollama_deep_read_evidence_v2", {name:text_or_items for name in OLLAMA_DEEP_READ_EVIDENCE_V2_REQUIRED_FIELDS})


def build_article_schema() -> dict:
    fields = {name:{"type":"string"} for name in ARTICLE_ANALYSIS_REQUIRED_FIELDS}
    fields["tags"] = text_array(3, 8)
    return structured_schema("article_analysis", fields)


def build_report_schema(summaries: list[ArticleSummaryResult]) -> dict:
    from .report_evidence import SECTION_BUDGETS, claim_schema, import_context
    journals = sorted({normalize_report_journal_name(item.row["source_name"] or item.row["journal_title"]) for item in summaries})[:12]
    labels = list(report_topic_memberships(summaries))
    context = import_context(summaries)
    index = {"type":"integer", "minimum":1, "maximum":max(1,len(summaries))}
    topic = structured_schema("topic", {
        "label":{"type":"string", "enum":labels or ["暂无"]},
        "summary":{"type":"string"}, "paper_indices":{"type":"array", "items":index},
        "topic_id":{"type":"string"}, "member_ids":text_array(),
        "claims":{"type":"array", "minItems":1, "maxItems":3, "items":claim_schema()},
    })["schema"]
    journal = structured_schema("journal", {"journal":{"type":"string", "enum":journals or ["暂无"]}, "summary":{"type":"string"}})["schema"]
    section = structured_schema("section", {
        "section":{"type":"string", "enum":[key for key in context if not key.startswith("topic:")]},
        "claims":{"type":"array", "maxItems":max(SECTION_BUDGETS.values()), "items":claim_schema()},
    })["schema"]
    fields = {
        "overview_bullets":text_array(2,4), "daily_suggestions":text_array(2,4),
        "preference_overview":{"type":"string"}, "work_implication":{"type":"string"},
        "preference_paper_indices":{"type":"array", "items":index, "maxItems":4},
        "work_implication_paper_indices":{"type":"array", "items":index, "maxItems":4},
        "topic_insights":{"type":"array", "items":topic, "maxItems":min(6,len(labels)) if labels else 1},
        "journal_insights":{"type":"array", "items":journal, "maxItems":min(10,len(journals)) if journals else 1},
        "evidence_sections":{"type":"array", "items":section},
    }
    return {**structured_schema("report_analysis",fields), "reference_context":report_topic_memberships(summaries), "evidence_context":context}


def _extract_introduction_excerpt(text: str, *, max_chars: int = 4200) -> str:
    source = str(text or "").strip()
    if not source:
        return ""
    patterns = [
        r"(?ims)^(?:1\.\s*Introduction|Introduction)\s*$",
        r"(?ims)^(?:I\.\s*Introduction)\s*$",
    ]
    start_match = None
    for pattern in patterns:
        start_match = re.search(pattern, source)
        if start_match:
            break
    if not start_match:
        return ""
    tail = source[start_match.end():]
    end_patterns = [
        r"(?im)^\d+\.\s+[A-Z][A-Za-z0-9,()\\-–/& ]{2,90}$",
        r"(?im)^(Methods?|Data|Results?|Discussion|Conclusions?|Summary)\b",
    ]
    end_index = len(tail)
    for pattern in end_patterns:
        match = re.search(pattern, tail)
        if match:
            end_index = min(end_index, match.start())
    excerpt = clean_abstract_text(tail[:end_index])
    if len(excerpt) > max_chars:
        excerpt = excerpt[:max_chars].rsplit(" ", 1)[0].strip() + " ..."
    return excerpt.strip()


def _deep_read_metadata_lines(metadata):
    return [f"{label}：{metadata.get(key, '')}" for label,key in
            (("题目","title"),("期刊","journal"),("DOI","doi"),("作者","authors"),("发表日期","published_date"))]
