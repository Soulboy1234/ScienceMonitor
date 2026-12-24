"""Cooperative panel controls. A paused worker retains ownership of its run."""
from threading import Condition
from time import monotonic

from .run_events import ReportStopped
from .config_ui_runtime import (
    _active_task_from_payload, read_config_ui_runtime_state, set_weekly_report_job_state,
    update_config_ui_runtime_state,
)


_CHANGED = Condition()
_COMMANDS = {
    "pause": ({"running"}, "pausing", "已请求暂停，当前操作结束后暂停。"),
    "resume": ({"paused", "pausing"}, "running", "已继续当前周报任务。"),
    "stop": ({"running", "pausing", "paused"}, "stopping", "已请求停止，正在结束当前操作。"),
}


def reserve_report(project, job):
    def reserve(state):
        if active := _active_task_from_payload(state):
            raise ValueError(f"{active['label']}仍在运行中，请等待当前任务结束后再启动新的周报。")
        # Replace the whole record so old retries, PDF requests and paths cannot carry over.
        state["report_job"] = dict(job, status="running", control_state="running")

    update_config_ui_runtime_state(project, reserve)


def recover_interrupted_report(project):
    """Only for server startup, before accepting requests. Publication may have started."""
    job = read_config_ui_runtime_state(project).get("report_job") or {}
    if isinstance(job, dict) and job.get("status") == "running":
        set_weekly_report_job_state(project, dict(status="error", control_state="", step="上次任务中断",
            pdf_request=None, message="面板上次关闭时任务未结束，请核对已写入的笔记和周报后重新启动。"),
            expected_run_id=job.get("run_id"), running_only=True)


def _owns(job, run_id):
    return isinstance(job, dict) and job.get("run_id") == run_id and job.get("status") == "running"


def claim_worker(project, run_id):
    """A repeated or delayed dispatch must not run a second worker or reopen its log."""
    def claim(state):
        job = state.get("report_job")
        if not _owns(job, run_id) or job.get("worker_started"):
            raise ReportStopped
        job["worker_started"] = True

    update_config_ui_runtime_state(project, claim)


def control_report_job(project, run_id, command):
    if not isinstance(command, str) or command not in _COMMANDS or not isinstance(run_id, str) or not run_id:
        raise ValueError("请提供当前周报任务编号和有效的控制指令。")
    allowed, target, message = _COMMANDS[command]

    def apply(state):
        job = state.get("report_job")
        if not _owns(job, run_id):
            raise ValueError("周报任务已结束或已切换，请刷新后重试。")
        if job.get("control_state", "running") not in allowed:
            raise ValueError("当前阶段无法执行该指令，请刷新周报状态。")
        job["control_state"] = target

    with _CHANGED:
        update_config_ui_runtime_state(project, apply)
        _CHANGED.notify_all()
    return dict(ok=True, run_id=run_id, status="running", control_state=target, message=message)


class ReportControl:
    def __init__(self, project, run_id):
        self.project, self.run_id = project, run_id
        self.finishing = False
        self.paused_seconds = 0.

    def checkpoint(self, *, finishing=False, failed=False):
        if self.finishing:
            return
        with _CHANGED:
            while True:
                job = read_config_ui_runtime_state(self.project).get("report_job")
                if not _owns(job, self.run_id) or job.get("control_state") == "stopping":
                    raise ReportStopped
                state = job.get("control_state", "running")
                if state == "running" and not finishing:
                    return
                if failed or state in ("running", "pausing"):
                    # A failed task cannot resume. A pending pause still precedes publication.
                    value = "finishing" if failed or state == "running" else "paused"
                    saved = set_weekly_report_job_state(self.project, dict(control_state=value),
                                                       expected_run_id=self.run_id, running_only=True)
                    if not _owns(saved.get("report_job"), self.run_id):
                        raise ReportStopped
                    if value == "finishing":
                        self.finishing = True
                        return
                elif state != "paused":
                    raise ReportStopped
                before = monotonic()
                _CHANGED.wait(timeout=5)
                self.paused_seconds += monotonic() - before
