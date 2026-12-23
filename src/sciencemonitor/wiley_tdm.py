"""Opt-in Wiley TDM service. Credentials are confined to the initial HTTPS request."""
import os
import re
import subprocess
import time
from contextlib import suppress
from http.client import IncompleteRead
from sys import platform
from threading import Lock
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from .http import DEFAULT_MAX_RESPONSE_BYTES
from .publisher_browser import allowed, BrowserFailure
from .source_backoff import retry_after_seconds

TOKEN_ENV = "SCIENCEMONITOR_WILEY_TDM_TOKEN"
BASE = "https://api.wiley.com/onlinelibrary/tdm/v1/articles/"
_lock = Lock()
_next = 0.


def _credential(*, reveal):
    # An explicit empty value opts out, including during offline tests.
    if TOKEN_ENV in os.environ:
        return os.environ[TOKEN_ENV].strip()
    if platform != "darwin":
        return ""
    cmd = ["/usr/bin/security", "find-generic-password", "-s", "ScienceMonitor Wiley TDM", "-a", "weekly-report"]
    try:
        result = subprocess.run(cmd + (["-w"] if reveal else []), check=True, timeout=4,
                                stdin=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                stdout=subprocess.PIPE if reveal else subprocess.DEVNULL)
        return result.stdout.decode("ascii").strip() if reveal else True
    except (OSError, subprocess.SubprocessError, UnicodeError):
        return ""


def configured():
    return bool(_credential(reveal=False))


class Redirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not allowed(newurl, "jgr_space_physics") or not ("." + urlsplit(newurl).hostname).endswith(".wiley.com"):
            raise BrowserFailure("unsafe_redirect")
        return Request(newurl, headers={"Accept": "application/pdf"})


def send(req, timeout):
    return build_opener(Redirect()).open(req, timeout=timeout)


class WileyTDM:
    disabled = ""

    def fetch(self, doi, budget):
        global _next
        if self.disabled:
            raise BrowserFailure(self.disabled)
        if not re.fullmatch(r"10\.1029/[a-zA-Z0-9]+", doi):
            raise BrowserFailure("wiley_manual")
        token = _credential(reveal=True)
        if not re.fullmatch(r"[a-fA-F0-9]{8}(?:-[a-fA-F0-9]{4}){3}-[a-fA-F0-9]{12}", token):
            self.disabled = "tdm_token"
            raise BrowserFailure(self.disabled)
        with _lock:
            delay = max(0., _next - time.monotonic())
            if delay + 1 >= budget:
                raise BrowserFailure("rate_limited")
            time.sleep(delay)
            _next = time.monotonic() + 10.1
        req = Request(BASE + quote(doi.upper(), safe=""), headers={"Accept": "application/pdf"})
        req.add_unredirected_header("Wiley-TDM-Client-Token", token)
        try:
            with send(req, timeout=min(budget - delay, 14)) as response:
                raw = response.read(DEFAULT_MAX_RESPONSE_BYTES + 1)
            if len(raw) > DEFAULT_MAX_RESPONSE_BYTES:
                raise BrowserFailure("pdf_too_large")
            return raw
        except HTTPError as exc:
            reason = {400: "tdm_token", 401: "tdm_token", 403: "tdm_access", 404: "tdm_not_found",
                      429: "rate_limited"}.get(exc.code, "http_error")
            # Wiley's client treats 403 as per-article denial. Older API errors can explicitly reject a credential.
            with exc, suppress(OSError, IncompleteRead):
                if exc.code == 403 and re.search(rb"token.{0,80}(invalid|not registered)|invalid.{0,32}token", exc.read(2048), re.I):
                    reason = "tdm_token"
            if reason in ("tdm_token", "rate_limited"):
                self.disabled = reason
            if exc.code == 429:
                retry = retry_after_seconds((exc.headers or {}).get("Retry-After"), time.time())
                with _lock:
                    _next = max(_next, time.monotonic() + (retry or 60))
            raise BrowserFailure(reason) from None
        except (URLError, OSError, ValueError):
            raise BrowserFailure("http_error") from None
