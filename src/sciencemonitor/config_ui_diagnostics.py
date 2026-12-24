"""Authenticated, on-demand diagnostics and source-only retrieval from the local UI."""
from __future__ import annotations

import json
import re
import secrets
from pathlib import Path
from subprocess import DEVNULL, Popen
import sys
from threading import RLock, Thread

from .config import data_root, load_research_preferences_config
from .config_ui_runtime import active_config_ui_task
from .tag_candidates_store import candidate_evidence
from .utils import canonical_doi

_jobs = {}
_job_lock = RLock()


def fulltext_status(project):
    with _job_lock:
        if project not in _jobs:
            return {}
        child, job = _jobs[project]
        code = child.poll()
        if code is None:
            return {**job, "status": "running"}
        state = "cancelled" if code < 0 and job.get("stopping") else "failed" if code else "completed"
        return {**job, "status": state}


def start_fulltext(project, value):
    doi = canonical_doi(value)
    if not re.fullmatch(r"10\.\d{4,9}/[-._;()/:a-z0-9+]{1,255}", doi):
        raise ValueError("请填写单个有效的 DOI。")
    with _job_lock:
        _guard_no_conflicting_ui_task(project, "/run-fulltext")
        child = Popen([sys.executable, str(project / "science_monitor.py"), "fulltext", "--doi", doi, "--retry"],
                      cwd=project, stdin=DEVNULL, stdout=DEVNULL, stderr=DEVNULL)
        _jobs[project] = child, dict(run_id=secrets.token_hex(12), message=doi, label="全文补取")
        Thread(target=child.wait, daemon=True).start()
    return {"kind": "ok", "title": "已提交全文补取", "message": doi}


def cancel_fulltext(project, run_id):
    with _job_lock:
        job = fulltext_status(project)
        if job.get("status") != "running" or job["run_id"] != run_id:
            raise ValueError("补取任务已结束或已切换，请刷新后重试。")
        child, state = _jobs[project]
        if not state.get("stopping"):
            child.terminate()
            state["stopping"] = True
    return {"kind": "ok", "title": "已请求取消补取", "message": job["message"]}


def _source_view(record):
    requests = record.get("requests", [])
    services = [f"{r.get('host', '')} · {r.get('reason_code') or 'OK'}" for r in requests if isinstance(r, dict)]
    if browser := record.get("browser"):
        from .weekly_chrome import BROWSER_REASONS
        services.append(f"全文补取 · {browser.get('host', '')} · {BROWSER_REASONS.get(browser.get('reason'), '原因未知')}")
    return dict(title=record.get("title", ""), status=record.get("status", ""),
                reason=record.get("reason_code", ""), services=list(dict.fromkeys(services)),
                elapsed_ms=record.get("elapsed_ms"), retry=record.get("next_retry_at"))


def _analysis_view(record):
    chunks = record.get("chunks", [])
    failed = [c.get("chunk_id") for c in chunks if isinstance(c, dict) and c.get("status") == "failed"]
    review = record.get("science_review") or {}
    locations = []
    for item in review.get("locations", [])[:6]:
        start, end = item.get("start"), item.get("end")
        quote = item.get("quote", "")
        if (isinstance(start, int) and isinstance(end, int) and 0 <= start < end
                and isinstance(quote, str) and end-start <= 500 and (not quote or end-start == len(quote))):
            ids = item.get("chunks", [])
            locations.append(dict(index=item.get("index"), start=start, end=end, quote=quote,
                                  article_case_adjusted=bool(item.get("article_case_adjusted")),
                                  chunks=ids if isinstance(ids, list) else []))
    return dict(coverage=record.get("analysis_coverage", ""), chunks=len(chunks), failed_chunks=failed,
                cached=sum(bool(c.get("cache_hit")) for c in chunks if isinstance(c, dict)),
                science=review.get("status") or "unknown", model=record.get("model", ""),
                locations=locations, source_hash=record.get("source_hash", ""),
                failure_kind=record.get("failure_kind", ""))


def paper_diagnostics(project):
    papers, skipped = {}, 0
    # Keep the latest record for each stage. Never expose raw exception strings, signed URLs or model prompts.
    for directory, stage in (("fulltext_attempts", "source"), ("analysis_manifests", "analysis")):
        latest = {}
        for path in (data_root(project) / directory).glob("*.json"):
            try:
                if path.is_symlink():
                    continue
                stamp = path.stat().st_mtime_ns
                record = json.loads(path.read_text(encoding="utf-8"))
                doi = canonical_doi(record.get("doi") or record.get("paper_id") or "")
                kind = "deep_read" if stage == "analysis" and record.get("analysis_kind") == "deep_read" else stage
                if not doi or stamp <= latest.get((doi, kind), -1):
                    continue
                view = _source_view(record) if stage == "source" else _analysis_view(record)
                papers.setdefault(doi, dict(doi=doi))[kind] = view
                latest[doi, kind] = stamp
            except (OSError, AttributeError, TypeError, ValueError):
                skipped += 1
    for row in papers.values():
        row["failed"] = row.get("source", {}).get("status") == "unavailable" or any(
            item["coverage"] != "complete" or item["science"] != "quotes_located" or
            item["failed_chunks"] or not item["locations"]
            for item in (row.get("analysis"), row.get("deep_read")) if item)
    candidates = [{k: item[k] for k in ("tag", "doi", "evidence", "matched")} for item in candidate_evidence(project)]
    return dict(papers=sorted(papers.values(), key=lambda r: (not r["failed"], r["doi"])),
                skipped=skipped, candidates=candidates, preferences=load_research_preferences_config(project))


def _guard_no_conflicting_ui_task(project: Path, action: str) -> None:
    guarded_actions = {
        "/run-report",
        "/match-weekly-pdfs", "/open-weekly-pdfs", "/rebuild-weekly-pdfs",
        "/weekly-chrome-login",
        "/run-fulltext",
        "/run-deep-read",
        "/run-deep-read-folder",
        "/manual-llm-create",
        "/manual-llm-import",
        "/manual-llm-import-upload",
    }
    if action not in guarded_actions:
        return
    job = fulltext_status(project)
    active_task = job if job.get("status") == "running" else active_config_ui_task(project)
    if not active_task:
        return
    label = str(active_task.get("label", "任务") or "任务")
    step = str(active_task.get("step", "") or "")
    suffix = f"（当前步骤：{step}）" if step else ""
    raise ValueError(f"当前已有{label}正在运行{suffix}，请等待当前任务结束后再启动新的任务。")
