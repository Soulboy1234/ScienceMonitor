"""Article-page navigation in the dedicated weekly browser. Only public publisher URLs."""
from __future__ import annotations

import asyncio
import re
from urllib.parse import quote, urljoin, urlsplit

from .chrome_profile import BrowserFailure
from .http import DEFAULT_MAX_RESPONSE_BYTES
from .source_backoff import retry_after_seconds

PUBLISHERS = {
    **dict.fromkeys(("jgr_space_physics", "grl", "space_weather", "jgr_atmospheres", "radio_science"), ("wiley.com", "agu.org")),
    **dict.fromkeys(("jswsc", "astronomy_astrophysics"), ("edpsciences.org", "swsc-journal.org", "aanda.org")),
    **dict.fromkeys(("annales_geophysicae", "acp"), ("copernicus.org",)),
    **dict.fromkeys(("jastp", "asr", "pss"), ("sciencedirect.com", "elsevier.com", "els-cdn.com")),
    **dict.fromkeys(("eps", "solar_physics"), ("springer.com", "springeropen.com", "biomedcentral.com")),
    **dict.fromkeys(("nature", "nature_geoscience", "nature_communications", "communications_earth_environment",
                     "nature_astronomy"), ("nature.com", "springer.com")),
    **dict.fromkeys(("science", "science_advances"), ("science.org", "sciencemag.org")),
    **dict.fromkeys(("astrophysical_journal", "astrophysical_journal_letters"), ("iop.org", "iopscience.org", "iopscience.iop.org", "iopscience.iop.org.cn")),
    "cjss": ("cjss.ac.cn", "spacejournal.cn", "sciopen.com", "cspm.com.cn"),
}


def allowed(url, source_id):
    try:
        p = urlsplit(url)
        host = p.hostname or ""
        return (p.scheme == "https" and p.username is None and p.port in (None, 443)
                and source_id in PUBLISHERS and any(host == d or host.endswith("." + d)
                for d in ("doi.org", *PUBLISHERS[source_id])))
    except ValueError:
        return False


def article_url(row):
    source = row["source_id"]
    doi = (row.get("doi") or "").strip()
    url = row.get("url") or ""
    if allowed(url, source) and urlsplit(url).hostname not in ("doi.org", "dx.doi.org"):
        return url
    if re.fullmatch(r"10\.\d{4,9}/[^\s?#]+", doi):
        path = quote(doi, safe="/-._()")
        if doi.lower().startswith("10.1029/") and "wiley.com" in PUBLISHERS.get(source, ()):
            return "https://agupubs.onlinelibrary.wiley.com/doi/" + path.upper()
        if doi.startswith("10.3847/") and "iop.org" in PUBLISHERS.get(source, ()):
            return "https://iopscience.iop.org/article/" + path
        if source == "jswsc" and doi.startswith("10.1051/swsc/"):
            return "https://www.swsc-journal.org/" + path
        return "https://doi.org/" + path
    return url if allowed(url, source) else ""


def within_quota(policy, host):
    with policy.lock:
        return all(until <= policy.clock() for (site, _), until in policy.cooldowns.items() if site == host)


# Prefer a visible article action. Exclude supplements and unrelated recommended articles.
PDF_ACTION = ('a[href*="/pdf" i], a[href*=".pdf" i], a[href*="/epdf" i], '
              'a[aria-label*="PDF" i], button[aria-label*="PDF" i], a[title*="PDF" i], '
              'button[title*="PDF" i], a:text-is("PDF"), button:text-is("PDF"), '
              'a:has-text("Download PDF"), button:has-text("Download PDF"), a:has-text("下载全文")')
OTHER = re.compile(r"supplement|supporting|appendix|figure|附件|补充", re.I)


async def page_action(page, source_id, clicked):
    links = page.locator(PDF_ACTION)
    for i in range(min(10, await links.count())):
        link = links.nth(i)
        if not await link.is_visible():
            continue
        href = (await link.get_attribute("href") or "").strip()
        label = await link.inner_text()
        if OTHER.search(href + " " + label):
            continue
        url = urljoin(page.url, href)
        if not allowed(url, source_id) or (url, label) in clicked:
            continue
        clicked.add((url, label))
        await link.click(timeout=3500, no_wait_after=True)
        return True
    metadata = page.locator('meta[name="citation_pdf_url" i],link[type="application/pdf"],iframe[src*=".pdf" i]')
    for i in range(min(4, await metadata.count())):
        tag = metadata.nth(i)
        value = await tag.get_attribute("content") or await tag.get_attribute("href") or await tag.get_attribute("src")
        target = urljoin(page.url, value or "")
        if value and allowed(target, source_id) and target != page.url and not OTHER.search(value) and (target, "") not in clicked:
            clicked.add((target, ""))
            await page.goto(target, wait_until="commit")
            return True
    return False


async def read_download(download):
    path = await download.path()
    if path is None or path.stat().st_size > DEFAULT_MAX_RESPONSE_BYTES:
        raise BrowserFailure("pdf_too_large" if path else "download_failed")
    return path.read_bytes()


class ArticleVisit:
    def __init__(self, source_id, policy):
        self.source_id, self.policy = source_id, policy
        self.host = ""
        self.failure = ""
        self.downloads = []
        self.responses = []

    async def guard(self, route):
        req = route.request
        if req.is_navigation_request():
            if not allowed(req.url, self.source_id):
                if req.headers.get("sec-fetch-dest") != "iframe":
                    self.failure = "login_required" if re.search("login|signin|shibboleth|sso", req.url, re.I) else "unsafe_redirect"
                return await route.abort()
            if req.headers.get("sec-fetch-dest") == "iframe":
                return await route.fallback()
            self.host = urlsplit(req.url).hostname
            if not within_quota(self.policy, self.host):
                self.failure = "skipped_cooldown"
                return await route.abort()
        await route.fallback()

    def watch_page(self, page):
        page.on("download", lambda download: self.downloads.append(download))

    def response(self, response):
        if not allowed(response.url, self.source_id):
            return
        mime = response.headers.get("content-type", "").lower()
        if "application/pdf" not in mime and (not response.request.is_navigation_request()
                or getattr(response.request, "headers", {}).get("sec-fetch-dest") == "iframe"):
            return
        host, now = urlsplit(response.url).hostname, self.policy.clock()
        if response.status == 429:
            delay = retry_after_seconds(response.headers.get("retry-after"), now)
            with self.policy.lock:
                self.policy.cooldowns[(host, "chrome")] = now + (60 if delay is None else delay)
            self.failure = "rate_limited"
        elif response.status == 403:
            self.failure = "access_denied"
            with self.policy.lock:
                key = ((host, "chrome"), 403)
                count, last = self.policy.failures.get(key, (0, 0))
                count = count + 1 if now - last < 300 else 1
                self.policy.failures[key] = count, now
                if count >= 3:
                    self.policy.cooldowns[key[0]] = now + 60
        elif response.status >= 400:
            self.failure = {401: "login_required", 404: "no_pdf_link"}.get(response.status, "http_error")
        elif "application/pdf" in mime:
            length = response.headers.get("content-length", "")
            if length.isdigit() and int(length) > DEFAULT_MAX_RESPONSE_BYTES:
                self.failure = "pdf_too_large"
            else:
                self.responses.append(response)

    async def visit(self, context, url):
        from playwright.async_api import Error
        original = set(context.pages)
        guard = self.guard
        await context.route("**/*", guard)
        context.on("page", self.watch_page)
        context.on("response", self.response)
        try:
            page = await context.new_page()
            page.set_default_timeout(4000)
            try:
                await page.goto(url, timeout=14000, wait_until="domcontentloaded")
            except Error:
                if not self.failure and not self.downloads:
                    raise BrowserFailure("navigation_failed") from None
            return await self.follow(context, original)
        finally:
            context.remove_listener("page", self.watch_page)
            context.remove_listener("response", self.response)
            await context.unroute("**/*", guard)
            for page in set(context.pages) - original:
                try:
                    await page.close()
                except Error:
                    pass

    async def follow(self, context, original):
        from playwright.async_api import Error
        clicked = set()
        idle = 0
        while idle < 12:
            if self.failure:
                raise BrowserFailure(self.failure)
            if self.downloads:
                download = self.downloads.pop()
                if not allowed(download.url, self.source_id) and not download.url.startswith("blob:https://" + self.host + "/"):
                    raise BrowserFailure("unsafe_redirect")
                return await read_download(download)
            if self.responses:
                try:
                    body = await self.responses.pop().body()
                    if body.startswith(b"%PDF-"):
                        return body
                except Error:
                    pass  # Chromium downloads do not expose response.body.
            pages = [p for p in context.pages if p not in original]
            if not pages:
                raise BrowserFailure("window_closed")
            page = pages[-1]
            try:
                if allowed(page.url, self.source_id) and len(clicked) < 3 and await page_action(page, self.source_id, clicked):
                    idle = 0
                    await asyncio.sleep(.45)
                    continue
            except Error:
                pass  # A navigation, popup or file download can interrupt the locator.
            idle += 1
            await asyncio.sleep(.25)
        body = (await page.locator("body").inner_text(timeout=1500))[:6000].lower()
        if any(s in body for s in ("verify you are human", "captcha", "checking your browser", "just a moment")):
            raise BrowserFailure("verification_required")
        if any(s in body for s in ("institutional login", "log in to access", "sign in to access", "purchase access")):
            raise BrowserFailure("login_required")
        raise BrowserFailure("download_failed" if clicked else "no_pdf_link")
