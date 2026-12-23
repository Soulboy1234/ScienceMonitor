"""Reconcile the last weekly job against local downloads, without replaying it."""
from functools import lru_cache
import json
import re
from time import monotonic

from .article_fetch import SummarySourceMaterial
from .article_source_cache import article_source_cache_root
from .config import logs_root
from .full_text_acquisition import cached_material
from .publisher_browser import BrowserFailure
from .source_quality import UnusableDocument
from .weekly_chrome import BROWSER_REASONS, WeeklyChrome


@lru_cache(maxsize=2)
def _legacy(root, run_id):
    path = logs_root(root) / "run_events" / f"{run_id}.jsonl"
    titles, results = {}, {}
    if path.is_symlink() or not path.is_file():
        return []
    with path.open(encoding="utf8") as events:
        for line in events:
            try:
                event = json.loads(line)
            except ValueError:
                continue
            if not isinstance(event, dict) or event.get("run_id") != run_id:
                continue
            doi = str(event.get("paper_id") or "").lower()
            if not re.fullmatch(r"10\.\d{4,9}/[-._;()/:a-z0-9+]{1,255}", doi):
                continue
            if event.get("summary_current_title"):
                titles[doi] = dict(title=event["summary_current_title"], journal=event.get("summary_current_journal") or "")
            if event.get("operation") == "paper_result":
                results[doi] = event.get("source")
    return [dict(titles[doi], doi=doi, reason="上次仅有摘要" if source == "abstract" else "上次缺少材料",
                 url="https://agupubs.onlinelibrary.wiley.com/doi/" + doi.upper() if doi.startswith("10.1029/")
                 else "https://doi.org/" + doi)
            for doi, source in results.items() if doi in titles and source in {"abstract", "missing"}]


class WeeklyPDFInbox:
    """One per UI server. The authenticated POST handler serializes all imports."""

    last = None
    run_id = None

    def match(self, root, job):
        run_id = job.get("run_id") or ""
        if job.get("status") not in {"success", "partial", "error"} or not re.fullmatch("[a-f0-9]{32}", run_id):
            return {}
        rows = (job.get("run_stats") or {}).get("manual_pdfs")
        if rows is None:
            rows = _legacy(root, run_id)
        result = dict(run_id=run_id, total=len(rows), pending=[])
        if not rows:
            return result
        session = WeeklyChrome(root)
        files = session.downloads.snapshot()
        # Do not treat files accumulated while away from the weekly page as new downloads.
        now = monotonic()
        if run_id != self.run_id or now - self.seen > 120:
            self.run_id, self.initial, self.last = run_id, files, None
        self.seen = now
        cache = article_source_cache_root(root)
        key = (root, run_id, rows, files, cache.stat().st_mtime_ns if cache.is_dir() else None)
        if key == self.last and now < self.expires:
            return self.result
        retry = False
        for paper in rows:
            doi, title = paper.get("doi") or "", paper["title"]
            try:
                if cached_material(root, doi, title):
                    continue
                material = SummarySourceMaterial(doi=doi, title=title, journal=paper["journal"])
                if session.import_inbox(paper, material, files, self.initial):
                    continue
            except (BrowserFailure, UnusableDocument) as exc:
                paper = dict(paper, reason=BROWSER_REASONS.get(str(exc).split(":")[0], "PDF 正文未通过校验"))
            except OSError:
                paper, retry = dict(paper, reason=BROWSER_REASONS["cache_error"]), True
            result["pending"].append(paper)
        self.last = None if retry else key
        self.result, self.expires = result, now + 60
        return result
