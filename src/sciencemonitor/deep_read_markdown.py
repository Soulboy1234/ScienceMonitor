from __future__ import annotations

import re
from pathlib import Path


DEEP_READ_TEMPLATE_VAR_RE = re.compile(r"{{\s*([A-Za-z_][A-Za-z0-9_]*)\s*}}")
REQUIRED_DEEP_READ_HEADINGS = [
    "# 论文深度阅读报告",
    "## 论文信息",
    "### 一句话总述",
    "## 论文详解",
    "### 为什么做",
    "### 如何做",
    "### 关键结果",
    "### 新意与贡献",
    "### 局限性",
    "### 可复现性",
    "### 与已有工作的关系",
    "## 总结",
    "### 最终结论",
    "### 补充信息",
]
DEEP_READ_TEMPLATE_REQUIRED_VARS = {
    "entry_line",
    "apa_citation",
    "title",
    "authors",
    "journal",
    "year",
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
    "timestamp",
}
LEGACY_DEEP_READ_PATTERNS = [
    (r"^文件名：", "正文顶部不应包含文件名行"),
    (r"^##\s+Research question$", "不应继续使用旧版英文标题 Research question"),
    (r"^##\s+Paper type$", "不应继续使用旧版英文标题 Paper type"),
    (r"^##\s+Core claims$", "不应继续使用旧版英文标题 Core claims"),
    (r"^##\s+Method summary$", "不应继续使用旧版英文标题 Method summary"),
    (r"^##\s+Evidence assessment$", "不应继续使用旧版英文标题 Evidence assessment"),
    (r"^##\s+Reproducibility$", "不应继续使用旧版英文标题 Reproducibility"),
    (r"^##\s+Limitations and Hidden Assumptions$", "不应继续使用旧版英文标题 Limitations and Hidden Assumptions"),
    (r"^##\s+Related Work and Novelty$", "不应继续使用旧版英文标题 Related Work and Novelty"),
    (r"^##\s+Practical Takeaway$", "不应继续使用旧版英文标题 Practical Takeaway"),
    (r"^##\s+Confidence Level$", "不应继续使用旧版英文标题 Confidence Level"),
    (r"^##\s+标签（Tags）$", "不应继续使用旧版标签章节"),
    (r"目录归档建议", "不应继续输出目录归档建议区块"),
    (r"证据范围", "不应继续把证据范围作为正式报告区块"),
]
DEEP_READ_REVIEW_MAX_PASSES = 3
KEY_RESULT_LABELS = ("硬结论", "次级结论", "合理推论", "需进一步研究讨论的结论")
NUMBERED_MARKER_RE = r"(?:\d+[．、)）]|\d+\.(?!\d))"

def _normalize_deep_read_text(value: str) -> str:
    text = (value or "").strip().replace("\r\n", "\n").replace("\r", "\n")
    text = re.sub(r"([A-Za-z\u4e00-\u9fff])\s*\n-\s*([A-Za-z0-9\u4e00-\u9fff])", r"\1-\2", text)
    text = re.sub(r"(?<![\d.])(?:\d[ \t]*\n[ \t]*){2,}\d(?=\.\d)",lambda m:re.sub(r"\s","",m[0]),text)
    text = re.sub(r"([A-Za-z]{2,})\s*\n\s*([A-Za-z]{2,})", r"\1 \2", text)
    text = re.sub(r"[ \t]+", " ", text)
    text = text.replace("‘", "“").replace("’", "”")
    text = re.sub(r"'([^'\n]{1,80})'", r"“\1”", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def _normalize_one_sentence_overview(value: str) -> str:
    text = _normalize_deep_read_text(value)
    text = re.sub(r"^这篇文章的目标是本文\s*", "这篇文章的目标是", text)
    if text.startswith("本文"):
        text = f"这篇文章的目标是{text[2:].lstrip('：:，, ')}"
    text = re.sub(r"^这个文章", "这篇文章", text)
    if text and not re.match(r"^(这篇文章|作者)", text):
        text = f"这篇文章的目标是{text}"
    return text.strip()


def _normalize_goal_text(value: str, *, tags: list[str]) -> str:
    text = _normalize_structured_deep_read_text(value)
    if text:
        first_line, separator, remainder = text.partition("\n")
        normalized_first_line = first_line.strip()
        normalized_first_line = re.sub(r"^(作者研究的目标是|这篇文章的目标是)\s*", "", normalized_first_line)
        if normalized_first_line and not normalized_first_line.startswith("作者要解决的问题是"):
            normalized_first_line = f"作者要解决的问题是：{normalized_first_line.lstrip('：:，, ')}"
        normalized_first_line = re.sub(
            r"^作者要解决的问题是：(?:作者|这篇文章)(?:希望|想|试图)?回答(?:的)?(?:问题)?[:：]?\s*",
            "作者要解决的问题是：",
            normalized_first_line,
        )
        normalized_first_line = re.sub(r"^作者要解决的问题是：\s*[:：]\s*", "作者要解决的问题是：", normalized_first_line)
        text = normalized_first_line if not separator else f"{normalized_first_line}\n{remainder.strip()}"
    return text.strip()


def _normalize_key_results_text(value: str) -> str:
    unknown = "未分类结果（待复核）"
    label_pattern = "|".join(re.escape(label) for label in (*KEY_RESULT_LABELS,unknown))
    # Preserve the role of a numbered claim before the general list formatter sees it.
    text = re.sub(rf"(?m)^[ \t]*(?:{NUMBERED_MARKER_RE}|[-*])[ \t]*(?:\*\*)?({label_pattern})(?:\*\*)?[:：](?:\*\*)?[ \t]*(?=\S)",
                  r"\1：\n1. ", value or "")
    text = re.sub(rf"(?m)^[ \t]*(?:{NUMBERED_MARKER_RE}|[-*])[ \t]*(?:\*\*)?({label_pattern})(?:\*\*)?[:：]?(?:\*\*)?[ \t]*$",
                  r"\1：",text)
    text = _normalize_structured_deep_read_text(text)
    text = re.sub(rf"(?m)^#+\s*({label_pattern})\s*$", r"\1：", text)
    text = re.sub(rf"(?m)^({label_pattern})[:：]\s*(?=\S)", r"\1：\n", text)

    sections: dict[str, list[str]] = {label: [] for label in KEY_RESULT_LABELS}
    unassigned: list[str] = []
    current_label: str | None = None
    for raw_line in text.splitlines():
        stripped = raw_line.strip()
        if not stripped:
            continue
        label_match = re.fullmatch(rf"(?:#+\s*)?({label_pattern})[:：]?", stripped)
        if label_match:
            current_label = label_match.group(1)
            continue
        if current_label and current_label!=unknown:
            sections[current_label].append(stripped)
        elif current_label is None and re.match(rf"^(?:{NUMBERED_MARKER_RE}\s*)?(?:最硬的(?:结论|结果)|硬结论)(?:是|为)",stripped):
            sections["硬结论"].append(stripped)
        else:
            unassigned.append(stripped)

    blocks = []
    if unassigned:
        # Preserve numbering so cross-references to ungraded claims remain valid.
        blocks.append(f"#### {unknown}\n" + "\n".join(unassigned))
    for label in KEY_RESULT_LABELS:
        body = "\n".join(sections[label])
        blocks.append(f"#### {label}\n{_format_key_result_items(body)}")
    return "\n\n".join(blocks).strip()


def _format_key_result_items(value: str) -> str:
    text = _normalize_structured_deep_read_text(value)
    text = re.sub(r"(?m)^[-*•][ \t]+(?=\S)","1. ",text)
    if text and not re.match(NUMBERED_MARKER_RE,text):
        text="1. "+text
    items = [item for item in _extract_numbered_items(text) if not _is_placeholder_key_result_item(item)]
    if not items:
        fallback = " ".join(line.strip() for line in text.splitlines() if line.strip()).strip()
        if fallback and not _is_placeholder_key_result_item(fallback):
            items = [fallback]
    if not items:
        return ""
    return _render_numbered_items(items)


def _is_placeholder_key_result_item(text: str) -> bool:
    stripped = re.sub(rf"^\s*{NUMBERED_MARKER_RE}\s*", "", str(text or "").strip())
    normalized = re.sub(r"\s+", "", stripped)
    return normalized in {
        "未提取到明确条目。",
        "未提取到明确条目",
        "无明确条目。",
        "无明确条目",
        "没有明确条目。",
        "没有明确条目",
    }


def _normalize_contribution_text(value: str) -> str:
    text = _normalize_structured_deep_read_text(value)
    return text.strip()


def _normalize_relation_text(value: str) -> str:
    text = _normalize_structured_deep_read_text(value)
    compact = re.sub(r"[。.\s]+$", "", re.sub(r"\s+", "", text))
    if compact in {"直接相关", "间接相关", "弱相关", "不相关"}:
        return (
            f"{compact}。模型只给出了关系等级，未充分展开它相对已有工作的承接或差异；"
            "需要结合引言、相关工作和方法对比进一步复核。"
        )
    return text


def _normalize_structured_deep_read_text(value: str) -> str:
    text = _normalize_deep_read_text(value)
    for index, chinese in enumerate("一二三四五六七八九十", start=1):
        text = re.sub(rf"(?:(?<=^)|(?<=[。；]))\s*第{chinese}[，、]\s*", f"\n{index}. ", text)
    text = text.replace("合理解释：", "合理推论：")
    text = text.replace("合理解释:", "合理推论：")
    text = text.replace("需要进一步讨论/证明：", "需进一步研究讨论的结论：")
    text = text.replace("需要进一步讨论/证明:", "需进一步研究讨论的结论：")
    text = text.replace("仍需保留的部分：", "需进一步研究讨论的结论：")
    text = text.replace("仍需保留的部分:", "需进一步研究讨论的结论：")
    text = re.sub(rf"(?<!^)(?<!\n)({'|'.join(KEY_RESULT_LABELS)})[:：]", r"\n\1：", text)
    text = re.sub(rf"(?:(?<=^)|(?<=\n))({'|'.join(KEY_RESULT_LABELS)})[:：]\s*(?={NUMBERED_MARKER_RE})", r"\1：\n", text)
    text = re.sub(r"(?<=[。；])(?=(?:硬结论|次级结论|合理推论|需进一步研究讨论的结论)[:：])", "\n", text)
    text = re.sub(rf"(?<=[。！？；：])(?={NUMBERED_MARKER_RE})", "\n", text)
    text = re.sub(rf"([。；：])\s+(?=(?:{NUMBERED_MARKER_RE}|[-*])\s*)", r"\1\n", text)
    text = re.sub(r"(?:(?<=^)|(?<=\n))(\d+)(?:[．、)）]|\.(?!\d))\s*", r"\1. ", text)
    text = re.sub(r"(?<=[。！？；])(?=(?:整体看|总体看))", "\n", text)
    lines = [line.rstrip() for line in text.splitlines()]
    normalized_lines: list[str] = []
    previous_was_list = False
    for line in lines:
        stripped = line.strip()
        is_list_item = bool(re.match(r"^(?:(?:\d+[．、)）]|\d+\.(?!\d))\s+|[-*]\s+)", stripped))
        if not stripped:
            continue
        if not is_list_item and previous_was_list and normalized_lines and normalized_lines[-1] != "":
            normalized_lines.append("")
        normalized_lines.append(stripped)
        previous_was_list = is_list_item
    text = "\n".join(normalized_lines)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def _normalize_relation_to_my_work_text(value: str, *, tags: list[str]) -> str:
    text = _normalize_structured_deep_read_text(value)
    return text or "研究关联信息不足，需人工复核。"


def _extract_numbered_items(text: str) -> list[str]:
    items: list[str] = []
    current: list[str] = []
    for raw_line in text.splitlines():
        stripped = raw_line.strip()
        if not stripped:
            continue
        if re.match(r"^(?:\d+[．、)）]|\d+\.(?!\d))\s+", stripped):
            if current:
                items.append(" ".join(current).strip())
            current = [re.sub(r"^(?:\d+[．、)）]|\d+\.(?!\d))\s+", "", stripped, count=1).strip()]
            continue
        if current:
            current.append(stripped)
    if current:
        items.append(" ".join(current).strip())
    return items


def _render_numbered_items(items: list[str]) -> str:
    return "\n".join(f"{index}. {item}" for index, item in enumerate(items, start=1))


def _validate_deep_read_markdown(markdown: str, *, is_output_note: bool) -> list[str]:
    issues: list[str] = []
    lines = markdown.splitlines()
    if lines and lines[0].startswith("文件名："):
        issues.append("正文顶部不应包含文件名行")
    for heading in REQUIRED_DEEP_READ_HEADINGS:
        if heading not in markdown:
            issues.append(f"缺少模板要求的区块：{heading}")
    for pattern, message in LEGACY_DEEP_READ_PATTERNS:
        if re.search(pattern, markdown, flags=re.MULTILINE):
            issues.append(message)
    if not is_output_note and re.search(r"\[\[log/real_case_eval/.*\|(PDF|单篇总结)\]\]", markdown):
        issues.append("评测输出仍使用了生产态 Obsidian 链接")
    return issues


def _run_deep_read_review_loop(markdown: str, *, tags: list[str]) -> tuple[str, list[str]]:
    reviewed = markdown
    for _ in range(DEEP_READ_REVIEW_MAX_PASSES):
        fixed = _autofix_deep_read_markdown(reviewed, tags=tags)
        issues = _audit_deep_read_markdown(fixed, tags=tags)
        if not issues:
            return fixed, []
        if fixed == reviewed:
            return fixed, issues
        reviewed = fixed
    return reviewed, _audit_deep_read_markdown(reviewed, tags=tags)


def _autofix_deep_read_markdown(markdown: str, *, tags: list[str]) -> str:
    fixed = markdown
    fixed = _rewrite_section_body(fixed, "### 一句话总述", _normalize_one_sentence_overview)
    fixed = _rewrite_section_body(fixed, "### 为什么做", lambda body: _normalize_goal_text(body, tags=tags))
    fixed = _rewrite_section_body(fixed, "### 如何做", _normalize_structured_deep_read_text)
    fixed = _rewrite_section_body(
        fixed,
        "### 关键结果",
        _normalize_key_results_text,
        next_heading="### 新意与贡献",
    )
    fixed = _rewrite_section_body(fixed, "### 新意与贡献", _normalize_contribution_text)
    fixed = _rewrite_section_body(fixed, "### 局限性", _normalize_structured_deep_read_text)
    fixed = _rewrite_section_body(fixed, "### 可复现性", _normalize_structured_deep_read_text)
    fixed = _rewrite_section_body(fixed, "### 与已有工作的关系", _normalize_relation_text)
    fixed = _rewrite_section_body(fixed, "### 最终结论", _normalize_structured_deep_read_text)
    fixed = _rewrite_bullet_value(
        fixed,
        "- 和我已有工作的关系：",
        lambda body: _normalize_relation_to_my_work_text(body, tags=tags),
    )
    fixed = _rewrite_bullet_value(fixed, "- 后续值得追踪的问题：", _normalize_structured_deep_read_text)
    fixed = _rewrite_bullet_value(fixed, "- 需要人工复核的点：", _normalize_structured_deep_read_text)
    fixed = _rewrite_bullet_value(fixed, "- Obsidian 索引挂接：", lambda body: body.strip())
    return fixed.strip() + "\n"


def _audit_deep_read_markdown(markdown: str, *, tags: list[str]) -> list[str]:
    issues: list[str] = []
    why = _extract_section_body(markdown, "### 为什么做")
    if why:
        if re.search(r"[。；：](?=\d+[.．、)])", why):
            issues.append("“为什么做”中的编号列表未换行")
        if not why.startswith("作者要解决的问题是："):
            issues.append("“为什么做”没有用直接问题陈述开头")
    key_results = _extract_section_body(markdown, "### 关键结果", next_heading="### 新意与贡献")
    if key_results and re.search(r"(?m)^###\s+(硬结论|次级结论|合理推论|需进一步研究讨论的结论)\s*$", key_results):
        issues.append("“关键结果”中的次级标题层级仍然过高")
    for label in KEY_RESULT_LABELS:
        if key_results and f"#### {label}" not in key_results:
            issues.append(f"“关键结果”缺少四级标题：{label}")
    if key_results and re.search(rf"(?m)^####[ \t]+(?:{'|'.join(KEY_RESULT_LABELS)})[ \t]*{NUMBERED_MARKER_RE}", key_results):
        issues.append("“关键结果”四级标题后的编号未换行")
    if key_results and re.search(rf"[。！？；：](?={NUMBERED_MARKER_RE})", key_results):
        issues.append("“关键结果”中的编号列表未换行")
    if key_results and re.search(r"未提取到明确条目|无明确条目|没有明确条目", key_results):
        issues.append("“关键结果”仍包含占位条目")
    supplement = _extract_section_body(markdown, "### 补充信息", next_heading=None)
    if supplement and re.search(r"(?m)^- [^\n]+：[ \t]*\S", supplement):
        issues.append("“补充信息”中的小标题后正文未换行")
    if supplement and re.search(rf"[。；：](?={NUMBERED_MARKER_RE})", supplement):
        issues.append("“补充信息”中的编号列表未换行")
    relation = _extract_section_body(markdown, "### 与已有工作的关系", next_heading="## 总结")
    if relation and re.fullmatch(r"(?:直接相关|间接相关|弱相关|不相关)[。.]?", relation.strip()):
        issues.append("“与已有工作的关系”只有关系等级，缺少解释")
    return issues


def _extract_section_body(markdown: str, heading: str, *, next_heading: str | None = None) -> str:
    if next_heading:
        pattern = re.compile(rf"(?ms)^{re.escape(heading)}\n(.*?)(?=^{re.escape(next_heading)}\n|^----\s*$|\Z)")
    else:
        pattern = re.compile(rf"(?ms)^{re.escape(heading)}\n(.*?)(?=^###\s|^##\s|^----\s*$|\Z)")
    match = pattern.search(markdown)
    if not match:
        return ""
    return match.group(1).strip()


def _rewrite_section_body(markdown: str, heading: str, transform, *, next_heading: str | None = None) -> str:
    if next_heading:
        pattern = re.compile(rf"(?ms)^({re.escape(heading)}\n)(.*?)(?=^{re.escape(next_heading)}\n|^----\s*$|\Z)")
    else:
        pattern = re.compile(rf"(?ms)^({re.escape(heading)}\n)(.*?)(?=^###\s|^##\s|^----\s*$|\Z)")
    match = pattern.search(markdown)
    if not match:
        return markdown
    replacement = match.group(1) + transform(match.group(2).strip()).strip() + "\n\n"
    return markdown[: match.start()] + replacement + markdown[match.end() :]


def _rewrite_bullet_value(markdown: str, bullet_heading: str, transform) -> str:
    pattern = re.compile(rf"(?ms)^({re.escape(bullet_heading)}\n)(.*?)(?=^- [^\n]+：\n|^----\s*$|\Z)")
    match = pattern.search(markdown)
    if not match:
        return markdown
    replacement = match.group(1) + transform(match.group(2).strip()).strip() + "\n\n"
    return markdown[: match.start()] + replacement + markdown[match.end() :]


def _load_deep_read_template(template_path: Path) -> str:
    template_text = template_path.read_text(encoding="utf-8")
    _validate_deep_read_template(template_text, template_path)
    return template_text


def _validate_deep_read_template(template_text: str, template_path: Path) -> None:
    missing_markers = [marker for marker in REQUIRED_DEEP_READ_HEADINGS if marker not in template_text]
    if "记录时间戳:" not in template_text:
        missing_markers.append("记录时间戳:")
    if missing_markers:
        joined = "、".join(missing_markers)
        raise ValueError(f"Deep read template missing required markers in {template_path}: {joined}")

    found_vars = set(DEEP_READ_TEMPLATE_VAR_RE.findall(template_text))
    missing_vars = sorted(DEEP_READ_TEMPLATE_REQUIRED_VARS - found_vars)
    if missing_vars:
        joined = ", ".join(missing_vars)
        raise ValueError(f"Deep read template missing required placeholders in {template_path}: {joined}")


def _render_deep_read_template(template_text: str, context: dict[str, str]) -> str:
    def replace(match: re.Match[str]) -> str:
        key = match.group(1)
        if key not in context:
            raise ValueError(f"Deep read template placeholder has no context value: {key}")
        return str(context[key])

    rendered = DEEP_READ_TEMPLATE_VAR_RE.sub(replace, template_text)
    if not rendered.endswith("\n"):
        rendered += "\n"
    return rendered
