"""Match files for one weekly report. Never move a user's downloads."""
import os
from pathlib import Path
import re
import time

import pymupdf

from . import publisher_browser
from .http import DEFAULT_MAX_RESPONSE_BYTES
from .publisher_browser import BrowserFailure
from .run_events import active_run
from .source_quality import cover_doi, identity_matches, SUPPLEMENT


def downloads():
    return Path(os.environ.get("SCIENCEMONITOR_CHROME_DOWNLOADS") or Path.home() / "Downloads").expanduser()


def _files(folder):
    if not folder.is_dir() or folder.is_symlink():
        return
    try:
        for path in folder.iterdir():
            if path.suffix.lower() == ".pdf" and not path.name.startswith(".") and not path.is_symlink() and path.is_file():
                stamp = path.stat()
                yield path, (stamp.st_mtime_ns, stamp.st_size)
    except OSError:
        return


def _name_matches(path, row):
    def compact(s):
        return re.sub(r"[\W_]", "", s.casefold())
    name = compact(path.stem)
    return any(len(s) >= 7 and s in name for s in
               (compact((row.get("doi") or "").split("/")[-1]), compact(row["title"])[:42]))


def _cover(path):
    try:
        with pymupdf.open(path) as doc:
            first = doc[0].get_text()[:4000]
            if not SUPPLEMENT.search(first[:350]):
                return first, doc.metadata.get("title") or ""
    except (ValueError, IndexError, RuntimeError, OSError, TypeError, AttributeError):
        pass
    return "", ""


class WeeklyDownloads:
    def __init__(self):
        self.directory = downloads()
        self.index = {}

    def snapshot(self):
        return dict(_files(self.directory)) | dict(_files(self.directory / "ScienceMonitor"))

    def find(self, row, before=None, *, files=None, initial=None):
        candidates = set()
        files = self.snapshot() if files is None else files
        doi = (row.get("doi") or "").lower()
        for path, stamp in files.items():
            # EDP Sciences names these manuscripts by submission number, not DOI.
            swsc = re.fullmatch(r"10\.1051/swsc/[0-9]{7}", doi) and re.fullmatch(
                r"swsc[0-9]{6}(?: \([0-9]+\))?", path.stem, re.I)
            if before is None and path.parent == self.directory and (initial is None or initial.get(path) == stamp):
                if not swsc and not _name_matches(path, row):
                    continue
            if before is not None and before.get(path) == stamp:
                continue
            if not 0 < stamp[1] <= DEFAULT_MAX_RESPONSE_BYTES:
                continue
            if (path, stamp) not in self.index:
                self.index[path, stamp] = _cover(path)
            first, title = self.index[path, stamp]
            cover = title + "\n" + first
            if not first or not identity_matches(cover, doi, row["title"]):
                continue
            if swsc and (cover_doi(first) != doi or not identity_matches(cover, "", row["title"])):
                continue
            try:
                if path.is_symlink() or path.stat().st_mtime_ns != stamp[0] or not path.is_file():
                    continue
                with path.open("rb") as stream:
                    raw = stream.read(stamp[1] + 1)
                if len(raw) == stamp[1] and b"%%EOF" in raw[-2048:]:
                    candidates.add(raw)
            except OSError:
                continue
            if len(candidates) > 1:
                raise BrowserFailure("multiple_versions")
        return next(iter(candidates), None)

    def fetch(self, row, link, seconds, helper=""):
        before = self.snapshot()
        deadline = time.monotonic() + seconds
        run = active_run()
        if helper:
            run.emit(operation="chrome_request", pdf_request=dict(marker=helper, doi=row.get("doi"),
                article=publisher_browser.article_url(row), link=link, expires=time.time()+seconds))
        else:
            publisher_browser.open_chrome(link)
        try:
            while time.monotonic() < deadline:
                time.sleep(.4)
                if raw := self.find(row, before):
                    return raw
        finally:
            if helper:
                run.emit(operation="chrome_request_end", pdf_request=None)
        raise BrowserFailure("save_required")
