from __future__ import annotations

import time
from pathlib import Path
from threading import Thread, Event
from uuid import uuid4
from .run_events import ReportStopped, RunEvents, active_run, timestamp
from typing import Any, Callable

from .config_ui_runtime import read_config_ui_runtime_state, set_weekly_report_job_state
from .config_ui_result_cards import report_operation_message
from .llm import AnalysisProviderTimeout, AnalysisQuotaExceeded
from .pipeline import ScienceMonitor
from .weekly_controls import ReportControl, claim_worker, reserve_report


def _run_options(params):
    keys = ("run_update", "window_days", "update_days_back", "max_per_source", "hydrate",
            "reuse_existing_summaries", "upgrade_abstract_summaries")
    return {**{k: params[k] for k in keys if k in params}, "source_ids": sorted(params.get("source_ids") or [])}


def start_report_action(project: Path, params: dict[str, Any]) -> dict[str, str]:
    params = {**params, "_run_id": uuid4().hex}
    started_at = _report_timestamp()
    reserve_report(
        project,
        {
            "run_id": params["_run_id"], "run_options": _run_options(params),
            "heartbeat_at": started_at, "last_progress_at": started_at, "started_at": started_at,
            "job_type": "weekly_report", "pdf_request": None, "paper_id": "",
            "step": "准备启动", "message": "已接收周报任务，正在准备执行。",
            "run_update": bool(params["run_update"]),
            "report_date": params["report_date"].isoformat(),
            "window_days": int(params["window_days"]),
            **dict.fromkeys(("fetched_count kept_count paper_count journal_count source_index source_completed source_total "
                             "summary_total summary_completed summary_current_index summary_token_samples summary_skipped "
                             "fallback_reuse_count quote_location_count summary_token_total summary_request_samples summary_usage_unknown report_batch_fallbacks").split(), 0),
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

    try:
        Thread(target=_run_report_job_worker, args=(project, params),
               name="sciencemonitor-ui-weekly-report", daemon=True).start()
    except Exception:
        set_weekly_report_job_state(project, dict(status="error", control_state="", step="启动失败",
            message="无法启动周报后台任务。"), expected_run_id=params["_run_id"], running_only=True)
        raise
    return dict(kind="ok", title="周报任务已开始", message="后台任务已启动，周报页面会实时刷新运行状态。",
                path="", extra_path="", run_id=params["_run_id"])


def execute_report_action(
    project: Path,
    params: dict[str, Any],
    *,
    progress_callback: Callable[[dict], None] | None = None,
) -> dict[str, str]:
    monitor = ScienceMonitor(project)
    try:
        if run := active_run():
            run.pdf_rebuild = params.get("pdf_rebuild")
            if run.pdf_rebuild:
                monitor.analysis_engine.force_reanalysis = True
            run.configure_engine(getattr(monitor, "analysis_engine", None))
        options = dict(report_date=params["report_date"], progress_callback=progress_callback,
                       reuse_existing_summaries=params.get("reuse_existing_summaries"),
                       upgrade_abstract_summaries=params.get("upgrade_abstract_summaries"))
        if params["run_update"]:
            update_result, report_path, stats = monitor.run_daily(
                **options, days_back=params["update_days_back"], max_per_source=params["max_per_source"],
                hydrate=params["hydrate"], source_ids=params["source_ids"] or None,
            )
            message = f"本次更新获取 {update_result.fetched_count} 条候选，保留 {update_result.kept_count} 篇。"
            details = getattr(update_result, "source_details", [])
            errors = sum(bool(d["error"]) for d in details) if details else update_result.error_count
            if errors:
                message += f" 元数据更新有 {errors} 个期刊源报错。"
            if update_result.error_count > errors:
                message += " 另有论文身份冲突，请核对入库记录。"
        else:
            if progress_callback:
                progress_callback(dict(stage="building_report", report_date=params["report_date"].isoformat(),
                                       window_days=params["window_days"]))
            report_path, stats = monitor.generate_windowed_report(**options, window_days=params["window_days"])
            message = f"已基于当前数据库重建周报，窗口 {params['window_days']} 天。"
            if run and run.pdf_retries:
                message += f" 其中 {len(run.pdf_retries)} 篇全文解读未完成，可直接使用已匹配的缓存重试。"
            if params["source_ids"]:
                message += " 注意：未勾选“先更新再生成”时，限定期刊 source_ids 不生效。"
        total = int(stats.get("paper_count", 0))
        skipped = int(stats.get("skipped_summary_count", 0))
        missing = int(stats.get("missing_source_count", 0))
        review = int(stats.get("review_pending_count", 0))
        available = int(stats.get("summarized_count", max(0, total - skipped - missing - review)))
        fallbacks = int(stats.get("report_batch_fallbacks", 0))
        limited = int(stats.get("report_selection_limits", 0))
        retries = len(run.pdf_retries) if run else 0
        title = "周报已生成（有缺项）" if skipped or missing or retries else "周报生成完成"
        label = "无可用笔记" if retries else "未完成"
        message += f" 已处理 {total}/{total} 篇，总结可用 {available} 篇，{label} {skipped + missing} 篇。"
        if checked := stats.get("reread_count"):
            message += f" 其中 {checked} 篇已自动复读并核对题名，{stats['complete_brief_count']} 篇五项齐全。"
        if review:
            message += f" 另有 {review} 篇已生成待复核，笔记链接见周报。"
        if fallbacks:
            message += f" 周报证据选择有 {fallbacks} 处回退。"
        if limited:
            message += f" 有 {limited} 处证据选择达到条数上限。"
        return dict(kind="ok", title=title, message=message, path=str(report_path),
                    summarized_count=str(available), review_pending_count=str(review), missing_source_count=str(missing),
                    report_batch_fallbacks=str(fallbacks), paper_count=str(total), journal_count=str(stats.get("journal_count", 0)),
                    skipped_summary_count=str(skipped), pdf_retry_count=str(retries))
    finally:
        monitor.close()


def _run_report_job_worker(project: Path, params: dict[str, Any]) -> None:
    started_monotonic = time.monotonic()
    run_id = params.get("_run_id") or uuid4().hex
    if not params.get("_run_id"):
        reserve_report(project, dict(run_id=run_id))
    try:
        claim_worker(project, run_id)
    except ReportStopped:
        return

    def guarded_state(project, updates):
        if "status" in updates:
            updates.update(control_state="", pdf_request=None)
        return set_weekly_report_job_state(project, updates, expected_run_id=run_id, running_only=True)


    def _update_status(payload: dict[str, Any] | None = None, **updates: Any) -> None:
        if isinstance(payload, dict):
            updates = {**payload, **updates}
        updates = dict(updates)
        for key in ("run_id", "control_state"):
            updates.pop(key, None)
        if "started_at" in updates:
            updates["operation_started_at"] = updates.pop("started_at")
        event_status = updates.pop("status", None)
        if event_status is not None:
            updates["operation_status"] = event_status
        elapsed_seconds = max(time.monotonic() - started_monotonic, 0.0)
        stage = updates.get("stage") or read_config_ui_runtime_state(project).get("report_job", {}).get("stage")
        step = _report_step_label(stage)
        if updates.get("operation") != "paper_result":
            updates.update(admission="", result="", fallback_reuse=False, quote_located=False, paper_tokens=None)
        if stage != "summary_generation":
            updates.update(summary_current_title="", summary_current_journal="")
        if stage != "fetching":
            updates.update(current_source="", current_journal="")
        if "source_index" in updates:
            updates.setdefault("source_completed", updates["source_index"])
        updates.update(step=step, message=updates.get("message") or report_operation_message(updates, step),
                       elapsed_seconds=round(elapsed_seconds, 1), estimated_total_seconds=None)
        saved = guarded_state(project, updates)
        # Let completed requests persist their result and count a saved note before pausing.
        operation = updates.get("operation", "progress")
        if operation in ("progress", "scope_decision", "source_request") or (
                operation == "model_analysis" and event_status == "failed"):
            current = saved.get("report_job") or {}
            if current.get("control_state") != "running" or current.get("run_id") != run_id:
                if (run := active_run()) and run.control:
                    run.control.checkpoint()

    try:
        result = _execute_with_heartbeat(project, params, run_id, _update_status)
    except ReportStopped:
        guarded_state(project, dict(status="stopped", step="已停止", report_path="", error="",
            message="本次周报已停止，已写入的单篇笔记和来源缓存会保留。",
            elapsed_seconds=round(max(time.monotonic()-started_monotonic, 0.0), 1),
            estimated_total_seconds=None, eta={"remaining_seconds":None, "confidence":"stopped"}))
        return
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
            "status": "partial" if any(int(result.get(k, 0)) for k in ("skipped_summary_count", "missing_source_count", "pdf_retry_count")) else "success",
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
        with RunEvents(project, callback, run_id=run_id, options=_run_options(params)) as run:
            run.pdf_helper = params.get("pdf_helper", "")
            run.control = ReportControl(project, run_id)
            run.control.checkpoint()
            try:
                result = execute_report_action(project, params, progress_callback=callback)
            except Exception:
                # A stop accepted during a failed request wins before publishing.
                run.control.checkpoint(finishing=True, failed=True)
                raise
            run.control.checkpoint(finishing=True)
            return result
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
