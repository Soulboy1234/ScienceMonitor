"""Task-scoped final source fallback for weekly reports only."""
from __future__ import annotations

import asyncio
from collections import Counter
from contextvars import ContextVar
from dataclasses import replace
import time
from urllib.parse import urlsplit

from .article_source_cache import write_article_source_cache, save_json
from .article_source_text import build_summary_packet_from_scientific_text
from .chrome_profile import BrowserFailure, browser_context
from .full_text_acquisition import store_pdf, _attempt_path, _read_attempt
from .http import DEFAULT_MAX_RESPONSE_BYTES
from .publisher_browser import ArticleVisit, PUBLISHERS, allowed, article_url, within_quota
from .run_events import active_run, operation
from .source_quality import UnusableDocument, pdf_material


BROWSER_REASONS = {
    "subscription_preview": "只有订阅预览", "no_open_copy": "未发现公开全文",
    "available": "已取得并校验 PDF", "login_required": "需机构登录或授权",
    "verification_required": "需人工验证", "access_denied": "站点拒绝访问",
    "unsafe_redirect": "下载地址超出出版网站范围", "rate_limited": "站点限流",
    "skipped_cooldown": "站点冷却中", "no_pdf_link": "未找到论文 PDF 入口",
    "profile_busy": "专用窗口被占用，请关闭登录窗口后重试", "browser_unavailable": "无法启动专用 Chrome",
    "navigation_failed": "文章页加载失败", "download_failed": "PDF 下载失败",
    "invalid_pdf": "文件不是有效 PDF", "pdf_too_large": "PDF 超过大小上限",
    "identity_or_supplement": "论文身份不匹配或属于补充材料", "page_limit": "PDF 超过页数上限",
    "insufficient_body": "正文长度或章节不足", "invalid_document": "PDF 正文未通过质量校验",
    "budget_exhausted": "本轮浏览器补取已超时", "timeout": "单篇补取超时",
    "http_error": "出版站点请求失败", "window_closed": "专用窗口已关闭",
    "cache_error": "无法保存来源缓存", "no_entry": "缺少可信的文章地址",
}
_CURRENT = ContextVar("weekly_chrome", default=None)


def current_browser():
    return _CURRENT.get()


class WeeklyChrome:
    def __init__(self, root):
        self.root = root
        self.results = {}
        self.remaining = 360.
        self.runner = self.manager = self.context = None
        self.disabled = ""

    def __enter__(self):
        self.token = _CURRENT.set(self)
        return self

    def __exit__(self, *exc):
        _CURRENT.reset(self.token)
        if self.runner:
            try:
                if self.context:
                    self.runner.run(asyncio.wait_for(self.manager.__aexit__(None, None, None), 8))
            except Exception:
                pass  # A user-closed window must not prevent report generation.
            finally:
                self.runner.close()

    def _download(self, visit, url):
        if not self.runner:
            self.runner = asyncio.Runner()
            self.manager = browser_context()
            try:
                self.context = self.runner.run(self.manager.__aenter__())
            except Exception as exc:
                self.disabled = str(exc) if isinstance(exc, BrowserFailure) else "browser_unavailable"
                raise BrowserFailure(self.disabled) from None
        return self.runner.run(asyncio.wait_for(visit.visit(self.context, url), min(25., self.remaining)))

    def _validated(self, row, material, raw):
        if not raw.lstrip().startswith(b"%PDF-"):
            raise BrowserFailure("invalid_pdf")
        if len(raw) > DEFAULT_MAX_RESPONSE_BYTES:
            raise BrowserFailure("pdf_too_large")
        doi, title = row.get("doi", ""), row["title"]
        text, details = pdf_material(raw, doi, title, remote=True)
        packet = build_summary_packet_from_scientific_text(text, abstract_override=material.abstract)
        url = "https://doi.org/" + doi if doi else article_url(row).split("?")[0].split("#")[0]
        path = write_article_source_cache(self.root, doi=doi, title=title, journal=material.journal,
            source_kind="downloaded_pdf", source_url=url, pdf_path=str(store_pdf(self.root, raw)),
            scientific_text=text, summary_packet=packet, pdf_page_limit=0,
            provenance=dict(details, acquired_via="weekly_chrome"))
        return replace(material, source_kind="downloaded_pdf", scientific_text=text, cache_path=path,
                       summary_text=packet, abstract_only=False, url=url, error="")

    def upgrade(self, row, material, http):
        row = dict(row)
        source = row.get("source_id")
        key = str(row.get("doi") or row.get("fingerprint") or row["title"]).strip().lower()
        if material.scientific_text or source not in PUBLISHERS or key in self.results:
            return material
        url = article_url(row)
        visit = ArticleVisit(source, http.source_policy)
        visit.host = urlsplit(url).hostname or ""
        start, downloaded = time.monotonic(), False
        with operation("browser_pdf"):
            try:
                if self.disabled:
                    raise BrowserFailure(self.disabled)
                if self.remaining <= 0:
                    raise BrowserFailure("budget_exhausted")
                if not allowed(url, source):
                    raise BrowserFailure("no_entry")
                if not within_quota(visit.policy, visit.host):
                    raise BrowserFailure("skipped_cooldown")
                raw = self._download(visit, url)
                downloaded = True
                material = self._validated(row, material, raw)
                reason = "available"
            except (BrowserFailure, UnusableDocument) as exc:
                reason = str(exc).split(":")[0]
                if reason not in BROWSER_REASONS:
                    reason = "invalid_document"
            except TimeoutError:
                reason = "timeout"
            except OSError:
                reason = "cache_error"
            except Exception:
                reason = "download_failed"
        self.remaining -= time.monotonic() - start
        result = self.results[key] = dict(host=visit.host, reason=reason, downloaded=downloaded)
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
        run = active_run()
        if run:
            counts = run.browser_by_host.setdefault(visit.host or "Chrome", Counter())
            counts[BROWSER_REASONS[reason]] += 1
            run.emit(operation="browser_result", status="completed" if reason == "available" else "skipped",
                     reason_code=reason, browser_host=visit.host)
        return material
