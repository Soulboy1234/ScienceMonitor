from __future__ import annotations

import json
import re
import shutil
import subprocess
from dataclasses import dataclass, field, replace
from html import unescape
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import quote, quote_plus, urlparse

from .article_source_text import (
    build_summary_packet_from_scientific_text,
    compact_scientific_text_for_summary,
    prepare_scientific_source_text,
)
# Compatibility re-export for existing callers of article_fetch.
from .article_source_cache import PDF_TEXT_EXTRACTOR_VERSION, load_article_source_cache, obsolete_html_source, write_article_source_cache
from .full_text_acquisition import acquire_full_text, cached_material, retry_due, restore_backoff, _public_url
from .source_quality import UnusableDocument, identity_matches, pdf_material, quality_issues
from .crossref import CrossrefClient
from .html_extract import abstract_with_indices, extract_full_text_from_html, extract_page_metadata, extract_pdf_urls, extract_redirect_urls, html_text_has_web_code, is_scientific_html_text, is_subscription_preview
from .http import HTTPClient
from .utils import canonical_doi, clean_abstract_text, clean_title_text


INVALID_PAGE_TITLES = {
    "redirecting",
    "redirect",
    "loading",
    "just a moment",
    "access denied",
    "please wait",
}


@dataclass(frozen=True)
class ArticlePageSnapshot:
    source_url: str = ""
    page_title: str = ""
    abstract: str = ""
    full_text: str = ""
    is_full_text: bool = False
    pdf_urls: list[str] = field(default_factory=list)
    redirect_urls: list[str] = field(default_factory=list)
    diagnostics: list[str] = field(default_factory=list)
    restricted_hosts: frozenset[str] = frozenset()


@dataclass(frozen=True)
class SummarySourceMaterial:
    doi: str = ""
    title: str = ""
    journal: str = ""
    url: str = ""
    authors: list[str] = field(default_factory=list)
    published_date: str = ""
    abstract: str = ""
    summary_text: str = ""
    source_kind: str = "missing"
    abstract_only: bool = False
    pdf_urls: list[str] = field(default_factory=list)
    scientific_text: str = ""
    cache_path: str = ""
    diagnostics: list[str] = field(default_factory=list)
    manual_search_urls: list[str] = field(default_factory=list)
    error: str = ""
    open_license: bool = False


def build_candidate_article_urls(doi: str = "", url: str = "", extra_urls: list[str] | None = None) -> list[str]:
    values = [*(extra_urls or []), url, build_doi_lookup_url(doi)]
    return list(dict.fromkeys(_normalize_resolver(value.strip()) for value in values if value and value.strip()))


def build_doi_lookup_url(doi: str) -> str:
    clean = canonical_doi(clean_abstract_text(doi)).replace("%2f", "/")
    if clean.startswith("10.1029/"):
        clean = clean.upper()
    return f"https://doi.org/{clean}" if clean else ""


def _normalize_resolver(url):
    # Publisher paths, queries and signed URLs can be case-sensitive.
    if re.fullmatch(r"https?://(?:dx\.)?doi\.org/10\.\d+(?:/|%2f)[^?#]+", url, re.I):
        return build_doi_lookup_url(url)
    return url


def fetch_article_page_snapshot(http: HTTPClient, candidate_urls: list[str], *, doi="", title="") -> ArticlePageSnapshot:
    best = ArticlePageSnapshot()
    pending = list(candidate_urls)
    seen: set[str] = set()
    restricted_hosts = set()
    diagnostics: list[str] = []
    for candidate in pending:
        candidate = _normalize_resolver(candidate)
        if len(seen) >= 8:
            break
        if candidate in seen or not _public_url(candidate):
            continue
        seen.add(candidate)
        try:
            html = http.get_text(candidate)
        except HTTPError as exc:
            diagnostics.append(f"{_diagnostic_host(candidate)}: HTTP {exc.code}")
            continue
        except Exception as exc:
            diagnostics.append(f"{_diagnostic_host(candidate)}: {type(exc).__name__}")
            continue

        identity = {}
        page_title, abstract = extract_page_metadata(html, identity=identity)
        pdf_urls = extract_pdf_urls(html, candidate)
        redirect_urls = extract_redirect_urls(html, candidate)
        for redirect_url in redirect_urls:
            if redirect_url not in seen and redirect_url not in pending:
                pending.append(redirect_url)
        full_text, is_full_text = extract_full_text_from_html(html)
        cover = identity["doi"] + "\n" + (page_title or full_text[:1500])
        if (doi or title) and (is_full_text or abstract or page_title) and not identity_matches(cover, doi, title):
            diagnostics.append(f"{_diagnostic_host(candidate)}: identity_mismatch")
            is_full_text, page_title, abstract = False, "", ""
        full_text = prepare_scientific_source_text(full_text) if is_full_text else full_text
        is_full_text = is_full_text and is_scientific_html_text(full_text) and not quality_issues(full_text)
        if html_text_has_web_code(abstract) or page_title.strip(" .!").lower() in INVALID_PAGE_TITLES:
            abstract = ""
        if is_subscription_preview(full_text):
            diagnostics.append(f"{_diagnostic_host(candidate)}: subscription_preview")
            restricted_hosts.add(urlparse(candidate).hostname)
            pdf_urls = []
        elif not is_full_text and full_text and len(full_text) >= 3000:
            diagnostics.append(f"{_diagnostic_host(candidate)}: 网页未通过正文质量验证")
        current = ArticlePageSnapshot(
            source_url=candidate,
            page_title=page_title,
            abstract=abstract,
            full_text=full_text if is_full_text else "",
            is_full_text=is_full_text,
            pdf_urls=pdf_urls,
            redirect_urls=redirect_urls,
            diagnostics=list(diagnostics),
        )
        if current.is_full_text:
            return current
        if _page_snapshot_score(current) > _page_snapshot_score(best):
            best = current
    return replace(best, diagnostics=diagnostics, restricted_hosts=frozenset(restricted_hosts))


def cached_summary_material(cached, doi, title, journal, url, authors, published_date, abstract):
    source_url = cached.get("source_url") or ""
    abstract = abstract_with_indices(cached["scientific_text"], abstract)
    return SummarySourceMaterial(doi=doi, title=title, journal=journal, url=source_url if _public_url(source_url) else url or build_doi_lookup_url(doi),
        authors=list(authors or []), published_date=published_date, abstract=abstract,
        summary_text=build_summary_packet_from_scientific_text(cached["scientific_text"], abstract_override=abstract),
        scientific_text=cached["scientific_text"], source_kind=cached["source_kind"], cache_path=cached.get("cache_path", ""))


def resolve_summary_source_material(
    *,
    doi: str,
    url: str,
    title: str,
    journal: str,
    abstract: str,
    authors: list[str] | None,
    published_date: str,
    http: HTTPClient,
    crossref: CrossrefClient,
    local_pdf_path: Path | None = None,
    project_root: Path | None = None,
    local_pdf_page_limit: int = 6,
    retry_full_text: bool = False,
    refresh_full_text: bool = False,
) -> SummarySourceMaterial:
    cached = cached_material(project_root, doi, title) if local_pdf_path is None else None
    if cached and not refresh_full_text:
        return cached_summary_material(cached, doi, title, journal, url, authors, published_date, abstract)
    obsolete_html = project_root is not None and obsolete_html_source(project_root, doi, title)
    if (cooldown := _summary_cooldown_material(project_root, local_pdf_path, retry_full_text or refresh_full_text, doi, title, journal, url, authors, published_date, abstract)) is not None:
        return cooldown
    if isinstance(http, HTTPClient):
        http._paper_diagnostic_start = len(http.source_policy.diagnostics)
    diagnostics = ["历史网页全文抽取需复验"] if obsolete_html else []
    provenance = {}
    try:
        local_pdf_full_text, local_pdf_summary = _extract_local_pdf_text(
            local_pdf_path, project_root=project_root, page_limit=local_pdf_page_limit,
            doi=doi, title=title, provenance=provenance)
    except (OSError, UnusableDocument) as exc:
        diagnostics.append(f"local_pdf: {exc}")
        local_pdf_full_text, local_pdf_summary = "", ""
    restore_backoff(project_root, doi, title, http)
    crossref_meta = None if local_pdf_full_text and provenance else _lookup_source_metadata(crossref, doi, title, diagnostics)
    page_snapshot = ArticlePageSnapshot()
    if not local_pdf_full_text:
        urls = build_candidate_article_urls(doi, url, extra_urls=[(crossref_meta or {}).get("url", "")])
        page_snapshot = fetch_article_page_snapshot(http, urls, doi=doi, title=title)

    clean_stored_abstract = clean_abstract_text(abstract)
    crossref_abstract = clean_abstract_text(str((crossref_meta or {}).get("abstract", "") or ""))
    best_abstract = _prefer_longer(page_snapshot.abstract, clean_stored_abstract, crossref_abstract)
    diagnostics.extend(page_snapshot.diagnostics)
    diagnostics.extend(_metadata_diagnostics(page_snapshot, crossref_meta, crossref_abstract))
    external_material = None
    if not best_abstract and doi.strip() and not local_pdf_full_text and not page_snapshot.is_full_text:
        external_material = resolve_external_abstract_material(
            doi=doi,
            title=title,
            http=http,
        )
        diagnostics.extend(external_material.diagnostics)
        if external_material.abstract:
            best_abstract = external_material.abstract
    scientific_text = ""
    cache_path = ""
    if local_pdf_full_text:
        source_kind = "local_pdf_full_text"
        summary_text = build_summary_packet_from_scientific_text(local_pdf_full_text, abstract_override=best_abstract) or local_pdf_summary
        scientific_text = local_pdf_full_text
        abstract_only = False
    elif page_snapshot.is_full_text:
        source_kind = "html_full_text"
        scientific_text = page_snapshot.full_text
        best_abstract = abstract_with_indices(scientific_text, best_abstract)
        summary_text = build_summary_packet_from_scientific_text(scientific_text, abstract_override=best_abstract)
        abstract_only = False
    else:
        source_kind, summary_text = _abstract_fallback(page_snapshot, crossref_abstract, clean_stored_abstract, external_material, best_abstract)
        abstract_only = bool(summary_text)

    acquired = {}
    if not scientific_text and project_root is not None:
        acquired = acquire_full_text(project_root, doi, title, http,
            list((crossref_meta or {}).get("pdf_urls", []) or []) + page_snapshot.pdf_urls + (external_material.pdf_urls if external_material else []),
            journal=journal, diagnostics=diagnostics, retry=retry_full_text, refresh=refresh_full_text,
            restricted_hosts=page_snapshot.restricted_hosts)
        diagnostics = acquired.get("diagnostics", diagnostics)
        if acquired.get("scientific_text"):
            scientific_text = acquired["scientific_text"]
            source_kind, abstract_only = acquired["source_kind"], False
            best_abstract = abstract_with_indices(scientific_text, best_abstract)
            summary_text = build_summary_packet_from_scientific_text(scientific_text, abstract_override=best_abstract)
            cache_path = acquired.get("cache_path", "")

    resolved_title = _prefer_title(
        page_snapshot.page_title,
        str((crossref_meta or {}).get("title", "") or ""),
        title,
    )
    resolved_journal = clean_title_text(str((crossref_meta or {}).get("journal", "") or "") or journal)
    resolved_url = (
        acquired.get("source_url", "") or page_snapshot.source_url
        or (external_material.source_url if external_material else "")
        or str((crossref_meta or {}).get("url", "") or "")
        or url.strip()
        or build_doi_lookup_url(doi)
    )
    resolved_authors = list(authors or []) or list((crossref_meta or {}).get("authors", []) or [])
    resolved_published = str((crossref_meta or {}).get("published_date", "") or published_date or "")
    resolved_pdf_urls = list((crossref_meta or {}).get("pdf_urls", []) or [])
    for item in page_snapshot.pdf_urls:
        if item not in resolved_pdf_urls:
            resolved_pdf_urls.append(item)
    if external_material:
        for item in external_material.pdf_urls:
            if item not in resolved_pdf_urls:
                resolved_pdf_urls.append(item)
    manual_search_urls = build_manual_search_urls(
        doi=str((crossref_meta or {}).get("doi", "") or doi).strip(),
        title=resolved_title or title,
        url=resolved_url,
        extra_urls=page_snapshot.redirect_urls,
    )
    if project_root is not None and scientific_text and not cache_path:
        cache_path = write_article_source_cache(
            project_root,
            doi=str((crossref_meta or {}).get("doi", "") or doi).strip(),
            title=resolved_title,
            journal=resolved_journal,
            source_kind=source_kind,
            source_url=resolved_url,
            pdf_path=str(local_pdf_path or "") if local_pdf_full_text else "",
            provenance=provenance or {"identity_verified": page_snapshot.is_full_text},
            scientific_text=scientific_text,
            summary_packet=summary_text,
            pdf_page_limit=local_pdf_page_limit if source_kind == "local_pdf_full_text" else None,
        )

    return SummarySourceMaterial(
        doi=str((crossref_meta or {}).get("doi", "") or doi).strip(),
        title=resolved_title,
        journal=resolved_journal,
        url=resolved_url,
        authors=resolved_authors,
        published_date=resolved_published,
        abstract=best_abstract,
        summary_text=summary_text,
        source_kind=source_kind,
        abstract_only=abstract_only,
        pdf_urls=resolved_pdf_urls,
        open_license=bool((crossref_meta or {}).get('open_license')),
        scientific_text=scientific_text,
        cache_path=cache_path,
        diagnostics=_dedupe_text_items(diagnostics),
        manual_search_urls=manual_search_urls,
    )


def _lookup_source_metadata(crossref, doi, title, diagnostics):
    try:
        crossref_meta = crossref.lookup_work_by_doi(doi) if doi.strip() else None
        if crossref_meta is None and not doi.strip() and title.strip():
            crossref_meta = crossref.lookup_work_by_title(title)
    except Exception as exc:
        crossref_meta = None
        diagnostics.append(f"Crossref: {type(exc).__name__} {getattr(exc, 'code', '')}")

    if crossref_meta and ((doi and str(crossref_meta.get("doi") or doi).lower() != doi.lower())
            or (not doi and not identity_matches(str(crossref_meta.get("title") or ""), "", title))):
        diagnostics.append("Crossref: identity_mismatch")
        return None
    return crossref_meta


def _abstract_fallback(snapshot, crossref_abstract, stored, external, best):
    if snapshot.abstract:
        return "page_abstract", best
    if crossref_abstract:
        return "crossref_abstract", best
    if stored:
        return "stored_abstract", stored
    if external and external.abstract:
        return external.source_kind, external.abstract
    return ("publisher_redirect_only" if snapshot.redirect_urls else "missing"), ""


@dataclass(frozen=True)
class ExternalAbstractMaterial:
    abstract: str = ""
    source_kind: str = ""
    source_url: str = ""
    pdf_urls: list[str] = field(default_factory=list)
    diagnostics: list[str] = field(default_factory=list)


def resolve_external_abstract_material(*, doi: str, title: str, http: HTTPClient) -> ExternalAbstractMaterial:
    diagnostics: list[str] = []
    openalex = _lookup_openalex_abstract(doi, http=http)
    diagnostics.extend(openalex.diagnostics)
    if openalex.abstract:
        return openalex

    semantic = _lookup_semantic_scholar_abstract(doi, http=http)
    diagnostics.extend(semantic.diagnostics)
    if semantic.abstract:
        return ExternalAbstractMaterial(
            abstract=semantic.abstract,
            source_kind=semantic.source_kind,
            source_url=semantic.source_url,
            pdf_urls=semantic.pdf_urls,
            diagnostics=_dedupe_text_items(diagnostics),
        )

    arxiv_ids = _arxiv_ids_from_urls(openalex.pdf_urls + ([openalex.source_url] if openalex.source_url else []))
    arxiv = _lookup_arxiv_abstract(arxiv_ids=arxiv_ids, title=title, http=http)
    diagnostics.extend(arxiv.diagnostics)
    if arxiv.abstract:
        return ExternalAbstractMaterial(
            abstract=arxiv.abstract,
            source_kind=arxiv.source_kind,
            source_url=arxiv.source_url,
            pdf_urls=arxiv.pdf_urls,
            diagnostics=_dedupe_text_items(diagnostics),
        )
    return ExternalAbstractMaterial(diagnostics=_dedupe_text_items(diagnostics))


def _lookup_openalex_abstract(doi: str, *, http: HTTPClient) -> ExternalAbstractMaterial:
    clean_doi = clean_abstract_text(doi).strip()
    if not clean_doi:
        return ExternalAbstractMaterial(diagnostics=["OpenAlex: no doi"])
    url = f"https://api.openalex.org/works/https://doi.org/{clean_doi}"
    try:
        payload = json.loads(http.get_text(url, headers={"Accept": "application/json"}))
    except HTTPError as exc:
        return ExternalAbstractMaterial(diagnostics=[f"OpenAlex: HTTP {exc.code}"])
    except Exception as exc:
        return ExternalAbstractMaterial(diagnostics=[f"OpenAlex: {type(exc).__name__}"])
    if not isinstance(payload, dict) or (payload.get("doi") and str(payload['doi']).lower().removeprefix('https://doi.org/') != clean_doi.lower()):
        return ExternalAbstractMaterial(diagnostics=["OpenAlex: identity_mismatch"])
    abstract = _openalex_abstract_from_inverted_index(payload.get("abstract_inverted_index"))
    open_access = payload.get("open_access") if isinstance(payload.get("open_access"), dict) else {}
    primary = payload.get("primary_location") if isinstance(payload.get("primary_location"), dict) else {}
    oa_url = str(open_access.get("oa_url", "") or "").strip()
    source_url = oa_url or str(primary.get("landing_page_url", "") or payload.get("doi", "") or "").strip()
    pdf_urls = [item for item in [oa_url] if item]
    if abstract:
        return ExternalAbstractMaterial(
            abstract=abstract,
            source_kind="openalex_abstract",
            source_url=source_url,
            pdf_urls=pdf_urls,
            diagnostics=["OpenAlex: abstract"],
        )
    return ExternalAbstractMaterial(
        source_url=source_url,
        pdf_urls=pdf_urls,
        diagnostics=["OpenAlex: no abstract"],
    )


def _lookup_semantic_scholar_abstract(doi: str, *, http: HTTPClient) -> ExternalAbstractMaterial:
    clean_doi = clean_abstract_text(doi).strip()
    if not clean_doi:
        return ExternalAbstractMaterial(diagnostics=["Semantic Scholar: no doi"])
    url = (
        "https://api.semanticscholar.org/graph/v1/paper/"
        f"DOI:{quote(clean_doi, safe='')}?fields=title,abstract,url,openAccessPdf"
    )
    try:
        payload = json.loads(http.get_text(url, headers={"Accept": "application/json"}))
    except HTTPError as exc:
        return ExternalAbstractMaterial(diagnostics=[f"Semantic Scholar: HTTP {exc.code}"])
    except Exception as exc:
        return ExternalAbstractMaterial(diagnostics=[f"Semantic Scholar: {type(exc).__name__}"])
    if not isinstance(payload, dict):
        return ExternalAbstractMaterial(diagnostics=["Semantic Scholar: invalid response"])
    identifiers = payload.get("externalIds") or {}
    if isinstance(identifiers, dict) and identifiers.get("DOI") and str(identifiers["DOI"]).lower() != clean_doi.lower():
        return ExternalAbstractMaterial(diagnostics=["Semantic Scholar: identity_mismatch"])
    abstract = clean_abstract_text(str(payload.get("abstract", "") or ""))
    open_pdf = payload.get("openAccessPdf") if isinstance(payload.get("openAccessPdf"), dict) else {}
    pdf_url = str(open_pdf.get("url", "") or "").strip()
    source_url = str(payload.get("url", "") or pdf_url or "").strip()
    if abstract:
        return ExternalAbstractMaterial(
            abstract=abstract,
            source_kind="semantic_scholar_abstract",
            source_url=source_url,
            pdf_urls=[pdf_url] if pdf_url else [],
            diagnostics=["Semantic Scholar: abstract"],
        )
    return ExternalAbstractMaterial(
        source_url=source_url,
        pdf_urls=[pdf_url] if pdf_url else [],
        diagnostics=["Semantic Scholar: no abstract"],
    )


def _lookup_arxiv_abstract(*, arxiv_ids: list[str], title: str, http: HTTPClient) -> ExternalAbstractMaterial:
    ids = _dedupe_text_items(arxiv_ids)
    urls: list[str] = []
    if ids:
        urls.append("https://export.arxiv.org/api/query?id_list=" + ",".join(quote(item, safe="") for item in ids))
    clean_title = clean_title_text(title)
    if clean_title:
        urls.append("https://export.arxiv.org/api/query?search_query=ti:" + quote_plus(f'"{clean_title}"') + "&start=0&max_results=3")
    if not urls:
        return ExternalAbstractMaterial(diagnostics=["arXiv: no query"])
    diagnostics: list[str] = []
    for url in urls:
        try:
            xml_text = http.get_text(url, headers={"Accept": "application/atom+xml"})
        except HTTPError as exc:
            diagnostics.append(f"arXiv: HTTP {exc.code}")
            continue
        except Exception as exc:
            diagnostics.append(f"arXiv: {type(exc).__name__}")
            continue
        abstract, source_url, pdf_url = _parse_arxiv_atom_abstract(xml_text, expected_title=clean_title)
        if abstract:
            return ExternalAbstractMaterial(
                abstract=abstract,
                source_kind="arxiv_abstract",
                source_url=source_url,
                pdf_urls=[pdf_url] if pdf_url else [],
                diagnostics=_dedupe_text_items(diagnostics + ["arXiv: abstract"]),
            )
        diagnostics.append("arXiv: not found")
    return ExternalAbstractMaterial(diagnostics=_dedupe_text_items(diagnostics))


def _openalex_abstract_from_inverted_index(value: object) -> str:
    if not isinstance(value, dict) or not value:
        return ""
    positioned: list[tuple[int, str]] = []
    for word, raw_positions in value.items():
        if not isinstance(raw_positions, list):
            continue
        for raw_position in raw_positions:
            try:
                positioned.append((int(raw_position), str(word)))
            except Exception:
                continue
    if not positioned:
        return ""
    return clean_abstract_text(" ".join(word for _, word in sorted(positioned)))


def _arxiv_ids_from_urls(urls: list[str]) -> list[str]:
    ids: list[str] = []
    for raw_url in urls:
        parsed = urlparse(str(raw_url or "").strip())
        if "arxiv.org" not in parsed.netloc.lower():
            continue
        match = re.search(r"/(?:abs|pdf)/([^/?#]+)", parsed.path)
        if not match:
            continue
        arxiv_id = match.group(1).removesuffix(".pdf").strip()
        if arxiv_id:
            ids.append(arxiv_id)
    return _dedupe_text_items(ids)


def _parse_arxiv_atom_abstract(xml_text: str, *, expected_title: str = "") -> tuple[str, str, str]:
    entries = re.findall(r"(?is)<entry>(.*?)</entry>", str(xml_text or ""))
    expected = re.sub(r"\s+", " ", expected_title or "").strip().lower()
    for entry in entries:
        title = clean_title_text(_strip_xml_tags(_first_xml_block(entry, "title")))
        if expected and not identity_matches(title, "", expected):
            continue
        summary = clean_abstract_text(_strip_xml_tags(_first_xml_block(entry, "summary")))
        if not summary:
            continue
        source_url = _strip_xml_tags(_first_xml_block(entry, "id"))
        pdf_url = ""
        pdf_match = re.search(r'(?is)<link[^>]+title=["\']pdf["\'][^>]+href=["\']([^"\']+)["\']', entry)
        if pdf_match:
            pdf_url = pdf_match.group(1).strip()
        return summary, source_url, pdf_url
    return "", "", ""


def _first_xml_block(xml_text: str, tag: str) -> str:
    match = re.search(rf"(?is)<{re.escape(tag)}[^>]*>(.*?)</{re.escape(tag)}>", xml_text)
    return match.group(1) if match else ""


def _strip_xml_tags(value: str) -> str:
    return unescape(re.sub(r"(?is)<[^>]+>", " ", value or ""))


def build_manual_search_urls(*, doi: str = "", title: str = "", url: str = "", extra_urls: list[str] | None = None) -> list[str]:
    urls: list[str] = []
    clean_doi = clean_abstract_text(doi).strip()
    clean_title = clean_title_text(title)
    if clean_doi:
        urls.append(build_doi_lookup_url(clean_doi))
    if url:
        urls.append(url.strip())
    for item in extra_urls or []:
        if item:
            urls.append(str(item).strip())
    query = clean_title or clean_doi
    if query:
        urls.append("https://scholar.google.com/scholar?q=" + quote_plus(query))
        urls.append("https://www.google.com/search?q=" + quote_plus(query + " abstract"))
        urls.append("https://www.researchgate.net/search/publication?q=" + quote_plus(query))
    return _dedupe_text_items(urls)


def _extract_local_pdf_text(pdf_path, *, project_root=None, page_limit=6, doi="", title="", provenance=None):
    if pdf_path is None or not pdf_path.is_file():
        return "", ""
    executable = shutil.which("pdftotext")
    if not executable and project_root and (project_root / ".venv/bin/pdftotext").is_file():
        executable = str(project_root / ".venv/bin/pdftotext")

    def fallback():
        if executable:
            for layout in (False, True):
                raw = _run_pdftotext(executable, pdf_path, page_limit=page_limit, layout=layout)
                yield "pdftotext-layout" if layout else "pdftotext", raw.rstrip("\f\n")

    try:
        text, details = pdf_material(pdf_path.read_bytes(), doi, title, page_limit, fallback)
    except UnusableDocument:
        # The legacy text-only helper may use the system extractor for a file
        # PyMuPDF cannot open. This path never supplies validated source data.
        if provenance is not None:
            raise
        text = max((prepare_scientific_source_text(t) for _, t in fallback()), key=len, default="")
    else:
        if provenance is not None:
            provenance.update(details)
    return text, build_summary_packet_from_scientific_text(text)


def _run_pdftotext(pdftotext_bin: str, pdf_path: Path, *, page_limit: int, layout: bool) -> str:
    try:
        command = [pdftotext_bin]
        if layout:
            command.append("-layout")
        command.extend(["-f", "1"])
        if page_limit > 0:
            command.extend(["-l", str(page_limit)])
        command.extend([str(pdf_path), "-"])
        result = subprocess.run(
            command,
            check=True,
            capture_output=True, timeout=60,
            text=True,
        )
    except Exception:
        return ""
    return str(result.stdout or "")


def extract_pdf_scientific_text(pdf_path: Path, *, project_root: Path | None = None, page_limit: int = 6, **context) -> str:
    return _extract_local_pdf_text(pdf_path, project_root=project_root, page_limit=page_limit, **context)[0]


def _compact_pdf_text_for_summary(raw_text: str, *, max_chars: int = 6000) -> str:
    return compact_scientific_text_for_summary(raw_text, max_chars=max_chars)


def _page_snapshot_score(snapshot: ArticlePageSnapshot) -> int:
    return (
        (100000 if snapshot.is_full_text else 0)
        + len(snapshot.abstract)
        + len(snapshot.pdf_urls) * 200
        + len(snapshot.page_title)
    )


def _prefer_longer(*values: str) -> str:
    best = ""
    for value in values:
        clean = clean_abstract_text(value)
        if len(clean) > len(best):
            best = clean
    return best


def _prefer_title(*values: str) -> str:
    for value in values:
        clean = clean_title_text(value)
        if clean and not _is_invalid_page_title(clean):
            return clean
    return ""


def _dedupe_text_items(items: list[str]) -> list[str]:
    deduped: list[str] = []
    seen: set[str] = set()
    for item in items:
        clean = clean_abstract_text(str(item or "")).strip()
        if not clean or clean in seen:
            continue
        deduped.append(clean)
        seen.add(clean)
    return deduped


def _diagnostic_host(url: str) -> str:
    parsed = urlparse(str(url or "").strip())
    if parsed.netloc:
        return parsed.netloc
    return clean_abstract_text(url)[:80] or "source"


def _is_invalid_page_title(value: str) -> bool:
    clean = clean_title_text(value).strip().lower()
    if not clean:
        return True
    return clean in INVALID_PAGE_TITLES or clean.startswith("redirecting")


def _summary_cooldown_material(root, local_pdf_path, retry, doi, title, journal, url, authors, published_date, abstract):
    if root is None or local_pdf_path is not None or retry or retry_due(root, doi, title):
        return None
    return SummarySourceMaterial(doi=doi,title=title,journal=journal,url=url,authors=list(authors or []),published_date=published_date,
        abstract=abstract,summary_text=abstract,source_kind="stored_abstract" if abstract else "missing",abstract_only=bool(abstract),
        diagnostics=["skipped_cooldown: previous source attempts have not reached their retry time"])


def _metadata_diagnostics(snapshot, metadata, abstract):
    messages = ["Crossref: " + ("not found" if metadata is None else "abstract" if abstract else "no abstract")]
    if snapshot.redirect_urls:
        messages.append("Publisher redirect: " + ", ".join(snapshot.redirect_urls[:2]))
    return messages
