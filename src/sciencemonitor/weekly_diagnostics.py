"""Public-facing diagnostics. Never render request URLs, stack traces or cookies."""
import re
from .weekly_chrome import BROWSER_REASONS


def source_error(exc):
    message = str(exc)
    if isinstance(exc, TimeoutError) or "timed out" in message.lower() or "TimeoutError" in message:
        return "抓取超时"
    status = re.search(r"HTTP(?:Error: HTTP Error| Error)? (\d{3})\b", message)
    if status:
        return "抓取失败，HTTP " + status[1]
    if "URLError" in message or isinstance(exc, ConnectionError):
        return "抓取失败，无法连接来源"
    return "抓取失败，" + type(exc).__name__


def source_messages(details):
    messages = []
    for d in details:
        if d.get("error"):
            messages.append(f"{d['journal']} · {d['error']}")
        elif d.get("capped"):
            messages.append(f"{d['journal']} · 已达上限 {d['received']}/{d['limit']} 条，解析 {d['parsed']} 条，筛选保留 {d['retained']} 篇")
    return messages


def add_update_diagnostics(lines, stats, update):
    if not update:
        lines.insert(1, "- 本轮未执行抓取，使用已有入库记录。")
        return
    details = getattr(update, "source_details", [])
    count = sum(bool(d["error"]) for d in details) if details else update.error_count
    stats.update(fetched_count=update.fetched_count, kept_count=update.kept_count,
                 source_errors=count, capped_sources=list(update.capped_sources), source_details=details)
    lines.insert(1, f"- 本轮抓取候选 {update.fetched_count} 篇，筛选去重保留 {update.kept_count} 篇，"
                    f"{len(update.capped_sources)} 个来源达到上限，{count} 个来源失败。")
    if update.error_count > count:
        lines.insert(2, "- 入库时还发现论文身份冲突，请检查 paper_conflicts。")
    if details:
        lines.extend(["", "#### 各来源抓取明细", "上限按筛选前的原始记录计算。去重按最终保留记录的来源归属统计。", "",
                      "| 期刊 | 返回 / 上限 | 解析 | 筛选保留 | 去重后 | 状态 |", "| --- | ---: | ---: | ---: | ---: | --- |"])
        for d in details:
            name = d["journal"].replace("|", "｜")
            if d["error"]:
                lines.append(f"| {name} | — / {d['limit']} | — | — | — | {d['error']} |")
            else:
                status = "达到上限" if d["capped"] else "完成"
                lines.append(f"| {name} | {d['received']} / {d['limit']} | {d['parsed']} | {d['retained']} | {d['unique']} | {status} |")


def report_counts(stats):
    return (f"总结可用 {stats.get('summarized_count', 0)} 篇，已生成待复核 {stats.get('review_pending_count', 0)} 篇，"
            f"分析未完成 {stats.get('skipped_summary_count', 0)} 篇，材料缺失 {stats.get('missing_source_count', 0)} 篇。")


def browser_lines(results, notes, stats):
    from .report_review_notes import material_type
    final = {}
    for note in notes:
        row = dict(note.row)
        key = str(row.get("doi") or row.get("fingerprint") or row["title"]).strip().lower()
        final[key] = (material_type(note), note.analysis_coverage)
    counts = dict(downloaded=0, verified=0, complete=0)
    rows = []
    for key, info in results.items():
        success = info["reason"] == "available"
        counts["downloaded"] += bool(info.get("downloaded", success))
        counts["verified"] += success
        material, coverage = final.get(key, ("", ""))
        counts["complete"] += success and material == "full_text" and coverage == "complete"
        source = {"full_text": "全文", "abstract": "仅摘要", "unknown": "来源待核"}.get(material, "无笔记")
        if success and material == "abstract":
            source = "全文分析未完成，保留原摘要笔记"
        prior = BROWSER_REASONS.get(info.get("ordinary_reason"))
        detail = f"常规获取{prior} · " if prior else ""
        rows.append(f"- {key} · {detail}{info['host'] or 'Chrome'} · {BROWSER_REASONS[info['reason']]} · {source}")
    stats["browser_counts"] = counts
    return ["### Chrome 补取全文",
            f"共 {len(results)} 篇进入补取流程，含冷却跳过。下载返回文件 {counts['downloaded']} 篇，"
            f"通过全文校验 {counts['verified']} 篇，完成全文分析 {counts['complete']} 篇。", "", *rows]
