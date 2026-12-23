from __future__ import annotations

import html
from datetime import datetime
from pathlib import Path
from urllib.parse import urlencode

from .config import output_root
from .config_ui_markdown import render_obsidian_markdown_file


def render_latest_result_card(
    project: Path,
    title: str,
    path_value: str,
    empty_text: str,
    *,
    result_key: str = "",
    ui_token: str = "",
) -> str:
    content = render_latest_result_content(project, path_value, empty_text, ui_token=ui_token)
    result_attrs = ""
    panel_attr = ""
    if result_key:
        panel_attr = f' data-ui-panel="latest-{html.escape(result_key).replace("_", "-")}"'
        result_attrs = (
            f' data-latest-result-body="{html.escape(result_key)}"'
            f' data-latest-result-path="{html.escape(str(path_value or ""))}"'
            f' data-latest-result-revision="{html.escape(result_file_revision(path_value))}"'
        )
    return f"""
      <section class="panel span-12"{panel_attr}>
        <div class="panel-header">
          <div><h3>{html.escape(title)}</h3></div>
        </div>
        <div class="panel-body"{result_attrs}>
          {content}
        </div>
      </section>"""


def render_latest_result_content(project: Path, path_value: str, empty_text: str, *, ui_token: str = "") -> str:
    if not path_value:
        return f'<p class="muted">{html.escape(empty_text)}</p>'
    return _render_file_summary(project, Path(path_value), ui_token=ui_token)


def result_file_revision(path_value: str) -> str:
    if not path_value:
        return ""
    path = Path(path_value)
    if not path.exists() or not path.is_file():
        return ""
    stat = path.stat()
    return f"{stat.st_mtime_ns}:{stat.st_size}"


def render_weekly_report_status_card(report_job: object) -> str:
    if not isinstance(report_job, dict) or not report_job:
        body = '<div class="status-check-item" data-weekly-report-status-body><strong>未运行</strong><p>当前没有正在执行的周报任务。</p></div>'
    else:
        status_class = _weekly_report_status_class(report_job)
        message = str(report_job.get("message", "") or "暂无状态信息。")
        step = str(report_job.get("step", "") or "处理中")
        metric_groups_html = _render_weekly_report_metric_groups(report_job)
        current_source = str(report_job.get("current_journal") or report_job.get("current_source") or "") if str(report_job.get("stage", "") or "") == "fetching" else ""
        operation_context_html = _render_weekly_operation_context(current_source, message)
        message_html = "" if current_source else f'<p class="status-message">{html.escape(message)}</p>'
        current = _current_summary_label(report_job)
        if current:
            message_html = (f'<p class="status-message status-current-paper"><span>{html.escape(message)}</span>'
                            f'<span>当前单篇：{html.escape(current)}</span></p>')
        body = (
            f'<div class="{status_class}" data-weekly-report-status-body>'
            f'<strong class="status-step">{html.escape(step)}</strong>'
            f"{operation_context_html}"
            f"{message_html}"
            f"{metric_groups_html}"
            f"</div>"
        )
    diagnostics = _render_source_failure_host_details(report_job if isinstance(report_job, dict) else {})
    return f"""
      <section class="panel span-12" data-weekly-report-status-root data-ui-panel="weekly-report-status">
        <div class="panel-header">
          <div><h3>周报运行状态</h3></div>
        </div>
        <div class="panel-body">
          <div class="status-check-list">
            {body}
          </div>
          {diagnostics}
        </div>
      </section>"""


def render_deep_read_status_card(deep_read_job: object) -> str:
    if not isinstance(deep_read_job, dict) or not deep_read_job:
        body = '<div class="status-check-item" data-deep-read-status-body><strong>未运行</strong><p>当前没有正在执行的深度解读任务。</p></div>'
    else:
        status_class = _deep_read_status_class(deep_read_job)
        message = str(deep_read_job.get("message", "") or "暂无状态信息。")
        step = str(deep_read_job.get("step", "") or "处理中")
        metric_text = " · ".join(_deep_read_metrics(deep_read_job))
        current_pdf_html = _optional_status_line("当前 PDF", str(deep_read_job.get("current_pdf", "") or ""))
        body = (
            f'<div class="{status_class}" data-deep-read-status-body>'
            f"<strong>{html.escape(step)}</strong>"
            f"<p>{html.escape(message)}</p>"
            f"{f'<p>{html.escape(metric_text)}</p>' if metric_text else ''}"
            f"{current_pdf_html}"
            f"</div>"
        )
    return f"""
      <section class="panel span-12" data-deep-read-status-root data-ui-panel="deep-read-status">
        <div class="panel-header">
          <div><h3>深度解读运行状态</h3></div>
        </div>
        <div class="panel-body">
          <div class="status-check-list">
            {body}
          </div>
        </div>
      </section>"""


def _weekly_report_status_class(report_job: dict) -> str:
    status = str(report_job.get("status", "") or "")
    return {
        "running": "status-check-item",
        "success": "status-check-item ok",
        "paused_quota": "status-check-item ok",
        "paused_timeout": "status-check-item ok",
        "error": "status-check-item error",
    }.get(status, "status-check-item")


def _deep_read_status_class(deep_read_job: dict) -> str:
    status = str(deep_read_job.get("status", "") or "")
    return {
        "running": "status-check-item",
        "success": "status-check-item ok",
        "paused_quota": "status-check-item ok",
        "paused_timeout": "status-check-item ok",
        "error": "status-check-item error",
    }.get(status, "status-check-item")


def _current_summary_label(report_job: dict) -> str:
    if report_job.get("stage") not in (None, "", "summary_generation") or report_job.get("status") not in (None, "", "running"):
        return ""
    title = str(report_job.get("summary_current_title", "") or "")
    journal = str(report_job.get("summary_current_journal", "") or "")
    if journal and title.startswith(f"{journal} · "):
        return title
    if journal and title:
        return f"{journal} · {title}"
    return title


def _weekly_report_metric_groups(report_job: dict) -> list[dict[str, object]]:
    run_stats = _report_run_stats(report_job)
    summary_success, summary_problem = _summary_metrics(report_job, run_stats["results"])
    material_success, material_problem = _material_metrics(run_stats["sources"], run_stats["coverage"])
    request_success, request_problem = _request_metrics(run_stats["actions"], run_stats["failures"])
    groups: list[dict[str, object]] = []
    _append_metric_group(groups, "任务概况", "任务身份、耗时和期刊来源处理进度。", _task_metrics(report_job))
    _append_metric_group(groups, "采集与筛选", "候选元数据经过范围筛选后如何进入本轮周报。", _collection_metrics(report_job))
    _append_split_metric_group(
        groups, "单篇总结结果", "左右两侧合计为本轮论文结果；“分析未完成”是失败的子集。",
        "成功输出", "复用、新建和更新是互斥的成功归属。", summary_success,
        "失败与未完成", "失败和待处理是互斥结果；带“失败中”的项目不可再次相加。", summary_problem,
    )
    _append_split_metric_group(
        groups, "材料来源与分析覆盖", "材料来源和分析覆盖是两个独立维度，请分别阅读，不要跨维度相加。",
        "可用与完整", "左侧包含可用材料及正常完成的覆盖状态。", material_success,
        "缺失与未完成", "右侧包含材料异常及未完成或未知的覆盖状态。", material_problem,
    )
    _append_metric_group(groups, "模型与本轮动作", "模型配置和本轮实际发生的高成本操作。", _model_metrics(report_job, run_stats["actions"]))
    _append_split_metric_group(
        groups, "来源请求结果与诊断", "实际请求等于正常访问加请求失败；冷却跳过没有发出请求，单独放在右侧。",
        "正常访问", "左侧显示真正发出的请求及其中成功返回的部分。", request_success,
        "失败与未发出", "右侧显示请求失败、失败原因和冷却跳过。", request_problem,
    )
    return groups


def _report_run_stats(report_job: dict) -> dict[str, dict]:
    run_stats = report_job.get("run_stats") if isinstance(report_job.get("run_stats"), dict) else {}
    return {
        "results": run_stats.get("results") if isinstance(run_stats.get("results"), dict) else {},
        "sources": run_stats.get("sources") if isinstance(run_stats.get("sources"), dict) else {},
        "actions": run_stats.get("actions") if isinstance(run_stats.get("actions"), dict) else {},
        "coverage": run_stats.get("coverage") if isinstance(run_stats.get("coverage"), dict) else {},
        "failures": run_stats.get("source_failures") if isinstance(run_stats.get("source_failures"), dict) else {},
    }


def _task_metrics(report_job: dict) -> list[tuple[str, str, str]]:
    metrics: list[tuple[str, str, str]] = []
    _append_metric(metrics, "运行时长", _format_duration_seconds(report_job.get("elapsed_seconds")), "从本次任务启动到当前状态累计经过的时间。")
    status = str(report_job.get("status", "") or "")
    if status == "paused_quota":
        _append_metric(metrics, "暂停原因", "等待额度恢复", "模型额度不足；已完成结果会保留，恢复后可继续。")
    if status == "paused_timeout":
        _append_metric(metrics, "暂停原因", "本地模型超时", "单次模型调用超过配置时限，可调大超时后继续。")
    source_total = int(report_job.get("source_total", 0) or 0)
    if source_total:
        _append_metric(metrics, "来源进度", f"{int(report_job.get('source_index', 0) or 0)}/{source_total}", "已处理的期刊来源数 / 本轮计划处理的来源总数，不是论文数量。")
    run_id = str(report_job.get("run_id", "") or "")
    if run_id:
        _append_metric(metrics, "运行 ID", run_id[:12], "本次任务的唯一标识，用于在运行事件日志中定位问题。")
    heartbeat = str(report_job.get("heartbeat_at", "") or "")
    if heartbeat:
        _append_metric(metrics, "最后心跳", _format_local_timestamp(heartbeat), "后台任务最后一次确认仍在工作的本地时间。")
    return metrics


def _collection_metrics(report_job: dict) -> list[tuple[str, str, str]]:
    metrics: list[tuple[str, str, str]] = []
    values = (
        ("已抓取", "fetched_count", "各期刊返回的候选元数据数量，尚未经过最终范围筛选。"),
        ("已保留", "kept_count", "候选中通过范围、相关性和去重后写入数据库的论文数量。"),
        ("周报论文", "paper_count", "当前统计窗口最终进入周报清单的论文数量。"),
        ("期刊数", "journal_count", "当前周报清单实际覆盖的期刊数量。"),
    )
    for label, key, help_text in values:
        value = int(report_job.get(key, 0) or 0)
        if value:
            _append_metric(metrics, label, value, help_text)
    return metrics


def _summary_metrics(report_job: dict, results: dict) -> tuple[list[tuple[str, str, str]], list[tuple[str, str, str]]]:
    success: list[tuple[str, str, str]] = []
    problem: list[tuple[str, str, str]] = []
    if results:
        reused = int(results.get("reused", 0) or 0)
        created = int(results.get("created", 0) or 0)
        updated = int(results.get("updated", 0) or 0)
        failed = int(results.get("failed", 0) or 0)
        pending = int(results.get("pending", 0) or 0)
        _append_metric(success, "成功完成", reused + created + updated, "互斥结果中复用、新建和更新的总和。")
        _append_metric(success, "其中：复用", reused, "直接使用已有且仍有效的单篇总结，没有重新调用模型。")
        _append_metric(success, "其中：新建", created, "本轮首次生成并写入单篇总结的论文数量。")
        _append_metric(success, "其中：更新", updated, "已有总结因材料升级等原因被本轮重写的论文数量。")
        _append_metric(problem, "未成功", failed + pending, "失败与尚未处理完成的论文总和。")
        _append_metric(problem, "其中：失败", failed, "本轮未形成可用总结，可能由缺材料或模型分析失败造成。")
        _append_metric(problem, "其中：待处理", pending, "尚未到达复用、新建、更新或失败任一终态。")
    else:
        total = int(report_job.get("summary_total", 0) or 0)
        completed = int(report_job.get("summary_completed", 0) or 0)
        if total:
            _append_metric(problem, "待处理", max(0, total - completed), "尚未到达最终处理结果的论文数量。")
    if review := int(report_job.get("review_pending_count", 0) or 0):
        _append_metric(success, "其中：已生成待复核", review, "已写成笔记并单独列出，暂不参与综合。")
    skipped = int(report_job.get("summary_skipped", 0) or 0)
    if skipped:
        _append_metric(problem, "失败中：分析未完成", skipped, "已有可分析材料，但单篇模型分析或校验未成功完成；它是“失败”的子集。")
    return success, problem


def _material_metrics(sources: dict, coverage: dict) -> tuple[list[tuple[str, str, str]], list[tuple[str, str, str]]]:
    success: list[tuple[str, str, str]] = []
    problem: list[tuple[str, str, str]] = []
    if sources:
        full_text = int(sources.get("full_text", 0) or 0)
        abstract = int(sources.get("abstract", 0) or 0)
        missing = int(sources.get("missing", 0) or 0)
        unknown_source = int(sources.get("unknown", 0) or 0)
        _append_metric(success, "材料可用", full_text + abstract, "全文和仅摘要的总和；两者是材料来源的互斥分项。")
        _append_metric(success, "其中：全文", full_text, "找到并使用了通过正文质量检查的全文材料。")
        _append_metric(success, "其中：仅摘要", abstract, "没有可用全文，本轮只依据摘要生成或复用总结。")
        _append_metric(problem, "材料异常", missing + unknown_source, "缺材料和来源未知的总和。")
        _append_metric(problem, "其中：缺材料", missing, "既没有可用全文，也没有足以分析的摘要。")
        _append_metric(problem, "其中：来源未知", unknown_source, "旧记录或异常路径未能明确标注材料来源。")
    coverage_help = {
        "complete": ("完整处理", "可用科学材料已按当前容量规则完成分析。"),
        "incomplete": ("覆盖未完成", "材料缺失、必要分块失败或模型分析失败，不能宣称完整覆盖。"),
        "provider_compressed": ("压缩输入", "材料由 provider 的压缩策略处理，覆盖范围受压缩输入约束。"),
        "manual_material": ("人工材料", "分析使用了人工提供或人工中转的材料。"),
        "unknown": ("覆盖未知", "缺少足够的历史记录来判断分析覆盖程度。"),
    }
    for key, value in coverage.items():
        label, help_text = coverage_help.get(str(key), (str(key), "运行事件记录的其他分析覆盖状态。"))
        target = success if key in {"complete", "provider_compressed", "manual_material"} else problem
        prefix = "覆盖：" if key in {"complete", "incomplete", "unknown"} else "覆盖方式："
        _append_metric(target, prefix + label, value, help_text)
    return success, problem


def _model_metrics(report_job: dict, actions: dict) -> list[tuple[str, str, str]]:
    metrics: list[tuple[str, str, str]] = []
    provider = str(report_job.get("summary_provider", "") or "")
    model = str(report_job.get("summary_model", "") or "")
    reasoning = str(report_job.get("summary_reasoning_effort", "") or "")
    average_tokens = int(report_job.get("summary_avg_tokens", 0) or 0)
    if model:
        _append_metric(metrics, "模型", model, "本轮单篇总结使用的模型名称。")
    elif provider:
        _append_metric(metrics, "分析后端", provider, "负责单篇总结和周报分析的 provider。")
    if provider == "codex_local" and reasoning:
        _append_metric(metrics, "推理强度", reasoning, "仅 Codex 本地 provider 使用的推理强度设置。")
    if average_tokens:
        _append_metric(metrics, "平均单篇 token", average_tokens, "本轮新发生的单篇模型请求中，有 token 记录样本的平均总 token。")
    elif report_job.get("summary_total") and provider in {"codex_local", "openai_api", "openrouter_api", "ollama_api"} and not report_job.get("summary_token_samples"):
        _append_metric(metrics, "平均单篇 token", "暂无可用统计", "本轮没有新的可计量单篇模型请求，或 provider 未返回 token 用量。")
    if actions:
        _append_metric(metrics, "模型请求", actions.get("model_requests", 0), "实际发给模型的请求次数；分块、重试和周报综合会使它高于论文数。")
        _append_metric(metrics, "格式修复", actions.get("model_repairs", 0), "模型结构化输出不合规后触发的修复或重试次数。")
        _append_metric(metrics, "全文搜索", actions.get("full_text_search", 0), "为论文寻找可用全文或公开副本的搜索次数。")
        _append_metric(metrics, "摘要升级", actions.get("full_text_upgrades", 0), "已有摘要级总结成功升级为全文级总结的次数。")
    return metrics


def _request_metrics(actions: dict, failures: dict) -> tuple[list[tuple[str, str, str]], list[tuple[str, str, str]]]:
    success: list[tuple[str, str, str]] = []
    problem: list[tuple[str, str, str]] = []
    actual_requests = int(actions.get("source_requests", 0) or 0)
    failure_keys = {"rate_limited", "access_denied", "timeout", "no_open_copy", "http_error"}
    request_failures = sum(int(value or 0) for key, value in failures.items() if key in failure_keys)
    if actual_requests or failures:
        _append_metric(success, "实际请求", actual_requests, "真正发出的网页/API 请求次数；它等于正常访问与请求失败之和。")
        _append_metric(success, "其中：正常访问", max(0, actual_requests - request_failures), "实际请求中成功返回、未记录失败原因的次数。")
        _append_metric(problem, "请求失败", request_failures, "真正发出后失败的请求总数；下方各失败原因是它的组成。")
        _append_metric(problem, "未发出：冷却跳过", int(failures.get("skipped_cooldown", 0) or 0), "同一站点近期已失败，为避免重复请求而跳过；不计入实际请求。")
    failure_help = {
        "access_denied": ("访问被拒绝", "目标站点返回权限、机器人验证或禁止访问响应。"),
        "http_error": ("网络错误", "来源请求返回其他 HTTP 错误或网络层异常。"),
        "rate_limited": ("限流", "来源服务要求降低请求频率，通常对应 HTTP 429。"),
        "timeout": ("超时", "来源请求在规定时间内没有完成。"),
        "no_open_copy": ("无公开副本", "发现了论文记录，但没有找到可公开访问的全文副本。"),
        "invalid_document": ("文档不匹配", "下载内容未通过论文身份或正文质量校验。"),
        "budget_exhausted": ("预算耗尽", "该论文允许尝试的来源或请求预算已经用完。"),
    }
    for key, value in failures.items():
        if key == "skipped_cooldown":
            continue
        label, help_text = failure_help.get(str(key), (str(key), "来源获取阶段记录的其他诊断计数。"))
        _append_metric(problem, "失败中：" + label, value, help_text)
    return success, problem


def _append_metric(metrics: list[tuple[str, str, str]], label: str, value: object, help_text: str) -> None:
    if value is None or value == "":
        return
    metrics.append((label, str(value), help_text))


def _append_metric_group(
    groups: list[dict[str, object]],
    title: str,
    description: str,
    metrics: list[tuple[str, str, str]],
) -> None:
    if metrics:
        groups.append({"title": title, "description": description, "metrics": metrics})


def _append_split_metric_group(
    groups: list[dict[str, object]],
    title: str,
    description: str,
    left_title: str,
    left_description: str,
    left_metrics: list[tuple[str, str, str]],
    right_title: str,
    right_description: str,
    right_metrics: list[tuple[str, str, str]],
) -> None:
    columns = [
        {"title": left_title, "description": left_description, "tone": "success", "metrics": left_metrics},
        {"title": right_title, "description": right_description, "tone": "problem", "metrics": right_metrics},
    ]
    if any(column["metrics"] for column in columns):
        groups.append({"title": title, "description": description, "columns": columns})


def _render_weekly_report_metric_groups(report_job: dict) -> str:
    sections: list[str] = []
    for group in _weekly_report_metric_groups(report_job):
        columns = group.get("columns")
        if isinstance(columns, list):
            content_html = '<div class="status-metric-columns">' + "".join(
                '<div class="status-metric-column '
                + html.escape(str(column.get("tone", "")))
                + '"><div class="status-metric-column-heading"><h5>'
                + html.escape(str(column.get("title", "")))
                + "</h5><p>"
                + html.escape(str(column.get("description", "")))
                + '</p></div><div class="status-metric-grid">'
                + _render_status_metrics(column.get("metrics", []))
                + "</div></div>"
                for column in columns if isinstance(column, dict)
            ) + "</div>"
        else:
            content_html = '<div class="status-metric-grid">' + _render_status_metrics(group.get("metrics", [])) + "</div>"
        sections.append(
            '<section class="status-metric-group">'
            f'<div class="status-metric-group-heading"><h4>{html.escape(str(group["title"]))}</h4>'
            f'<p>{html.escape(str(group["description"]))}</p></div>'
            f"{content_html}"
            "</section>"
        )
    return f'<div class="status-metric-groups">{"".join(sections)}</div>' if sections else ""


def _render_status_metrics(metrics: object) -> str:
    if not isinstance(metrics, list):
        return ""
    return "".join(
        '<div class="status-metric">'
        f'<div class="status-metric-head"><span>{html.escape(label)}</span><strong>{html.escape(value)}</strong></div>'
        f'<p>{html.escape(help_text)}</p>'
        "</div>"
        for label, value, help_text in metrics
    )


def _render_source_failure_host_details(report_job: dict) -> str:
    run_stats = report_job.get("run_stats") if isinstance(report_job.get("run_stats"), dict) else {}
    hosts = run_stats.get("source_failures_by_host") if isinstance(run_stats.get("source_failures_by_host"), dict) else {}
    labels = {
        "rate_limited": "限流", "access_denied": "访问被拒绝", "skipped_cooldown": "冷却跳过",
        "timeout": "超时", "no_open_copy": "无公开副本", "invalid_document": "文档不匹配",
        "budget_exhausted": "预算耗尽", "http_error": "网络错误",
    }
    items: list[str] = []
    for host, reasons in hosts.items():
        if not isinstance(reasons, dict):
            continue
        detail = " / ".join(f'{labels.get(str(key), str(key))} {value}' for key, value in reasons.items())
        affected = run_stats.get("affected_by_host", {}).get(host)
        suffix = f" · 涉及 {int(affected)} 篇" if affected else ""
        items.append(f'<li><span class="mono">{html.escape(str(host))}</span>：{html.escape(detail)}{suffix}</li>')
    browser = run_stats.get("browser_by_host") or {}
    for host, reasons in browser.items():
        detail = " / ".join(f"{key} {n} 篇" for key, n in reasons.items())
        items.append(f"<li>Chrome · {html.escape(host)} · {html.escape(detail)}</li>")
    fetch = [f"<li>{html.escape(str(message))}</li>" for message in report_job.get("source_messages") or []]
    return (
        f'<section class="status-host-details" data-host-diagnostics{"" if items else " hidden"}>'
        '<h4>按主机查看失败与跳过诊断</h4><ul tabindex="0" aria-label="按主机查看失败与跳过诊断">' + "".join(items) + "</ul></section>"
        f'<section class="status-host-details" data-fetch-diagnostics{"" if fetch else " hidden"}>'
        '<h4>期刊抓取上限与异常</h4><ul tabindex="0" aria-label="期刊抓取上限与异常">' + "".join(fetch) + "</ul></section>"
    )


def _render_weekly_operation_context(current_source: str, message: str) -> str:
    if not current_source:
        return ""
    return (
        '<div class="status-operation-context">'
        '<div class="status-operation-source"><span>当前期刊来源</span>'
        f'<strong class="mono">{html.escape(current_source)}</strong></div>'
        f'<p>{html.escape(message)}</p>'
        "</div>"
    )


def _deep_read_metrics(deep_read_job: dict) -> list[str]:
    metrics: list[str] = []
    elapsed = _format_duration_seconds(deep_read_job.get("elapsed_seconds"))
    estimated = _format_duration_seconds(deep_read_job.get("estimated_total_seconds"))
    if elapsed:
        metrics.append(f"运行时长：{elapsed}")
    if estimated:
        metrics.append(f"预计总时长：{estimated}")
    total = int(deep_read_job.get("total", 0) or 0)
    completed = int(deep_read_job.get("completed", 0) or 0)
    if total > 1:
        metrics.append(f"批量进度：{completed}/{total}")
    success_count = int(deep_read_job.get("success_count", 0) or 0)
    failure_count = int(deep_read_job.get("failure_count", 0) or 0)
    if total > 1 or success_count or failure_count:
        metrics.append(f"成功：{success_count}")
        metrics.append(f"失败：{failure_count}")
    source_kind = str(deep_read_job.get("source_kind", "") or "")
    if source_kind:
        metrics.append(f"全文来源：{source_kind}")
    output_path = str(deep_read_job.get("output_path", "") or "")
    if output_path:
        metrics.append(f"最新输出：{Path(output_path).name}")
    return metrics


def _optional_status_line(label: str, value: str, *, mono: bool = False) -> str:
    if not value:
        return ""
    content = f'<span class="mono">{html.escape(value)}</span>' if mono else html.escape(value)
    return f"<p>{html.escape(label)}：{content}</p>"


def _render_file_summary(project: Path, path: Path, *, ui_token: str = "") -> str:
    if not path.exists():
        return f'<p class="muted">文件不存在：<code>{html.escape(str(path))}</code></p>'
    if path.suffix.lower() == ".md":
        return _render_markdown_file_summary(project, path, ui_token=ui_token)
    link = _render_file_link(path, label=path.name, new_tab=True, ui_token=ui_token)
    relative_hint = _render_relative_hint(project, path)
    return f'<div class="result-block"><div class="result-path">{link}</div><div class="muted">{relative_hint}</div></div>'


def _render_markdown_file_summary(project: Path, path: Path, *, ui_token: str = "") -> str:
    link = _render_file_link(path, label=path.name, new_tab=True, ui_token=ui_token)
    relative_hint = _render_relative_hint(project, path)
    rendered = render_obsidian_markdown_file(path)
    return f"""
      <div class="result-block">
        <div class="result-path">{link}</div>
        <div class="muted">{relative_hint}</div>
        <article class="markdown-render">{rendered}</article>
      </div>"""


def _render_relative_hint(project: Path, path: Path) -> str:
    try:
        relative = path.resolve().relative_to(project.resolve())
        return relative.as_posix()
    except ValueError:
        try:
            relative = path.resolve().relative_to(output_root(project).resolve())
            return f"out/{relative.as_posix()}"
        except ValueError:
            return str(path)


def _format_duration_seconds(value: object) -> str:
    try:
        seconds = max(float(value or 0), 0.0)
    except (TypeError, ValueError):
        return ""
    minutes, remain = divmod(int(round(seconds)), 60)
    if minutes >= 60:
        hours, minutes = divmod(minutes, 60)
        return f"{hours}h {minutes}m"
    if minutes > 0:
        return f"{minutes}m {remain}s"
    return f"{remain}s"


def _format_local_timestamp(value: object) -> str:
    raw = str(value or "").strip()
    if not raw:
        return ""
    try:
        parsed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        local = parsed.astimezone() if parsed.tzinfo is not None else parsed
    except ValueError:
        return raw
    return local.strftime("%Y-%m-%d %H:%M:%S") + "（本地）"


def _render_file_link(path: Path, *, label: str, download: bool = False, new_tab: bool = False, ui_token: str = "") -> str:
    params = {"path": str(path)}
    if ui_token:
        params["token"] = ui_token
    if download:
        params["download"] = "1"
    href = "/local-file?" + urlencode(params)
    attrs = ' target="_blank" rel="noopener noreferrer"' if new_tab else ""
    return f'<a class="file-link" href="{html.escape(href)}"{attrs}>{html.escape(label)}</a>'

def render_summary_upgrade_option(runtime, _checkbox):
    return '<input type="hidden" name="summary_options_present" value="1">' + _checkbox("upgrade_abstract_summaries", runtime.get("summary_execution", {}).get("upgrade_abstract_summaries", True), "尝试升级摘要总结", "复用时补取全文，失败保留旧摘要；关闭复用时仍解析新材料。")
