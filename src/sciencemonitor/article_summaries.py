from __future__ import annotations

from pathlib import Path
from sqlite3 import Row
from typing import Callable

from .full_text_acquisition import cached_material, can_upgrade_summary
from .run_events import active_run, observed_operation, finish_summary
from .analysis_capacity import IncompleteAnalysis, ScientificConflict
from .summary_coverage import (read_coverage_marker, attach_analysis_metadata, read_summary_fields, restore_note_metadata,
                               note_needs_reanalysis, reviewed_note_title, guard_previous_summary, guard_brief_replacement)
from .summary_work import plan_summary_work
from .weekly_chrome import current_browser
from .summary_sources import (analyze_source, apply_summary_source_material, fallback_source_material,
                              incomplete_reason, matched_full_text, pdf_target)
from .article_fetch import SummarySourceMaterial, resolve_summary_source_material
from .article_summary_progress import (
    build_summary_progress_tracker,
    emit_summary_progress,
    mark_summary_progress_completed,
    mark_summary_progress_skipped,
)
from .article_summary_markdown import (
    ARTICLE_SUMMARY_TEMPLATE_REQUIRED_MARKERS, build_numbered_block, clean_source_text, clean_text, dedupe,
    extract_numbered_line, extract_related_report_links, extract_summary_body, extract_summary_doi,
    extract_summary_tags, index_existing_summary_files, load_article_summary_template,
    render_article_summary_markdown, upsert_related_reports_section,
)
from .article_summary_meta import build_resource_line, identify_summary, resolve_local_pdf_path, row_value, summary_key, unique_output_path
from .article_summary_text import (
    ABSTRACT_ONLY_TAG, ABSTRACT_ONLY_NOTICE, ABSTRACT_FALLBACK_NOTICE,
    FULL_TEXT_SOURCE_KINDS, GPT_SUMMARY_TAG, METADATA_ONLY_NOTICE, METADATA_ONLY_TAG,
    build_apa_citation,
    build_body_paragraph, build_chinese_title, build_filename_from_chinese,
    build_note_title, build_note_title_from_chinese,
    build_one_sentence_summary,
    build_recommendation,
    build_supplement_text,
    display_title,
    get_focus_tags,
    get_override,
    infer_tags_from_text,
    is_generic_sentence,
    normalize_summary_supplement,
    parse_authors,
    sanitize_generation_text,
    sanitize_tags,
    is_metadata_only_record,
    supplement_claims_metadata_only,
    supplement_claims_abstract_only,
    validate_summary_fields,
)
from .crossref import CrossrefClient
from .http import HTTPClient
from .llm import AnalysisEngine, AnalysisProviderInvalidOutput, AnalysisProviderTimeout, AnalysisQuotaExceeded, ArticleAnalysis
from .chatgpt_web_manual import ManualResponsePending, render_manual_pending_message
from .models import ArticleSummaryResult, SkippedArticleSummary
from .output_guard import snapshot, save_note
from .science_review import check_summary_facts as _check_summary_facts, scientific_conflicts

ARTICLE_SUMMARY_REVIEW_MAX_PASSES = 3


def resolve_summary_root(root: Path | None = None, template_path: Path | None = None) -> Path | None:
    if root is not None:
        return root
    if template_path is not None:
        if template_path.parent.name == "templates" and template_path.parent.parent.name == "config":
            return template_path.parent.parent.parent
        if template_path.parent.name == "config":
            return template_path.parent.parent
    return None


def generate_article_summaries(
    rows: list[Row],
    template_path: Path,
    output_dir: Path,
    analysis_engine: AnalysisEngine | None = None,
    root: Path | None = None,
    enable_live_fetch: bool = False,
    require_analysis: bool = True,
    reuse_existing_summaries: bool | None = None,
    upgrade_abstract_summaries: bool | None = None,
) -> list[Path]:
    return [
        item.output_path
        for item in generate_article_summary_results(
            rows=rows,
            template_path=template_path,
            output_dir=output_dir,
            analysis_engine=analysis_engine,
            root=root,
            enable_live_fetch=enable_live_fetch,
            require_analysis=require_analysis,
            reuse_existing_summaries=reuse_existing_summaries,
            upgrade_abstract_summaries=upgrade_abstract_summaries,
        )
    ]


def generate_article_summary_results(
    rows: list[Row],
    template_path: Path,
    output_dir: Path,
    analysis_engine: AnalysisEngine | None = None,
    root: Path | None = None,
    enable_live_fetch: bool = False,
    require_analysis: bool = True,
    progress_callback: Callable[[dict], None] | None = None,
    reuse_existing_summaries: bool | None = None,
    upgrade_abstract_summaries: bool | None = None,
    skipped_summary_results: list[SkippedArticleSummary] | None = None,
) -> list[ArticleSummaryResult]:
    project = resolve_summary_root(root=root, template_path=template_path)
    from .config import load_runtime_config
    options = load_runtime_config(project).get("summary_execution", {}) if project else {}
    if reuse_existing_summaries is None:
        reuse_existing_summaries = bool(options.get("reuse_existing_summaries", True))
    if upgrade_abstract_summaries is None:
        upgrade_abstract_summaries = bool(options.get("upgrade_abstract_summaries", True))
    template_text = load_article_summary_template(template_path)
    output_dir.mkdir(parents=True, exist_ok=True)
    results: list[ArticleSummaryResult] = []
    existing_files = index_existing_summary_files(output_dir, root=project)
    used_paths: set[Path] = set(existing_files.values())
    http = HTTPClient(timeout=20) if enable_live_fetch else None
    crossref = CrossrefClient(http) if http is not None else None
    pending_manual_requests = []
    summary_progress = build_summary_progress_tracker(analysis_engine, total=len(rows))
    run = active_run()
    rebuild = getattr(run, "pdf_rebuild", None)
    if run:
        run.total = len(rows)
        run.options.update(reuse_existing_summaries=reuse_existing_summaries, upgrade_abstract_summaries=upgrade_abstract_summaries)
    emit_summary_progress(progress_callback, summary_progress)
    if run:
        for row in rows:
            if rebuild and not pdf_target(row, rebuild):
                continue
            path = _existing_summary_output_path(existing_files, row)
            run.replace_work(str(row_value(row, "doi") or row_value(row, "fingerprint") or display_title(row)),
                plan_summary_work(row, path, project, http, analysis_engine, reuse_existing_summaries, upgrade_abstract_summaries))
    for index, row in enumerate(rows):
        existing = None
        if run:
            run.paper_id = str(row_value(row, "doi") or row_value(row, "fingerprint") or display_title(row))
        emit_summary_progress(
            progress_callback,
            summary_progress,
            current_index=index + 1,
            current_title=display_title(row),
            current_journal=str(row_value(row, "source_name") or row_value(row, "journal_title") or ""),
        )
        if rebuild:
            existing = _recover_current(existing_files, row, template_text, project, analysis_engine)
            reuse = not pdf_target(row, rebuild)
            if reuse and existing is None:
                reason = "本次仅补齐所选全文，未找到可复用的原笔记。"
                skipped_summary_results.append(SkippedArticleSummary(row=dict(row), reason=reason))
                finish_summary(row, "failed", reason="missing_previous_note")
                mark_summary_progress_skipped(summary_progress)
                emit_summary_progress(progress_callback, summary_progress)
                continue
        else:
            if reuse_existing_summaries and not is_metadata_only_record(row):
                existing = load_existing_summary_result(existing_files, row, template_text, project, persist_repairs=False)
            reuse = existing is not None and not _note_needs_reanalysis(existing.output_path, project, row, analysis_engine)
            if reuse and upgrade_abstract_summaries:
                reuse = not can_upgrade_summary(existing, row, project, http,
                    lambda: _resolve_effective_summary_row(row, http=http, crossref=crossref, project=project)[1],
                    allow_browser=current_browser() is not None)
        if reuse:
            results.append(existing)
            finish_summary(row, "reused", existing, engine=analysis_engine)
            used_paths.add(existing.output_path)
            mark_summary_progress_completed(summary_progress)
            emit_summary_progress(progress_callback, summary_progress)
            continue

        if run and existing is not None:
            run.actions["upgrade_attempts"] += 1
        effective_row = row
        try:
            if rebuild:
                source_material = matched_full_text(project, row)
                effective_row = apply_summary_source_material(row, source_material)
            else:
                effective_row, source_material = _resolve_effective_summary_row(row, http=http, crossref=crossref, project=project)
            summary_result = _generate_summary_result_for_row(
                row, effective_row=effective_row, source_material=source_material,
                template_text=template_text, output_dir=output_dir, analysis_engine=analysis_engine,
                index=index, used_paths=used_paths, project=project, require_analysis=require_analysis,
                existing_output_path=_existing_summary_output_path(existing_files, row) or _existing_summary_output_path(existing_files, effective_row),
            )
            if summary_result is not None:
                results.append(summary_result)
                if rebuild and summary_result.source_status == "full_text" and summary_result.analysis_coverage == "complete":
                    run.pdf_retries.discard((row["doi"] or row["title"]).casefold())
                if run and existing is not None and ABSTRACT_ONLY_TAG in existing.tags and summary_result.source_status == "full_text":
                    run.actions["full_text_upgrades"] += 1
                finish_summary(row, "updated" if _existing_summary_output_path(existing_files, row) else "created", summary_result, engine=analysis_engine)
                existing_files[summary_key(row)] = existing_files[summary_key(effective_row)] = summary_result.output_path
            else:
                finish_summary(effective_row, "failed")
        except ManualResponsePending as exc:
            pending_manual_requests.append(exc.bundle)
            finish_summary(effective_row, "failed", reason=type(exc).__name__)
        except (IncompleteAnalysis, AnalysisProviderTimeout, AnalysisProviderInvalidOutput) as exc:
            if not isinstance(exc, IncompleteAnalysis) and (skipped_summary_results is None or exc.provider != "ollama_api"):
                raise
            conflict = isinstance(exc, ScientificConflict)
            old = None if conflict else _recover_current(existing_files, row, template_text, project, analysis_engine)
            if old is not None:
                results.append(old)
                finish_summary(row, "reused", old, engine=analysis_engine, reason=type(exc).__name__)
            elif skipped_summary_results is not None:
                if isinstance(exc, IncompleteAnalysis):
                    reason = incomplete_reason(exc, effective_row)
                else:
                    reason = (f"单篇分析超时（{exc.timeout_seconds} 秒），可重试该篇。"
                              if isinstance(exc, AnalysisProviderTimeout) else exc.ui_message())
                skipped_summary_results.append(SkippedArticleSummary(
                    row=dict(effective_row), reason=reason, provider=getattr(exc, "provider", ""),
                    request_name=getattr(exc, "request_name", ""), error=str(exc),
                ))
                finish_summary(effective_row, "failed", reason=type(exc).__name__)
                mark_summary_progress_skipped(summary_progress)
                emit_summary_progress(progress_callback, summary_progress)
                continue
            else:
                raise
        mark_summary_progress_completed(summary_progress)
        emit_summary_progress(progress_callback, summary_progress)

    if pending_manual_requests: raise RuntimeError(render_manual_pending_message(pending_manual_requests))
    return results


def _generate_summary_result_for_row(
    row: Row,
    *,
    effective_row: Row | dict,
    source_material: SummarySourceMaterial | None,
    template_text: str,
    output_dir: Path,
    analysis_engine: AnalysisEngine | None,
    index: int,
    used_paths: set[Path],
    project: Path | None,
    require_analysis: bool,
    existing_output_path: Path | None,
) -> ArticleSummaryResult | None:
    if is_metadata_only_record(effective_row):
        return None
    previous = snapshot(existing_output_path) if existing_output_path else None
    guard_previous_summary(analysis_engine, previous)
    if previous and (prior_doi := extract_summary_doi(previous.decode())) and prior_doi != summary_key(effective_row):
        raise IncompleteAnalysis("本轮来源未确认原笔记的 DOI，保留原文件。")
    if previous and source_material and source_material.abstract_only:
        if read_coverage_marker(previous.decode()).get("source_status") == "full_text":
            raise IncompleteAnalysis("未取得可用全文，已保留原全文笔记。")
    if analysis_engine is not None:
        effective_row = {**dict(effective_row), "disable_special_overrides": True}
    effective_row, source_material, analysis = analyze_source(
        row, effective_row, source_material, analysis_engine, previous,
        lambda source: resolve_article_analysis(source, analysis_engine, index, raise_on_error=require_analysis))
    if analysis and getattr(analysis, "coverage", None) and isinstance(analysis_engine, AnalysisEngine):
        from .task_model import route_key
        analysis.coverage.update(note_contract=analysis_engine._article_cache_key(row), model_route=route_key(analysis_engine))
    if require_analysis and analysis is None and not get_override(effective_row):
        if analysis_engine is None:
            raise RuntimeError(
                f"单篇总结已不再支持规则法。当前文章缺少 LLM 分析结果：{display_title(effective_row)}。"
            )
        raise RuntimeError(
            f"单篇总结生成需要 LLM 分析结果，但当前文章未得到有效结果：{display_title(effective_row)}。"
            f"请检查 provider 配置、模型可用性或额度，再重试。"
        )
    effective_row = {**dict(effective_row), "summary_analysis_provider":getattr(analysis_engine, "provider", ""), "summary_analysis_strategy":(getattr(analysis, "coverage", {}) or {}).get("strategy", "")}
    return _render_summary_result(
        row=row, effective_row=effective_row, source_material=source_material,
        template_text=template_text, output_dir=output_dir, analysis=analysis,
        used_paths=used_paths, project=project,
        existing_output_path=existing_output_path, previous=previous,
        engine=analysis_engine,
    )


@observed_operation("source_resolution")
def _resolve_effective_summary_row(
    row: Row,
    *,
    http: HTTPClient | None,
    crossref: CrossrefClient | None,
    project: Path | None,
) -> tuple[Row | dict, SummarySourceMaterial | None]:
    if http is None or crossref is None:
        return row, None
    try:
        if (browser := current_browser()) and not resolve_local_pdf_path(row) and not cached_material(project, row["doi"], row["title"]):
            browser.upgrade(row, SummarySourceMaterial(doi=row["doi"], title=display_title(row),
                            journal=row["source_name"], abstract=row["abstract"] or ""), http, local_only=True)
        source_material = resolve_summary_source_material(
            doi=clean_text(row["doi"]),
            url=clean_text(row["url"]),
            title=display_title(row),
            journal=clean_text(row["source_name"] or row["journal_title"]),
            abstract=clean_text(row["abstract"]),
            authors=parse_authors(str(row["authors"] or "")),
            published_date=clean_text(row["published_date"]),
            http=http,
            crossref=crossref,
            local_pdf_path=resolve_local_pdf_path(row),
            local_pdf_page_limit=0,
            project_root=project,
        )
    except Exception as exc:
        source_material = fallback_source_material(row, error=exc)
    if browser := current_browser():
        source_material = browser.upgrade(row, source_material, http)
    return apply_summary_source_material(row, source_material), source_material


@observed_operation("note_write")
def _render_summary_result(
    *,
    row: Row,
    effective_row: Row | dict,
    source_material: SummarySourceMaterial | None,
    template_text: str,
    output_dir: Path,
    analysis: ArticleAnalysis | None,
    used_paths: set[Path],
    project: Path | None,
    existing_output_path: Path | None, previous: bytes | None = None, engine=None,
) -> ArticleSummaryResult:
    chinese_title = build_chinese_title(effective_row, analysis=analysis, root=project)
    tags = get_focus_tags(effective_row, analysis=analysis, root=project)
    if is_metadata_only_record(effective_row):
        tags = sanitize_tags(
            [METADATA_ONLY_TAG],
            root=project,
            context="article_summary",
            record_candidates=True,
            doi=row_value(effective_row, "doi") or "",
            title_text=display_title(effective_row),
            body_text=clean_text(effective_row["abstract"]),
        )
    elif source_material is not None and source_material.abstract_only:
        tags = sanitize_tags(
            tags + [ABSTRACT_ONLY_TAG],
            root=project,
            context="article_summary",
            record_candidates=True,
            doi=row_value(effective_row, "doi") or "",
            title_text=display_title(effective_row),
            body_text="\n".join(filter(None, [clean_text(effective_row["abstract"]), clean_source_text(source_material.summary_text)])),
        )
    body = build_body_paragraph(effective_row, analysis=analysis, root=project)
    supplement = build_supplement_text(effective_row, analysis=analysis, root=project)
    if is_metadata_only_record(effective_row):
        supplement = annotate_metadata_only_supplement(supplement)
    elif source_material is not None and source_material.abstract_only:
        supplement = annotate_abstract_only_supplement(supplement)
    recommendation = build_recommendation(effective_row, analysis=analysis, root=project)
    one_sentence = build_one_sentence_summary(effective_row, analysis=analysis, root=project)
    chinese_title, tags, body, supplement, recommendation, one_sentence = validate_summary_fields(
        effective_row,
        chinese_title,
        tags,
        body,
        supplement,
        recommendation,
        one_sentence,
        root=project,
        candidate_context="article_summary",
    )
    note_title = build_note_title_from_chinese(effective_row, chinese_title)
    rendered = render_article_summary(
        effective_row,
        template_text=template_text,
        analysis=analysis,
        note_title=note_title,
        tags=tags,
        body=body,
        supplement=supplement,
        root=project,
    )
    rendered, review_issues = _run_article_summary_review_loop(
        effective_row,
        template_text=template_text,
        note_title=note_title,
        markdown=rendered,
        analysis=analysis,
        root=project,
    )
    if review_issues:
        raise ValueError("Article summary output failed review: " + "；".join(review_issues))
    tags = extract_summary_tags(rendered) or tags
    body = extract_summary_body(rendered) or body
    supplement = extract_numbered_line(rendered, "- 「补充信息」") or supplement
    target = existing_output_path or unique_output_path(
        output_dir,
        build_filename_from_chinese(effective_row, chinese_title),
        row_value(row, "fingerprint"),
        used_paths,
    )
    _check_summary_facts(effective_row, chinese_title, tags, body, supplement, one_sentence, recommendation)
    rendered, metadata = attach_analysis_metadata(rendered, analysis, source_material, tags, body, one_sentence, recommendation)
    rendered = identify_summary(rendered, row, (previous or b"").decode())
    guard_brief_replacement(engine, previous, effective_row, analysis, metadata)
    if verify := getattr(engine, "verify_summary", None):
        verify(target, previous, rendered, effective_row, source_material, analysis, chinese_title, tags)
    rendered = save_note(project, target, previous, rendered)
    used_paths.add(target)
    return ArticleSummaryResult(
        row=effective_row, analysis=analysis, output_path=target,
        note_title=note_title, chinese_title=chinese_title, tags=tags,
        body=body, supplement=supplement,
        recommendation=recommendation,
        one_sentence=one_sentence,
        rendered_markdown=rendered,
        **metadata,
    )


def annotate_abstract_only_supplement(supplement: str) -> str:
    notice = ABSTRACT_ONLY_NOTICE
    clean_supplement = sanitize_generation_text(supplement)
    if notice in clean_supplement or ABSTRACT_FALLBACK_NOTICE in clean_supplement or not clean_supplement:
        return clean_supplement or notice
    return f"{notice} {clean_supplement}"


def annotate_metadata_only_supplement(supplement: str) -> str:
    clean_supplement = sanitize_generation_text(supplement)
    if METADATA_ONLY_NOTICE in clean_supplement or not clean_supplement:
        return clean_supplement or METADATA_ONLY_NOTICE
    return f"{METADATA_ONLY_NOTICE} {clean_supplement}"


def save_repair(root, path, normalized, repaired):
    old = snapshot(path)
    if old is None or old.decode().replace("\r\n","\n") != normalized:
        raise RuntimeError("修复期间笔记被编辑，保留原文件。")
    return save_note(root, path, old, repaired)


def load_existing_summary_result(
    existing_files: dict[str, Path],
    row: Row,
    template_text: str,
    root: Path | None = None,
    persist_repairs: bool = True,
) -> ArticleSummaryResult | None:
    path = _existing_summary_output_path(existing_files, row)
    if path is None or not path.exists():
        return None
    text = path.read_bytes().decode().replace("\r\n","\n")
    body = extract_summary_body(text)
    fields = read_summary_fields(text, body)
    checked_title = reviewed_note_title(root, row, text, fields)
    if scientific_conflicts(row["title"], row["abstract"], dict(chinese_title=checked_title or path.stem, body=body, tags=extract_summary_tags(text))):
        return None
    supplement = extract_numbered_line(text, "- 「补充信息」")
    from .tag_review import review_generated_tags
    tags = review_generated_tags(
        extract_summary_tags(text),
        root=root,
        title_text=display_title(row),
        body_text=body,
        extra_text=supplement,
        context="article_summary_repair",
        record_candidates=False,
    )
    chinese_title = checked_title or (path.stem.split(" - ", 3)[-1] if " - " in path.stem else build_chinese_title(row, root=root))
    if scientific_conflicts(row["title"], row["abstract"], {**fields, "supplement":supplement}):
        return None
    recommendation = fields.get("recommendation") or build_recommendation(row, root=root)
    one_sentence = fields.get("one_sentence") or build_one_sentence_summary(row, root=root)
    inferred_tags = infer_tags_from_text("\n".join(filter(None, [checked_title or path.stem, body])), root=root)
    seed_tags = tags or get_focus_tags(row, root=root)
    merged_tags = seed_tags if fields else dedupe(seed_tags + inferred_tags)
    chinese_title, tags, body, supplement, recommendation, one_sentence = validate_summary_fields(
        row,
        chinese_title,
        merged_tags,
        body or build_body_paragraph(row, root=root),
        supplement or build_supplement_text(row, root=root),
        recommendation,
        one_sentence,
        root=root,
        candidate_context="article_summary_repair",
    )
    tags = review_generated_tags(
        tags, root=root, title_text=display_title(row),
        body_text=body,
        extra_text=supplement,
        context="article_summary_repair",
        record_candidates=False,
    )
    note_title = build_note_title_from_chinese(row, chinese_title)
    repaired = render_article_summary(row, template_text=template_text, note_title=note_title, tags=tags,
                                      body=body, supplement=supplement, root=root)
    repaired = upsert_related_reports_section(repaired, extract_related_report_links(text))
    repaired, review_issues = _run_article_summary_review_loop(
        row,
        template_text=template_text,
        note_title=note_title,
        markdown=repaired,
        root=root,
    )
    if review_issues:
        raise ValueError("Article summary output failed review: " + "；".join(review_issues))
    tags = extract_summary_tags(repaired) or tags
    body = extract_summary_body(repaired) or body
    supplement = extract_numbered_line(repaired, "- 「补充信息」") or supplement
    if scientific_conflicts(row["title"], row["abstract"], dict(chinese_title=chinese_title, body=body,
            tags=tags, supplement=supplement, one_sentence=one_sentence, recommendation=recommendation)):
        return None
    repaired, metadata = restore_note_metadata(identify_summary(repaired, row, text), text, body)
    stale = _note_needs_reanalysis(path, root, row)
    if stale:
        metadata.update(analysis_coverage="unknown", science_status="needs_review")
    elif metadata.get("science_status", "unknown") == "unknown":
        metadata["science_status"] = "needs_review"
    if repaired != text and persist_repairs and not stale and extract_summary_doi(repaired) == extract_summary_doi(text):
        text = save_repair(root, path, text, repaired)

    return ArticleSummaryResult(
        row=row,
        analysis=None,
        output_path=path,
        note_title=note_title,
        chinese_title=chinese_title,
        tags=tags,
        body=body,
        supplement=supplement,
        recommendation=recommendation,
        one_sentence=one_sentence,
        rendered_markdown=text,
        **metadata,
    )


def _note_needs_reanalysis(path, root, row, engine=None):
    if isinstance(engine, AnalysisEngine):
        engine._ensure_supported_provider()
    return note_needs_reanalysis(path, root, doi=row_value(row, "doi"), title=display_title(row), row=row, engine=engine)


def _recover_current(files, row, template, root, engine):
    from dataclasses import replace
    old = load_existing_summary_result(files, row, template, root, persist_repairs=False)
    if old and _note_needs_reanalysis(old.output_path, root, row, engine):
        return replace(old, analysis_coverage="unknown", science_status="needs_review")
    return old


def _existing_summary_output_path(existing_files: dict[str, Path], row: Row) -> Path | None:
    return existing_files.get(summary_key(row))


def render_article_summary(
    row: Row,
    template_text: str,
    analysis: ArticleAnalysis | None = None,
    note_title: str | None = None,
    tags: list[str] | None = None,
    body: str | None = None,
    supplement: str | None = None,
    report_links: list[str] | None = None,
    root: Path | None = None,
) -> str:
    resolved_note_title = note_title or build_note_title(row, analysis=analysis, root=root)
    source_kind = str(row_value(row, "summary_source_kind", "") or "").strip().lower()
    resolved_body = body or build_body_paragraph(row, analysis=analysis, root=root)
    resolved_supplement = supplement or build_supplement_text(row, analysis=analysis, root=root)
    resolved_tags = sanitize_tags(
        list(tags or get_focus_tags(row, analysis=analysis, root=root)),
        root=root,
        context="article_summary_render",
        title_text=display_title(row),
        body_text=resolved_body,
        extra_text=resolved_supplement,
    )
    if source_kind in {"chatgpt_web_manual_search", "manual_web_abstract"} and GPT_SUMMARY_TAG not in resolved_tags:
        resolved_tags = sanitize_tags(
            resolved_tags + [GPT_SUMMARY_TAG],
            root=root,
            context="article_summary_render",
            title_text=display_title(row),
            body_text=resolved_body,
            extra_text=resolved_supplement,
        )
    return render_article_summary_markdown(
        template_text,
        note_title=resolved_note_title,
        resource_line=build_resource_line(row, resolved_tags),
        apa_citation=build_apa_citation(row, analysis=analysis),
        body=resolved_body,
        supplement=resolved_supplement,
        related_reports_block=build_numbered_block(report_links or []),
    )


def _run_article_summary_review_loop(
    row: Row,
    *,
    template_text: str,
    note_title: str,
    markdown: str,
    analysis: ArticleAnalysis | None = None,
    root: Path | None = None,
) -> tuple[str, list[str]]:
    reviewed = markdown
    for _ in range(ARTICLE_SUMMARY_REVIEW_MAX_PASSES):
        fixed = _autofix_article_summary_markdown(
            row,
            template_text=template_text,
            note_title=note_title,
            markdown=reviewed,
            analysis=analysis,
            root=root,
        )
        issues = _validate_article_summary_markdown(fixed, row=row)
        if not issues:
            return fixed, []
        if fixed == reviewed:
            return fixed, issues
        reviewed = fixed
    return reviewed, _validate_article_summary_markdown(reviewed, row=row)


def _autofix_article_summary_markdown(
    row: Row,
    *,
    template_text: str,
    note_title: str,
    markdown: str,
    analysis: ArticleAnalysis | None = None,
    root: Path | None = None,
) -> str:
    tags = extract_summary_tags(markdown) or get_focus_tags(row, analysis=analysis, root=root)
    body = extract_summary_body(markdown) or build_body_paragraph(row, analysis=analysis, root=root)
    supplement = extract_numbered_line(markdown, "- 「补充信息」") or build_supplement_text(row, analysis=analysis, root=root)
    supplement = normalize_summary_supplement(row, supplement)
    source_kind = str(row_value(row, "summary_source_kind", "") or "").strip().lower()
    if is_metadata_only_record(row) or supplement_claims_metadata_only(supplement):
        tags = sanitize_tags(
            [METADATA_ONLY_TAG],
            root=root,
            context="article_summary_review",
            title_text=display_title(row),
            body_text=body,
            extra_text=supplement,
        )
        supplement = annotate_metadata_only_supplement(supplement)
    elif (source_kind and source_kind not in FULL_TEXT_SOURCE_KINDS) or supplement_claims_abstract_only(supplement):
        tags = sanitize_tags(
            tags + [ABSTRACT_ONLY_TAG],
            root=root,
            context="article_summary_review",
            title_text=display_title(row),
            body_text=body,
            extra_text=supplement,
        )
        supplement = annotate_abstract_only_supplement(supplement)
    elif source_kind in FULL_TEXT_SOURCE_KINDS:
        tags = [tag for tag in tags if tag != ABSTRACT_ONLY_TAG]
    recommendation = build_recommendation(row, analysis=analysis, root=root)
    one_sentence = build_one_sentence_summary(row, analysis=analysis, root=root)
    chinese_title = note_title.split(" - ", 3)[-1] if " - " in note_title else note_title
    _, tags, body, supplement, _, _ = validate_summary_fields(
        row,
        chinese_title,
        tags,
        body,
        supplement,
        recommendation,
        one_sentence,
        root=root,
        candidate_context="article_summary_review",
    )
    fixed = render_article_summary(
        row,
        template_text=template_text,
        analysis=analysis,
        note_title=note_title,
        tags=tags,
        body=body,
        supplement=supplement,
        report_links=extract_related_report_links(markdown),
        root=root,
    )
    return fixed


def _validate_article_summary_markdown(markdown: str, *, row: Row) -> list[str]:
    issues: list[str] = []
    for marker in ARTICLE_SUMMARY_TEMPLATE_REQUIRED_MARKERS:
        if marker not in markdown:
            issues.append(f"缺少单篇总结模板要求的区块：{marker}")
    if "{{" in markdown or "}}" in markdown:
        issues.append("单篇总结正文仍包含未替换的模板占位符")
    tags = extract_summary_tags(markdown)
    body = extract_summary_body(markdown)
    supplement = extract_numbered_line(markdown, "- 「补充信息」")
    if not body:
        issues.append("单篇总结缺少正文概括")
    elif is_generic_sentence(body):
        issues.append("单篇总结正文仍然过于空泛")
    if "结果片段" in supplement:
        issues.append("单篇总结补充信息仍包含“结果片段”旧表述")
    source_kind = str(row_value(row, "summary_source_kind", "") or "").strip().lower()
    metadata_only_supplement = supplement_claims_metadata_only(supplement)
    abstract_only_supplement = supplement_claims_abstract_only(supplement)
    if is_metadata_only_record(row) or metadata_only_supplement:
        if METADATA_ONLY_TAG not in tags:
            issues.append("元数据级单篇总结缺少“信息来源/仅元数据”标签")
        if METADATA_ONLY_NOTICE not in supplement:
            issues.append("元数据级单篇总结缺少元数据来源说明")
        if ABSTRACT_ONLY_TAG in tags:
            issues.append("元数据级单篇总结不应保留“信息来源/仅摘要”标签")
    elif (source_kind and source_kind not in FULL_TEXT_SOURCE_KINDS) or abstract_only_supplement:
        if ABSTRACT_ONLY_TAG not in tags:
            issues.append("摘要级单篇总结缺少“信息来源/仅摘要”标签")
        if "当前总结仅基于摘要和元数据生成" not in supplement:
            issues.append("摘要级单篇总结缺少摘要来源说明")
    if source_kind in FULL_TEXT_SOURCE_KINDS and ABSTRACT_ONLY_TAG in tags and not abstract_only_supplement:
        issues.append("全文级单篇总结不应保留“信息来源/仅摘要”标签")
    return issues


def resolve_article_analysis(
    row: Row,
    analysis_engine: AnalysisEngine | None,
    index: int,
    *,
    raise_on_error: bool = False,
) -> ArticleAnalysis | None:
    if analysis_engine is None:
        return None
    try:
        return analysis_engine.analyze_article(row, index=index)
    except (AnalysisQuotaExceeded, IncompleteAnalysis):
        raise
    except Exception:
        if raise_on_error:
            raise
        return None
