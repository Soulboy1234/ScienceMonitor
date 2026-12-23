"""Opt-in Wiley TDM service. Credentials are confined to the initial HTTPS request."""
import os
import re
import time
from threading import Lock
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from .http import DEFAULT_MAX_RESPONSE_BYTES
from .publisher_browser import allowed, BrowserFailure
from .source_backoff import retry_after_seconds

TOKEN_ENV = "SCIENCEMONITOR_WILEY_TDM_TOKEN"
BASE = "https://api.wiley.com/onlinelibrary/tdm/v1/articles/"
_lock = Lock()
_next = 0.


def configured():
    return bool(os.getenv(TOKEN_ENV, "").strip())


class Redirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not allowed(newurl, "jgr_space_physics") or not ("." + urlsplit(newurl).hostname).endswith(".wiley.com"):
            raise BrowserFailure("unsafe_redirect")
        return Request(newurl, headers={"Accept": "application/pdf"})


def send(req, timeout):
    return build_opener(Redirect()).open(req, timeout=timeout)


class WileyTDM:
    def __init__(self):
        self.disabled = ""

    def fetch(self, doi, budget):
        global _next
        if self.disabled:
            raise BrowserFailure(self.disabled)
        token = os.environ.get(TOKEN_ENV, "").strip()
        if not token or not re.fullmatch(r"10\.1029/[a-zA-Z0-9]+", doi):
            raise BrowserFailure("wiley_manual")
        with _lock:
            delay = max(0., _next - time.monotonic())
            if delay + 1 >= budget:
                raise BrowserFailure("rate_limited")
            time.sleep(delay)
            _next = time.monotonic() + 10.1
        req = Request(BASE + doi, headers={"Accept": "application/pdf"})
        req.add_unredirected_header("Wiley-TDM-Client-Token", token)
        try:
            with send(req, timeout=min(budget - delay, 14)) as response:
                raw = response.read(DEFAULT_MAX_RESPONSE_BYTES + 1)
            if len(raw) > DEFAULT_MAX_RESPONSE_BYTES:
                raise BrowserFailure("pdf_too_large")
            return raw
        except HTTPError as exc:
            reason = {400:"tdm_token", 401:"tdm_token", 403:"tdm_token", 404:"tdm_access",
                      429:"rate_limited"}.get(exc.code, "http_error")
            if reason in ("tdm_token", "rate_limited"):
                self.disabled = reason
            if exc.code == 429:
                retry = retry_after_seconds((exc.headers or {}).get("Retry-After"), time.time())
                with _lock:
                    _next = max(_next, time.monotonic() + (retry or 60))
            exc.close()
            raise BrowserFailure(reason) from None
        except (URLError, OSError, ValueError):
            raise BrowserFailure("http_error") from None
