"""Public publisher destinations for the user's regular Chrome. No profile access."""
from __future__ import annotations

import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
from urllib.parse import quote, unquote, urlsplit


class BrowserFailure(Exception):
    """Only stable reason codes are shown to the user."""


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
        if not url or re.search(r"[\s\x00-\x1f<>\\]", url):
            return False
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
    if allowed(url, source) and urlsplit(url).hostname not in ("doi.org", "dx.doi.org") and not urlsplit(url).query and not urlsplit(url).fragment:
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
    return url.split("?")[0].split("#")[0] if allowed(url, source) else ""


def quota_until(policy, host, url=""):
    from .source_backoff import url_key
    with policy.lock:
        host_until = max((until for (site, _), until in policy.cooldowns.items() if site == host), default=0)
        return max(host_until, policy.url_denials.get(url_key(url), 0)) if url else host_until


def within_quota(policy, host):
    return quota_until(policy, host) <= policy.clock()


def open_chrome(url):
    if sys.platform == "darwin":
        cmd = ["/usr/bin/open", "-g", "-a", "Google Chrome", url]
    else:
        exe = shutil.which("google-chrome") or shutil.which("chrome")
        if not exe and os.name == "nt":
            exe = next((str(p) for key in ("LOCALAPPDATA", "PROGRAMFILES", "PROGRAMFILES(X86)")
                        if os.getenv(key) and (p := Path(os.environ[key]) / "Google/Chrome/Application/chrome.exe").is_file()), None)
        if not exe:
            raise BrowserFailure("browser_unavailable")
        cmd = [exe, url]
    try:
        child = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        if sys.platform == "darwin" and child.wait(timeout=4):
            raise BrowserFailure("browser_unavailable")
    except (OSError, subprocess.TimeoutExpired):
        raise BrowserFailure("browser_unavailable") from None


def pdf_link(row, material):
    """Use the publisher's PDF action, never a supplementary file or a login redirect."""
    source, doi = row["source_id"], str(row.get("doi") or "").lower()
    if "wiley.com" in PUBLISHERS[source]:
        if not material.open_license or not re.fullmatch(r"10\.1029/[\da-z]+", doi):
            raise BrowserFailure("wiley_manual")
        return "https://agupubs.onlinelibrary.wiley.com/doi/pdfdirect/" + doi.upper() + "?download=true"
    for link in material.pdf_urls:
        if not allowed(link, source):
            continue
        parts = urlsplit(link)
        path = unquote(parts.path).lower()
        if (not re.search(r"(?:\.pdf$|/pdf(?:direct)?(?:/|$))", path)
                or re.search("supplement|appendix|supporting|figure|logout|redirect|附件|补充", unquote(link).lower())
                or parts.hostname in ("doi.org", "dx.doi.org") or parts.hostname.startswith("api.")
                or parts.query not in ("", "download=true", "download=1")
                or (other := re.search(r"10\.\d{4,9}/[^?#]+", path)) and doi and other[0] not in (doi, doi+".pdf", doi+"/pdf")):
            continue
        return link.split("#")[0]
    if re.fullmatch(r"10\.3847/[\da-z.-]+/[\da-z]+", doi) and "iop.org" in PUBLISHERS[source]:
        return "https://iopscience.iop.org/article/" + doi + "/pdf"
    if re.fullmatch(r"10\.1038/s[\da-z-]+", doi) and "nature.com" in PUBLISHERS[source]:
        return "https://www.nature.com/articles/" + doi.split("/")[1] + ".pdf"
    if re.fullmatch(r"10\.1007/s[\da-z-]+", doi) and "springer.com" in PUBLISHERS[source]:
        return "https://link.springer.com/content/pdf/" + doi + ".pdf"
    raise BrowserFailure("no_pdf_link")
