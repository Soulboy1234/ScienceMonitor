"""Task-scoped final source fallback for weekly reports only."""
from __future__ import annotations

from collections import Counter
from contextvars import ContextVar
from dataclasses import replace
import time
from math import ceil
from urllib.parse import urlsplit

from .article_source_cache import write_article_source_cache, save_json
from .article_source_text import build_summary_packet_from_scientific_text
from .wiley_tdm import WileyTDM, configured
from .weekly_downloads import WeeklyDownloads
from .full_text_acquisition import store_pdf, _attempt_path, _read_attempt
from .http import DEFAULT_MAX_RESPONSE_BYTES
from .publisher_browser import BrowserFailure, pdf_link, PUBLISHERS, allowed, article_url, quota_until
from .run_events import active_run, operation
from .source_quality import UnusableDocument, pdf_material


BROWSER_REASONS = {
    "subscription_preview": "只有订阅预览", "no_open_copy": "未发现公开全文",
    "available": "已取得并校验 PDF", "login_required": "需机构登录或授权",
    "verification_required": "需人工验证", "access_denied": "站点拒绝访问",
    "unsafe_redirect": "下载地址超出出版网站范围", "rate_limited": "站点限流",
    "skipped_cooldown": "站点冷却中", "no_pdf_link": "未找到论文 PDF 入口",
    "profile_busy": "旧版浏览器会话被占用", "browser_unavailable": "请打开日常 Chrome 并手动保存 PDF",
    "navigation_failed": "文章页加载失败", "download_failed": "PDF 下载失败",
    "invalid_pdf": "文件不是有效 PDF", "pdf_too_large": "PDF 超过大小上限",
    "identity_or_supplement": "论文身份不匹配或属于补充材料", "page_limit": "PDF 超过页数上限",
    "insufficient_body": "正文长度或章节不足", "invalid_document": "PDF 正文未通过质量校验",
    "budget_exhausted": "本轮浏览器补取已超时", "timeout": "单篇补取超时",
    "http_error": "出版站点请求失败", "window_closed": "浏览器窗口已关闭",
    "save_required": "未检测到匹配文件，请在 Chrome 确认登录或保存 PDF",
    "multiple_versions": "发现多个版本，请只保留要分析的 PDF",
    "wiley_manual": "请核对机构授权并下载 PDF，自动获取需有 Wiley TDM 授权",
    "tdm_token": "Wiley TDM 凭据无效，请核对授权或手动下载",
    "tdm_access": "Wiley 拒绝本篇访问（403），请核对机构出口 IP 和订阅权限",
    "tdm_not_found": "Wiley 未返回该论文（404），请核对 DOI 和访问权限",
    "cache_error": "无法保存来源缓存", "no_entry": "缺少可信的文章地址",
}
MANUAL = {"save_required", "wiley_manual", "tdm_access", "tdm_not_found", "tdm_token", "no_pdf_link", "login_required",
          "verification_required", "multiple_versions", "identity_or_supplement", "invalid_pdf", "invalid_document",
          "browser_unavailable", "insufficient_body", "no_entry", "unsafe_redirect", "access_denied"}
_CURRENT = ContextVar("weekly_chrome", default=None)


def current_browser():
    return _CURRENT.get()


def _check_quota(policy, url, host=""):
    host = host or urlsplit(url).hostname
    until, now = quota_until(policy, host, url), policy.clock()
    if until > now:
        exc = BrowserFailure("skipped_cooldown")
        exc.host, exc.retry_at, exc.retry_after = host, until, until - now
        raise exc


class WeeklyChrome:
    def __init__(self, root):
        self.root = root
        self.results = {}
        self.remaining = 360.
        self.downloads, self.wiley = WeeklyDownloads(), WileyTDM()
        self.via = "weekly_chrome"

    def __enter__(self):
        self.token = _CURRENT.set(self)
        return self

    def __exit__(self, *exc):
        _CURRENT.reset(self.token)

    def prepare_rebuild(self, run, rebuild):
        run.options["pdf_rebuild_count"] = len(rebuild["targets"])
        run.manual_pdfs.extend(rebuild["pending"])
        run.pdf_retries.update(rebuild["targets"])
        for paper in rebuild["pending"]:
            self.results[(paper.get("doi") or paper["title"]).casefold()] = dict(
                reason="save_required", action=paper, via="inbox", downloaded=False)
        for key in rebuild["targets"]:
            self.results[key] = dict(reason="available", via="inbox", downloaded=False)

    def _download(self, row, material, policy):
        if self.via == "wiley_tdm":
            return self.wiley.fetch(row["doi"], self.remaining)
        helper = getattr(active_run(), "pdf_helper", "") if row.get("doi") else ""
        try:
            link = pdf_link(row, material)
        except BrowserFailure as exc:
            if not helper or str(exc) != "no_pdf_link":
                raise
            link = ""
        if link:
            _check_quota(policy, link)
        return self.downloads.fetch(row, link, min(20. if helper else 15., self.remaining), helper)

    def _validated(self, row, material, raw):
        if len(raw) > DEFAULT_MAX_RESPONSE_BYTES:
            raise BrowserFailure("pdf_too_large")
        if not raw.lstrip().startswith(b"%PDF-") or b"%%EOF" not in raw[-2048:]:
            raise BrowserFailure("invalid_pdf")
        doi, title = row.get("doi", ""), row["title"]
        text, details = pdf_material(raw, doi, title, remote=True)
        packet = build_summary_packet_from_scientific_text(text, abstract_override=material.abstract)
        url = "https://doi.org/" + doi if doi else article_url(row).split("?")[0].split("#")[0]
        kind = "local_pdf_full_text" if self.via == "inbox" else "downloaded_pdf"
        path = write_article_source_cache(self.root, doi=doi, title=title, journal=material.journal,
            source_kind=kind, source_url=url, pdf_path=str(store_pdf(self.root, raw)),
            scientific_text=text, summary_packet=packet, pdf_page_limit=0,
            provenance=dict(details, acquired_via=self.via))
        return replace(material, source_kind=kind, scientific_text=text, cache_path=path,
                       summary_text=packet, abstract_only=False, url=url, error="")

    def import_inbox(self, row, material, files, initial):
        raw = self.downloads.find(row, files=files, initial=initial)
        if raw is None:
            return False
        self.via = "inbox"
        self._validated(dict(row, source_id=row.get("source_id", "")), material, raw)
        return True

    def upgrade(self, row, material, http, *, local_only=False):
        row = dict(row)
        source, doi = row.get("source_id"), row.get("doi") or ""
        key = str(doi or row.get("fingerprint") or row["title"]).strip().lower()
        previous = self.results.get(key)
        if material.scientific_text or source not in PUBLISHERS:
            return material
        if previous and (not previous.get("retry_at") or previous["retry_at"] > http.source_policy.clock()):
            return material
        url = article_url(row)
        self.via, host = "inbox", "本地 PDF"
        start, downloaded, retry = time.monotonic(), False, {}
        with operation("inbox_match" if local_only else "browser_pdf"):
            try:
                raw = self.downloads.find(row)
                if raw is None:
                    if local_only:
                        return material
                    tdm = ("wiley.com" in PUBLISHERS[source] and not getattr(material, "open_license", False)
                           and doi.lower().startswith("10.1029/") and configured())
                    self.via, host = ("wiley_tdm", "api.wiley.com") if tdm else ("weekly_chrome", urlsplit(url).hostname or "")
                    if self.remaining <= 0:
                        raise BrowserFailure("budget_exhausted")
                    if not allowed(url, source):
                        raise BrowserFailure("no_entry")
                    _check_quota(http.source_policy, "" if tdm else url, host)
                    raw = self._download(row, material, http.source_policy)
                    downloaded = True
                material = self._validated(row, material, raw)
                reason = "available"
            except (BrowserFailure, UnusableDocument) as exc:
                reason = str(exc).split(":")[0]
                if reason == "skipped_cooldown" and hasattr(exc, "retry_at"):
                    host = exc.host
                    when = time.strftime("%m-%d %H:%M:%S", time.localtime(ceil(exc.retry_at))) if exc.retry_at < 253402300799 else "冷却结束"
                    retry = dict(retry_at=exc.retry_at, retry_after=exc.retry_after, hint=f"站点冷却，{when} 后可重试")
                if reason not in BROWSER_REASONS:
                    reason = "invalid_document"
            except TimeoutError:
                reason = "timeout"
            except OSError:
                reason = "cache_error"
            except Exception:
                reason = "download_failed"
        self.remaining -= time.monotonic() - start
        if local_only and reason != "available":
            return material
        if previous and (run := active_run()) and previous["host"] in run.browser_by_host:
            counts = run.browser_by_host[previous["host"]]
            counts -= Counter([previous["hint"]])
            if not counts:
                del run.browser_by_host[previous["host"]]
        result = self.results[key] = dict(host=host, reason=reason, via=self.via, downloaded=downloaded, **retry)
        if reason in MANUAL:
            result["action"] = dict(title=row["title"], doi=doi, journal=row.get("source_name", ""), source_id=source,
                reason=BROWSER_REASONS[reason], url=url.split("?")[0].split("#")[0] if allowed(url, source) else "")
        self._record(row, result, material)
        return material

    def _record(self, row, result, material):
        host, reason = result["host"], result["reason"]
        doi, title = row.get("doi") or "", row["title"]
        prior = _read_attempt(self.root, doi, title)
        if prior.get("reason_code") in BROWSER_REASONS and prior.get("status") == "unavailable":
            result["ordinary_reason"] = prior["reason_code"]
        record = prior or dict(doi=doi, title=title, attempted_at=time.time(), status="unavailable")
        record["browser"] = dict(result, attempted_at=time.time())
        if reason == "available":
            record.update(status="available", reason_code="available", source_url=material.url)
            record.pop("next_retry_at", None)
        try:
            save_json(_attempt_path(self.root, doi, title), record)
        except OSError:
            result["diagnostic_write_failed"] = True
        if run := active_run():
            if "action" in result:
                run.manual_pdfs.append(result["action"])
            counts = run.browser_by_host.setdefault(host or "Chrome", Counter())
            counts[result.get("hint", BROWSER_REASONS[reason])] += 1
            run.emit(operation="browser_result", status="completed" if reason == "available" else "skipped",
                     reason_code=reason, browser_host=host, retry_at=result.get("retry_at"))
