"""Authenticated weekly PDF operations. Resolve dates, identities and destinations locally."""
from contextlib import closing
from datetime import date
import json
from pathlib import Path
import re
import sqlite3
from uuid import uuid4

import pymupdf

from .article_fetch import SummarySourceMaterial
from .config import data_root, reports_root
from .config_ui_actions import _file_items, _text_field, MAX_FOLDER_PDF_UPLOAD_BYTES, MAX_FOLDER_PDF_UPLOAD_COUNT
from .config_ui_report_jobs import start_report_action
from .config_ui_runtime import read_config_ui_runtime_state, set_weekly_report_job_state
from .full_text_acquisition import cached_material
from .http import DEFAULT_MAX_RESPONSE_BYTES
from .pipeline import ScienceMonitor
from .publisher_browser import allowed, article_url, BrowserFailure, open_chrome, PUBLISHERS
from .source_quality import identity_matches, UnusableDocument
from .weekly_chrome import BROWSER_REASONS, WeeklyChrome
from .weekly_pdf_inbox import _legacy


def restore_last_report(root):
    """A normal panel shutdown clears credentials. Recover the report, never the session."""
    db = data_root(root) / "science_monitor.db"
    if read_config_ui_runtime_state(root).get("report_job") or not db.is_file():
        return
    try:
        with closing(sqlite3.connect(db.resolve().as_uri()+"?mode=ro", uri=True)) as conn:
            row = conn.execute("SELECT report_date,path,stats_json FROM reports ORDER BY created_at DESC LIMIT 1").fetchone()
        if not row or Path(row[1]).resolve().parent != reports_root(root).resolve() or not Path(row[1]).is_file():
            return
        stats = json.loads(row[2])
        if not isinstance(stats, dict):
            return
        run = stats.get("run_stats") if isinstance(stats.get("run_stats"), dict) else {}
        manual = stats.get("manual_pdfs", run.get("manual_pdfs"))
        if not isinstance(manual, list):
            return
        counts = {k: int(stats.get(k,0)) for k in ("paper_count", "journal_count", "review_pending_count",
                   "summarized_count", "missing_source_count", "skipped_summary_count", "quote_location_count")}
        details = {k:run[k] for k in ("results","sources","coverage","actions","pdf_retries") if k in run}
        details.update(manual_pdfs=manual)
        if "source_status" in stats:
            details.setdefault("sources", stats["source_status"])
        if "analysis_coverage" in stats:
            details.setdefault("coverage", stats["analysis_coverage"])
        partial = counts["missing_source_count"] or counts["skipped_summary_count"] or details.get("pdf_retries")
        set_weekly_report_job_state(root, dict(counts, status="partial" if partial else "success",
            report_date=date.fromisoformat(row[0]).isoformat(), window_days=int(stats["window_days"]),
            run_id=stats.get("run_id") or uuid4().hex, legacy_id=not stats.get("run_id"), report_path=row[1],
            summary_total=counts["paper_count"], summary_completed=counts["paper_count"],
            summary_skipped=counts["skipped_summary_count"],
            step="上次周报", message=f"已恢复 {row[0]} 周报的待补清单，可继续补齐 PDF。",
            run_stats=details))
    except (OSError, sqlite3.Error, KeyError, ValueError, TypeError):
        return


def _open_pending(pending):
    opened, urls = 0, set()
    for paper in pending:
        url = paper.get("url") or ""
        sources = [paper["source_id"]] if paper.get("source_id") else PUBLISHERS
        if not any(allowed(url, source) for source in sources) or "?" in url or "#" in url:
            url = article_url(dict(paper, source_id=paper.get("source_id", "")))
        if not url or url in urls:
            continue
        urls.add(url)
        try:
            open_chrome(url)
            opened += 1
        except BrowserFailure:
            continue
    if not opened:
        raise ValueError("没有待补的论文网页。" if not pending else "没有可打开的可信网页，请检查 Chrome 和论文入口。")
    return dict(ok=True, message=f"已请求打开 {opened} 个待补论文网页，跳过或未打开 {len(pending)-opened} 项。")


def _upload_target(raw, papers):
    if not raw.lstrip().startswith(b"%PDF-") or b"%%EOF" not in raw[-2048:]:
        raise ValueError("PDF 文件不完整或格式错误。")
    try:
        with pymupdf.open(stream=raw, filetype="pdf") as doc:
            cover = (doc.metadata.get("title") or "") + "\n" + doc[0].get_text()
    except Exception as exc:
        raise ValueError("无法读取 PDF 首页，请检查文件或解除加密。") from exc
    matches = [key for key, row in papers.items() if identity_matches(cover, row["doi"], row["title"])]
    if len(matches) != 1:
        raise ValueError("无法按 DOI 或标题唯一匹配本期论文，请核对日期、版本及是否为正文。")
    return matches[0]


def _import_files(root, papers, uploads):
    if len(uploads) > MAX_FOLDER_PDF_UPLOAD_COUNT:
        raise ValueError("一次最多选择 200 份 PDF。")
    size, selected = 0, {}
    for i, item in enumerate(uploads, 1):
        raw = item.file.read(DEFAULT_MAX_RESPONSE_BYTES+1)
        size += len(raw)
        if len(raw) > DEFAULT_MAX_RESPONSE_BYTES or size > MAX_FOLDER_PDF_UPLOAD_BYTES:
            raise ValueError("单篇 PDF 不得超过 25 MiB，合计不得超过 500 MiB。")
        try:
            key = _upload_target(raw, papers)
        except ValueError as exc:
            raise ValueError(f"第 {i} 个文件未通过校验。{exc}") from exc
        if key in selected:
            raise ValueError(f"第 {i} 个文件与前面的论文重复，请只选择一个版本。")
        selected[key] = i, item
    session = WeeklyChrome(root)
    session.via = "inbox"
    for key, (i, item) in selected.items():
        row = papers[key]
        material = SummarySourceMaterial(doi=row["doi"], title=row["title"], journal=row["source_name"])
        item.file.seek(0)
        try:
            session._validated(row, material, item.file.read(DEFAULT_MAX_RESPONSE_BYTES+1))
        except (BrowserFailure, UnusableDocument) as exc:
            reason = BROWSER_REASONS.get(str(exc).split(":")[0], "正文或页面未通过校验")
            raise ValueError(f"第 {i} 个文件未导入，{reason}。已验证文件保留在来源缓存，尚未重建。") from exc
    return set(selected)


def _key(row):
    return str(row.get("doi") or row["title"]).casefold()


def pdf_action(root, inbox, action, form, files):
    job = read_config_ui_runtime_state(root).get("report_job") or {}
    rid = _text_field(form, "run_id")
    if (not re.fullmatch("[a-f0-9]{32}", rid) or job.get("run_id") != rid
            or job.get("status") not in {"success", "partial", "error"}):
        raise ValueError("当前周报已变更或任务尚未结束，请刷新后重试。")
    if action == "/open-weekly-pdfs":
        return _open_pending(inbox.match(root, job)["pending"])
    try:
        day, days = date.fromisoformat(job["report_date"]), int(job["window_days"])
        if not 1 <= days <= day.toordinal():
            raise ValueError
    except (KeyError, ValueError, TypeError) as exc:
        raise ValueError("无法确定上次周报的日期或统计窗口。") from exc
    monitor = ScienceMonitor(root)
    try:
        rows = [dict(row) for row in monitor.weekly_rows(day, days)]
    finally:
        monitor.close()
    papers = {_key(row): row for row in rows}
    if len(rows) != len(papers):
        raise ValueError("本期存在身份重复的论文，请先核对入库记录。")
    targets = _import_files(root, papers, _file_items(files.get("pdf_files")))
    pending = inbox.match(root, job)["pending"]
    run = job.get("run_stats") or {}
    original = run.get("manual_pdfs")
    keys = {_key(row) for row in (original if original is not None else _legacy(root, rid))}
    for key in keys.union(run.get("pdf_retries", [])):
        if key in papers and cached_material(root, papers[key]["doi"], papers[key]["title"]):
            targets.add(key)
    if not targets:
        raise ValueError("本期尚无已匹配的全文，请先选择或下载对应 PDF。")
    start_report_action(root, dict(report_date=day, window_days=days, run_update=False, source_ids=[],
        reuse_existing_summaries=True, upgrade_abstract_summaries=True,
        pdf_rebuild=dict(targets=targets, pending=[p for p in pending if _key(p) not in targets])))
    return dict(ok=True, message=f"已匹配 {len(targets)} 篇，正在按原窗口重新解读并生成 {day} 周报。")
