from __future__ import annotations

import json
import re
from html import unescape
from html.parser import HTMLParser
from urllib.parse import unquote, urljoin

from .utils import clean_abstract_text, clean_title_text, first_non_empty


ABSTRACT_SECTION_RE = re.compile(
    r"<(?:section|div)[^>]+(?:abstract|summary)[^>]*>(.*?)</(?:section|div)>",
    re.IGNORECASE | re.DOTALL,
)
TAG_RE = re.compile(r"<[^>]+>")
SCRIPT_STYLE_RE = re.compile(r"(?is)<(script|style|noscript)\b[^>]*>.*?</\1\s*>")
META_CONTENT_RE = re.compile(
    r'(?is)<meta[^>]+(?:name|property)=["\']([^"\']+)["\'][^>]+content=["\']([^"\']+)["\']'
)
HREF_RE = re.compile(r'(?is)<a[^>]+href=["\']([^"\']+)["\']')
META_REFRESH_RE = re.compile(
    r'(?is)<meta[^>]+http-equiv=["\']?refresh["\']?[^>]+content=["\'][^"\']*url=([^"\']+)["\']'
)
HIDDEN_REDIRECT_RE = re.compile(
    r'(?is)<input[^>]+(?:name|id)=["\'](?:redirectURL|redirect_url|redirect)["\'][^>]+value=["\']([^"\']+)["\']'
)


class MetadataHTMLParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.meta: dict[str, str] = {}
        self.title_parts: list[str] = []
        self.script_blobs: list[str] = []
        self.in_title = False
        self.current_script_is_json = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attr_map = {key.lower(): (value or "") for key, value in attrs}
        if tag.lower() == "meta":
            key = attr_map.get("name") or attr_map.get("property") or attr_map.get("itemprop")
            if key and "content" in attr_map:
                self.meta[key.lower()] = attr_map["content"]
        elif tag.lower() == "title":
            self.in_title = True
        elif tag.lower() == "script":
            self.current_script_is_json = attr_map.get("type", "").lower() == "application/ld+json"

    def handle_endtag(self, tag: str) -> None:
        if tag.lower() == "title":
            self.in_title = False
        elif tag.lower() == "script":
            self.current_script_is_json = False

    def handle_data(self, data: str) -> None:
        if self.in_title:
            self.title_parts.append(data)
        elif self.current_script_is_json:
            self.script_blobs.append(data)


def strip_tags(fragment: str) -> str:
    text = TAG_RE.sub(" ", SCRIPT_STYLE_RE.sub(" ", fragment))
    text = unescape(text)
    return clean_abstract_text(text)


def _extract_description_from_jsonld(script_blobs: list[str]) -> str:
    for blob in script_blobs:
        blob = blob.strip()
        if not blob:
            continue
        try:
            payload = json.loads(blob)
        except json.JSONDecodeError:
            continue
        candidates = payload if isinstance(payload, list) else [payload]
        for item in candidates:
            if not isinstance(item, dict):
                continue
            description = item.get("description")
            if isinstance(description, str) and description.strip():
                return clean_abstract_text(description)
    return ""


def extract_page_metadata(html: str) -> tuple[str, str]:
    parser = MetadataHTMLParser()
    parser.feed(html)

    title = clean_title_text(" ".join(parser.title_parts))
    meta = parser.meta
    abstract = first_non_empty(
        meta.get("citation_abstract", ""),
        meta.get("dc.description", ""),
        meta.get("description", ""),
        meta.get("og:description", ""),
        meta.get("twitter:description", ""),
        _extract_description_from_jsonld(parser.script_blobs),
    )

    if not abstract:
        match = ABSTRACT_SECTION_RE.search(html)
        if match:
            abstract = strip_tags(match.group(1))

    page_title = clean_title_text(
        first_non_empty(
            meta.get("citation_title", ""),
            meta.get("og:title", ""),
            meta.get("twitter:title", ""),
            title,
        )
    )
    return page_title, abstract


def extract_pdf_urls(html: str, base_url: str) -> list[str]:
    candidates: list[str] = []
    for key, content in META_CONTENT_RE.findall(html):
        if key.lower() in {"citation_pdf_url", "pdf_url"} and content.strip():
            candidates.append(urljoin(base_url, content.strip()))

    for href in HREF_RE.findall(html):
        clean = href.strip()
        lowered = clean.lower()
        if ".pdf" in lowered or "/pdf" in lowered:
            candidates.append(urljoin(base_url, clean))

    deduped: list[str] = []
    seen: set[str] = set()
    for item in candidates:
        if item not in seen:
            deduped.append(item)
            seen.add(item)
    return deduped


def extract_redirect_urls(html: str, base_url: str) -> list[str]:
    candidates: list[str] = []
    for raw in META_REFRESH_RE.findall(html):
        clean = unescape(raw).strip()
        if clean:
            candidates.append(urljoin(base_url, unquote(clean)))
    for raw in HIDDEN_REDIRECT_RE.findall(html):
        clean = unescape(raw).strip()
        if clean:
            candidates.append(urljoin(base_url, unquote(clean)))

    deduped: list[str] = []
    seen: set[str] = set()
    for item in candidates:
        if item and item not in seen:
            deduped.append(item)
            seen.add(item)
    return deduped


HTML_TEXT_EXTRACTOR_VERSION = "html_text_v2"
_WEB_CODE = re.compile(
    r"window\.\w+\s*=.{0,220}navigator\.userAgent|"
    r"(?:^|\s)html\s*\{[\w-]+\s*:[^{}]{1,150}\}\s*body\s*\{",
    re.I | re.S,
)
_SCIENCE_HEADING = re.compile(
    r"(?im)^(?:\d+(?:\.\d+)*\.?\s*)?"
    r"(introduction|materials and methods|methods|results|discussion|conclusions?)\b"
)
_BLOCK_TAGS = set("article body br div h1 h2 h3 h4 h5 h6 li main p section td tr".split())
_VOID_TAGS = set("area base br col embed hr img input link meta param source track wbr".split())
_HIDDEN_TAGS = set("aside footer form head header nav noscript script style template".split())
_CHROME_CLASSES = {"articlenavigation", "old-articlenavigation", "c-article-recommendations",
                   "c-article-recommendations-card", "articlebacklink", "c-article-section__jump-to"}


class ArticleTextParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.stack: list[tuple[str, bool, list[str] | None]] = []
        self.document: list[str] = []
        self.regions: list[tuple[int, list[str]]] = []

    def _append(self, text: str) -> None:
        if self.stack and self.stack[-1][1]:
            return
        self.document.append(text)
        for _, _, region in self.stack:
            if region is not None:
                region.append(text)

    def handle_starttag(self, tag, attrs):
        attributes = dict(attrs)
        classes = set((attributes.get("class") or "").lower().split())
        hidden = (
            (self.stack and self.stack[-1][1]) or tag in _HIDDEN_TAGS
            or "hidden" in attributes or attributes.get("aria-hidden") == "true"
            or attributes.get("role") in {"navigation", "complementary"}
            or bool(classes & _CHROME_CLASSES)
        )
        region = None
        if not hidden:
            priority = (3 if "data-article-body" in attributes or classes & {"article", "article-body"}
                        else 2 if tag == "article" else 1 if tag == "main" else 0)
            if priority:
                region = []
                self.regions.append((priority, region))
            if tag in _BLOCK_TAGS:
                self._append("\n\n")
        if tag not in _VOID_TAGS:
            self.stack.append((tag, bool(hidden), region))

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if tag not in _VOID_TAGS:
            self.handle_endtag(tag)

    def handle_endtag(self, tag):
        for index in range(len(self.stack) - 1, -1, -1):
            if self.stack[index][0] == tag:
                hidden = self.stack[index][1]
                del self.stack[index:]
                if not hidden and tag in _BLOCK_TAGS:
                    self._append("\n\n")
                break

    def handle_data(self, data):
        self._append(re.sub(r"\s+", " ", data))


def html_text_has_web_code(text: str) -> bool:
    return bool(_WEB_CODE.search(text[:12000]))


def _paragraphs(parts: list[str]) -> str:
    return "\n\n".join(line for block in "".join(parts).split("\n\n")
                       if (line := re.sub(r"\s+", " ", block).strip()))


def is_scientific_html_text(text: str) -> bool:
    return (
        len(text) >= 3000 and len(set(m.group(1).lower().removesuffix("s") for m in _SCIENCE_HEADING.finditer(text))) >= 2
        and not html_text_has_web_code(text)
        and not re.match(r"(?i)(?:access denied|just a moment|verify (?:that )?you are human)\b", text)
    )


def extract_full_text_from_html(html: str) -> tuple[str, bool]:
    parser = ArticleTextParser()
    parser.feed(html)
    parser.close()
    candidates = sorted(parser.regions, key=lambda region: region[0], reverse=True)
    for _, parts in candidates or [(0, parser.document)]:
        text = _paragraphs(parts)
        if is_scientific_html_text(text):
            return text, True
    return _paragraphs((candidates or [(0, parser.document)])[0][1]), False
