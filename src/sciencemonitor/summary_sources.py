"""Source material transfer and explicit abstract fallback, independent of rendering."""
from sqlite3 import Row

from .article_fetch import SummarySourceMaterial, build_manual_search_urls, cached_summary_material
from .full_text_acquisition import cached_material
from .article_summary_markdown import clean_source_text, clean_text
from .article_summary_meta import display_title, parse_authors

def apply_summary_source_material(row: Row, source_material) -> dict:
    summary_text = clean_source_text(source_material.summary_text)
    if len(summary_text) > 18000:
        summary_text = summary_text[:18000].rsplit(" ", 1)[0].strip() + "\n..."
    result = dict(row)
    if source_material.title:
        result["title"] = source_material.title
    if source_material.url:
        result["url"] = source_material.url
    if source_material.doi:
        result["doi"] = source_material.doi
    if source_material.journal:
        result["source_name"] = source_material.journal
        result["journal_title"] = source_material.journal
    if source_material.authors:
        result["authors"] = "\n".join(source_material.authors)
    if source_material.published_date:
        result["published_date"] = source_material.published_date
    if summary_text:
        result["abstract"] = summary_text
    elif source_material.abstract:
        result["abstract"] = source_material.abstract
    if source_material.scientific_text and not source_material.abstract_only:
        result["summary_full_text"] = clean_source_text(source_material.scientific_text)
    result["summary_source_kind"] = source_material.source_kind
    if source_material.cache_path:
        result["source_text_cache_path"] = source_material.cache_path
    diagnostics = list(getattr(source_material, "diagnostics", []) or [])
    if diagnostics:
        result["summary_source_diagnostics"] = "\n".join(str(item).strip() for item in diagnostics if str(item).strip())
    manual_search_urls = list(getattr(source_material, "manual_search_urls", []) or [])
    if manual_search_urls:
        result["summary_manual_search_urls"] = "\n".join(str(item).strip() for item in manual_search_urls if str(item).strip())
    if getattr(source_material, "error", ""):
        result["summary_source_error"] = getattr(source_material, "error", "")
    return result

def fallback_source_material(row: Row, *, error: Exception) -> SummarySourceMaterial:
    abstract = clean_source_text(clean_text(row["abstract"]))
    source_kind = "stored_abstract" if abstract else "missing"
    return SummarySourceMaterial(
        doi=clean_text(row["doi"]),
        title=display_title(row),
        journal=clean_text(row["source_name"] or row["journal_title"]),
        url=clean_text(row["url"]),
        authors=parse_authors(str(row["authors"] or "")),
        published_date=clean_text(row["published_date"]),
        abstract=abstract,
        summary_text=abstract,
        source_kind=source_kind,
        abstract_only=bool(abstract),
        pdf_urls=[],
        scientific_text="",
        cache_path="",
        diagnostics=[f"Source resolver: {type(error).__name__}"],
        manual_search_urls=build_manual_search_urls(
            doi=clean_text(row["doi"]),
            title=display_title(row),
            url=clean_text(row["url"]),
        ),
        error=str(error),
    )


def pdf_target(row, rebuild):
    return (row["doi"] or row["title"]).casefold() in rebuild["targets"]


def matched_full_text(project, row):
    cached = cached_material(project, row["doi"], row["title"])
    if not cached:
        raise ValueError("选定的全文已变更或不可读取，请重新导入后重建。")
    return cached_summary_material(cached, row["doi"], row["title"], row["source_name"], row["url"],
                                   parse_authors(row["authors"]), row["published_date"], row["abstract"])
