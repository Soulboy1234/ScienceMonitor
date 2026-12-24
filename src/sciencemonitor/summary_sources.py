"""Source material transfer and explicit abstract fallback, independent of rendering."""
from sqlite3 import Row

from . import scientific_brief
from .analysis_capacity import IncompleteAnalysis, ScientificConflict, reusable_analysis
from .article_fetch import SummarySourceMaterial, build_manual_search_urls, cached_summary_material
from .full_text_acquisition import cached_material
from .article_summary_markdown import clean_source_text, clean_text
from .article_summary_meta import display_title, parse_authors
from .llm import AnalysisProviderInvalidOutput, AnalysisProviderTimeout
from .run_events import active_run
from .summary_coverage import body_hash, reviewed_article
from .task_model import route_key

def apply_summary_source_material(row: Row, source_material) -> dict:
    summary_text = clean_source_text(source_material.summary_text)
    if len(summary_text) > 18000:
        summary_text = summary_text[:18000].rsplit(" ", 1)[0].strip() + "\n..."
    result = dict(row)
    for key in ("title", "url", "doi", "published_date"):
        if value := getattr(source_material, key):
            result[key] = value
    if source_material.journal:
        result["source_name"] = result["journal_title"] = source_material.journal
    if source_material.authors:
        result["authors"] = "\n".join(source_material.authors)
    if abstract := summary_text or source_material.abstract:
        result["abstract"] = abstract
    if source_material.scientific_text and not source_material.abstract_only:
        result["summary_full_text"] = clean_source_text(source_material.scientific_text)
    result["summary_source_kind"] = source_material.source_kind
    if source_material.cache_path:
        result["source_text_cache_path"] = source_material.cache_path
    for key, target in (("diagnostics", "summary_source_diagnostics"), ("manual_search_urls", "summary_manual_search_urls")):
        if values := getattr(source_material, key, None):
            result[target] = "\n".join(str(item).strip() for item in values if str(item).strip())
    if getattr(source_material, "error", ""):
        result["summary_source_error"] = getattr(source_material, "error", "")
    return result

def fallback_source_material(row: Row, *, error: Exception) -> SummarySourceMaterial:
    abstract = clean_source_text(clean_text(row["abstract"]))
    doi, title, url = clean_text(row["doi"]), display_title(row), clean_text(row["url"])
    return SummarySourceMaterial(
        doi=doi, title=title, url=url, journal=clean_text(row["source_name"] or row["journal_title"]),
        authors=parse_authors(str(row["authors"] or "")),
        published_date=clean_text(row["published_date"]),
        abstract=abstract, summary_text=abstract, abstract_only=bool(abstract),
        source_kind="stored_abstract" if abstract else "missing",
        diagnostics=[f"Source resolver: {type(error).__name__}"],
        manual_search_urls=build_manual_search_urls(doi=doi, title=title, url=url),
        error=str(error),
    )


def incomplete_reason(error, row):
    if isinstance(error, ScientificConflict):
        return "科学事实冲突，需人工复核。"
    if isinstance(error, scientific_brief.BriefUnavailable):
        return str(error)
    if not dict(row).get("summary_full_text"):
        return "摘要分析未完成，可重试该篇。"
    return "全文分块分析未完成，可重试尚未完成的分块。"


def _check_failure(error):
    # A chunk failure can wrap an explicit conflict or an unrelated policy failure.
    cause = error
    while cause is not None:
        if isinstance(cause, ScientificConflict):
            raise cause
        if not isinstance(cause, IncompleteAnalysis):
            raise error
        cause = cause.__cause__


def analyze_source(row, effective, material, engine, previous, analyze):
    """An independent abstract may replace a partial reading only if it passes review."""
    run = active_run()
    full = dict(effective).get("summary_full_text")
    abstract = clean_source_text(row["abstract"])
    if (not scientific_brief.enabled(engine) or previous is not None or getattr(run, "pdf_rebuild", None)
            or not full or not abstract or clean_text(abstract) == clean_text(full)):
        return effective, material, analyze(effective)
    partial = None
    try:
        partial = analyze(effective)
        review = (getattr(partial, "coverage", None) or {}).get("science_review", {})
        if review.get("brief") != scientific_brief.SIGNATURE or review.get("status") != "needs_review":
            return effective, material, partial
    except IncompleteAnalysis as error:
        _check_failure(error)
    fallback = SummarySourceMaterial(abstract=abstract, source_kind="stored_abstract", abstract_only=True)
    retry = apply_summary_source_material(row, fallback)
    retry.pop("summary_full_text", None)
    retry.update(disable_special_overrides=True, summary_full_text_incomplete=True)
    if run:
        run.actions["full_text_abstract_fallbacks"] += 1
    try:
        replacement = analyze(retry)
    except (IncompleteAnalysis, AnalysisProviderInvalidOutput, AnalysisProviderTimeout) as error:
        if isinstance(error, IncompleteAnalysis):
            _check_failure(error)
        if partial is not None:
            return effective, material, partial
        if not isinstance(error, IncompleteAnalysis):
            raise
        detail = str(error) if isinstance(error, scientific_brief.BriefUnavailable) else ""
        raise scientific_brief.BriefUnavailable("全文和摘要分析均未完成。" + detail) from error
    if partial is not None:
        record = getattr(replacement, "coverage", None)
        if (not reviewed_article(record, brief_source=abstract)
                or not reusable_analysis(dict(coverage=record), source=abstract, root=engine.root)
                or record.get("model_route") != route_key(engine)
                or record["reviewed_hash"] != body_hash(replacement.body, replacement.one_sentence, replacement.recommendation)):
            return effective, material, partial
    return retry, fallback, replacement


def pdf_target(row, rebuild):
    return (row["doi"] or row["title"]).casefold() in rebuild["targets"]


def matched_full_text(project, row):
    cached = cached_material(project, row["doi"], row["title"])
    if not cached:
        raise ValueError("选定的全文已变更或不可读取，请重新导入后重建。")
    return cached_summary_material(cached, row["doi"], row["title"], row["source_name"], row["url"],
                                   parse_authors(row["authors"]), row["published_date"], row["abstract"])
