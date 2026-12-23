from __future__ import annotations

import time
from pathlib import Path
from threading import Thread, Event
from uuid import uuid4
from .run_events import RunEvents, timestamp
from typing import Any, Callable

from .config_ui_runtime import read_config_ui_runtime_state, set_weekly_report_job_state
from .llm import AnalysisProviderTimeout, AnalysisQuotaExceeded
from .pipeline import ScienceMonitor


def start_report_action(project: Path, params: dict[str, Any]) -> dict[str, str]:
    runtime_state = read_config_ui_runtime_state(project)
    current_job = runtime_state.get("report_job")
    if isinstance(current_job, dict) and current_job.get("status") == "running":
        raise ValueError("周报任务仍在运行中，请等待当前任务结束后再启动新的周报。")

    params = {**params, "_run_id": uuid4().hex}
    started_at = _report_timestamp()
    set_weekly_report_job_state(
        project,
        {
            "status": "running",
            "run_id": params["_run_id"],
            "heartbeat_at": started_at,
            "last_progress_at": started_at,
            "job_type": "weekly_report", "pdf_request": None,
            "started_at": started_at,
            "step": "准备启动",
            "message": "已接收周报任务，正在准备执行。",
            "run_update": bool(params["run_update"]),
            "report_date": params["report_date"].isoformat(),
            "window_days": int(params["window_days"]),
            **dict.fromkeys(("fetched_count kept_count paper_count journal_count source_index source_total summary_total summary_completed summary_current_index summary_token_samples summary_skipped").split(), 0),
            **dict.fromkeys(("summary_current_title summary_provider summary_model summary_reasoning_effort").split(), ""),
            "summary_avg_tokens": None, "summary_current_journal": "", "review_pending_count": 0,
            "stage": "starting", "run_stats": {}, "source_details": [], "source_messages": [],
            "current_source": "", "current_journal": "", "last_error": "", "summarized_count": 0, "missing_source_count": 0,
            "elapsed_seconds": 0.0,
            "estimated_total_seconds": None, "eta": {"remaining_seconds": None, "confidence": "estimating"},
            "report_path": "",
            "error": "",
        },
    )

    worker = Thread(
        target=_run_report_job_worker,
        args=(project, params),
        name="sciencemonitor-ui-weekly-report",
        daemon=True,
    )
    worker.start()
    return {
        "kind": "ok",
        "title": "周报任务已开始",
        "message": "后台任务已启动，周报页面会实时刷新运行状态。",
        "path": "",
        "extra_path": "",
    }


def execute_report_action(
    project: Path,
    params: dict[str, Any],
    *,
    progress_callback: Callable[[dict], None] | None = None,
) -> dict[str, str]:
    monitor = ScienceMonitor(project)
    from .run_events import active_run
    if active_run():
        active_run().configure_engine(getattr(monitor, "analysis_engine", None))
    try:
        if params["run_update"]:
            update_result, report_path, stats = monitor.run_daily(
                report_date=params["report_date"],
                days_back=params["update_days_back"],
                max_per_source=params["max_per_source"],
                hydrate=params["hydrate"],
                source_ids=params["source_ids"] or None,
                progress_callback=progress_callback,
                reuse_existing_summaries=params.get("reuse_existing_summaries"),
                upgrade_abstract_summaries=params.get("upgrade_abstract_summaries"),
            )
            message = f"本次更新获取 {update_result.fetched_count} 条候选，保留 {update_result.kept_count} 篇。"
            details = getattr(update_result, "source_details", [])
            errors = sum(bool(d["error"]) for d in details) if details else update_result.error_count
            if errors:
                message += f" 元数据更新有 {errors} 个期刊源报错。"
            if update_result.error_count > errors:
                message += " 另有论文身份冲突，请核对入库记录。"
        else:
            _emit_report_progress(
                progress_callback,
                stage="building_report",
                report_date=params["report_date"].isoformat(),
                window_days=params["window_days"],
            )
            report_path, stats = monitor.generate_windowed_report(
                report_date=params["report_date"],
                window_days=params["window_days"],
                progress_callback=progress_callback,
                reuse_existing_summaries=params.get("reuse_existing_summaries"),
                upgrade_abstract_summaries=params.get("upgrade_abstract_summaries"),
            )
            message = f"已基于当前数据库重建周报，窗口 {params['window_days']} 天。"
            if params["source_ids"]:
                message += " 注意：未勾选“先更新再生成”时，限定期刊 source_ids 不生效。"
        total = int(stats.get("paper_count", 0))
        skipped = int(stats.get("skipped_summary_count", 0))
        missing = int(stats.get("missing_source_count", 0))
        review = int(stats.get("review_pending_count", 0))
        available = int(stats.get("summarized_count", max(0, total - skipped - missing - review)))
        fallbacks = int(stats.get("report_batch_fallbacks", 0))
        limited = int(stats.get("report_selection_limits", 0))
        title = "周报已生成（有缺项）" if skipped or missing else "周报生成完成"
        message += f" 已处理 {total}/{total} 篇，总结可用 {available} 篇，未完成 {skipped + missing} 篇。"
        if review:
            message += f" 另有 {review} 篇已生成待复核，笔记链接见周报。"
        if fallbacks:
            message += f" 周报证据选择有 {fallbacks} 处回退。"
        if limited:
            message += f" 有 {limited} 处证据选择达到条数上限。"
        return {
            "kind": "ok",
            "title": title,
            "summarized_count": str(available),
            "review_pending_count": str(review),
            "missing_source_count": str(missing),
            "report_batch_fallbacks": str(fallbacks),
            "message": message,
            "path": str(report_path),
            "paper_count": str(stats.get("paper_count", 0)),
            "journal_count": str(stats.get("journal_count", 0)),
            "skipped_summary_count": str(stats.get("skipped_summary_count", 0)),
        }
    finally:
        monitor.close()


def _run_report_job_worker(project: Path, params: dict[str, Any]) -> None:
    started_monotonic = time.monotonic()
    run_id = params.get("_run_id") or uuid4().hex
    if not params.get("_run_id"):
        set_weekly_report_job_state(project, {"run_id": run_id, "status": "running"})

    def guarded_state(project, updates):
        return set_weekly_report_job_state(project, updates, expected_run_id=run_id)


    def _update_status(payload: dict[str, Any] | None = None, **updates: Any) -> None:
        if isinstance(payload, dict):
            updates = {**payload, **updates}
        updates = dict(updates)
        if "started_at" in updates:
            updates["operation_started_at"] = updates.pop("started_at")
        event_status = updates.pop("status", None)
        if event_status is not None:
            updates["operation_status"] = event_status
        elapsed_seconds = max(time.monotonic() - started_monotonic, 0.0)
        existing_job = read_config_ui_runtime_state(project).get("report_job", {})
        if not isinstance(existing_job, dict):
            existing_job = {}
        state_values = {**existing_job, **updates}
        stage = str(state_values.get("stage", "") or "")
        source_total = int(state_values.get("source_total") or 0)
        source_index = int(state_values.get("source_index") or 0)
        estimated_total = _estimate_total_seconds(elapsed_seconds, stage, source_index, source_total)
        message = str(state_values.get("message", "") or "")
        if "message" not in updates:
            operation_label = {"inbox_match": "匹配下载目录中的 PDF", "browser_pdf": "补取并核验论文 PDF", "source_acquisition": "补取论文来源", "model_analysis": "模型分析", "cache_lookup": "查询分析缓存", "note_write": "校验并写入笔记", "report_synthesis": "综合周报", "index_sync": "同步索引"}.get(str(updates.get("operation", "")), _report_step_label(stage))
            message = f"正在{operation_label}。" if updates.get("operation_status") == "started" else f"{operation_label}：{updates.get('operation_status', '处理中')}。"
        current_source = str(state_values.get("current_source", "") or "")
        if stage != "summary_generation":
            updates.update(summary_current_title="", summary_current_journal="")
        if stage != "fetching":
            current_source = updates["current_journal"] = ""
        guarded_state(
            project,
            {
                **updates,
                "step": _report_step_label(stage),
                "message": message,
                "elapsed_seconds": round(elapsed_seconds, 1),
                "estimated_total_seconds": round(estimated_total, 1) if estimated_total is not None else None,
                "current_source": current_source,
                "fetched_count": int(state_values.get("fetched_count") or 0),
                "kept_count": int(state_values.get("kept_count") or 0),
                "source_index": source_index,
                "source_total": source_total,
            },
        )

    try:
        result = _execute_with_heartbeat(project, params, run_id, _update_status)
    except (AnalysisQuotaExceeded, AnalysisProviderTimeout) as exc:
        job = read_config_ui_runtime_state(project).get("report_job", {})
        job = job if isinstance(job, dict) else {}
        quota = isinstance(exc, AnalysisQuotaExceeded)
        render_message = _quota_pause_message if quota else _timeout_pause_message
        guarded_state(project, {
            "status": "paused_quota" if quota else "paused_timeout",
            "step": "等待额度恢复" if quota else "本地模型超时",
            "message": render_message(exc, summary_completed=int(job.get("summary_completed", 0) or 0), summary_total=int(job.get("summary_total", 0) or 0)),
            "error": str(exc), "recoverable": True,
            "retry_after": getattr(exc, "retry_after", None),
            "elapsed_seconds": round(max(time.monotonic()-started_monotonic, 0.0), 1),
            "estimated_total_seconds": None, "eta": {"remaining_seconds": None, "confidence": "estimating"},
        })
        return
    except Exception as exc:
        guarded_state(
            project,
            {
                "status": "error",
                "step": "运行失败",
                "message": str(exc),
                "error": str(exc),
                "elapsed_seconds": round(max(time.monotonic() - started_monotonic, 0.0), 1),
                "estimated_total_seconds": None, "eta": {"remaining_seconds": None, "confidence": "estimating"},
            },
        )
        return

    elapsed_seconds = round(max(time.monotonic() - started_monotonic, 0.0), 1)
    guarded_state(
        project,
        {
            "status": "partial" if int(result.get("skipped_summary_count", 0)) + int(result.get("missing_source_count", 0)) else "success",
            "step": str(result.get("title") or "已完成"),
            "summarized_count": int(result.get("summarized_count", 0)),
            "review_pending_count": int(result.get("review_pending_count", 0)),
            "summary_current_title": "", "summary_current_journal": "",
            "missing_source_count": int(result.get("missing_source_count", 0)),
            "report_batch_fallbacks": int(result.get("report_batch_fallbacks", 0)),
            "message": str(result.get("message", "") or ""),
            "report_path": str(result.get("path", "") or ""),
            "paper_count": int(result.get("paper_count", "0") or 0),
            "journal_count": int(result.get("journal_count", "0") or 0),
            "summary_skipped": int(result.get("skipped_summary_count", "0") or 0),
            "elapsed_seconds": elapsed_seconds,
            "estimated_total_seconds": elapsed_seconds, "eta": {"remaining_seconds": [0, 0], "confidence": "completed"},
            "error": "",
        },
    )


def _emit_report_progress(callback: Callable[[dict], None] | None, **payload: Any) -> None:
    if callback is None:
        return
    callback(payload)


def _report_step_label(stage: object) -> str:
    labels = {
        "starting": "准备启动",
        "fetch_prepare": "准备抓取来源",
        "fetching": "抓取与筛选文章",
        "deduplicating": "去重并写入数据库",
        "update_complete": "更新阶段完成",
        "building_report": "准备生成周报",
        "summary_generation": "生成单篇总结",
        "report_render": "渲染周报内容",
        "sync_output": "同步输出目录",
        "done": "已完成",
    }
    return labels.get(str(stage or ""), "处理中")


def _estimate_total_seconds(elapsed_seconds: float, stage: object, source_index: int, source_total: int) -> float | None:
    # A stage is not a fraction of work. The operation estimator supplies ranges.
    return None


def _execute_with_heartbeat(project, params, run_id, callback):
    stop = Event()

    def heartbeat():
        while not stop.wait(5):
            set_weekly_report_job_state(project, {"heartbeat_at": timestamp()}, expected_run_id=run_id, running_only=True)

    thread = Thread(target=heartbeat, name="weekly-report-heartbeat", daemon=True)
    thread.start()
    try:
        with RunEvents(project, callback, run_id=run_id) as run:
            run.pdf_helper = params.get("pdf_helper", "")
            return execute_report_action(project, params, progress_callback=callback)
    finally:
        stop.set()
        thread.join(timeout=1)


def _report_timestamp() -> str:
    from datetime import datetime

    return datetime.now().astimezone().isoformat(timespec="seconds")


def _quota_pause_message(exc: AnalysisQuotaExceeded, *, summary_completed: int, summary_total: int) -> str:
    progress_text = ""
    if summary_total > 0:
        progress_text = f" 已处理单篇 {summary_completed}/{summary_total}，已写入的总结会保留。"
    retry_text = f" 可在 {exc.retry_after} 后重试。" if exc.retry_after else " 额度恢复后可直接重试。"
    return (
        f"{exc.ui_message()}{progress_text}{retry_text}"
        " 再次点击“开始生成周报”即可继续；保持“跳过已生成总结”开启即可避免重做已完成部分。"
    )


def _timeout_pause_message(exc: AnalysisProviderTimeout, *, summary_completed: int, summary_total: int) -> str:
    progress_text = ""
    if summary_total > 0:
        progress_text = f" 已处理单篇 {summary_completed}/{summary_total}，已写入的总结会保留。"
    return (
        f"{exc.ui_message()}{progress_text}"
        " 可以调大 Ollama 超时秒数后再次点击“开始生成周报”；保持“跳过已生成总结”开启即可避免重做已完成部分。"
    )
