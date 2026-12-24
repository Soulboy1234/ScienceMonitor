from __future__ import annotations

import multiprocessing as mp
from queue import Empty
import re
import time
from .run_events import active_run, with_run_events, operation
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Callable

from .article_fetch import build_manual_search_urls, resolve_summary_source_material
from .article_summary_meta import resolve_local_pdf_path
from .config import (
    article_summaries_root,
    data_root,
    load_runtime_config,
    load_sources,
    load_topics,
    project_root,
    reports_root,
    config_templates_root,
)
from .article_index import sync_out_library
from .article_summaries import generate_article_summary_results
from .article_summary_markdown import sync_summary_report_links
from .crossref import CrossrefClient
from .http import HTTPClient
from .llm import AnalysisEngine
from .models import Paper, SkippedArticleSummary, SourceConfig
from .reporting import build_report, cleanup_unused_report_tag_wordclouds, write_report
from .weekly_chrome import WeeklyChrome
from .weekly_diagnostics import source_error, source_messages
from .storage import Storage
from .output_guard import snapshot
from .ollama_runtime import with_analysis_batch
from .topics import TopicClassifier, monitor_scope_decision
from .utils import canonical_doi, build_fingerprint, clean_abstract_text

NON_RESEARCH_TITLE_PATTERNS = [
    r"^issue information(?: and (?:table of )?contents?)?$",
    r"^thank you to (?:our|the) (?:peer )?reviewers(?: (?:in|for))? \d{4}$",
    r"^thank you to (?:our|the) (?:peer )?reviewers$",
    r"^editorial(?: note)?$",
    r"^guest editorial$",
    r"^corrigendum\b",
    r"^erratum\b",
    r"^retraction\b",
    r"^expression of concern\b",
    r"^reply to\b",
    r"^comment on\b",
]


@dataclass
class UpdateResult:
    fetched_count: int
    kept_count: int
    report_date: date
    error_count: int
    errors: list[str]
    capped_sources: tuple[str,...] = ()
    source_details: list[dict] = field(default_factory=list)


def _crossref_fetch_worker(
    queue,
    source: SourceConfig,
    since_date_iso: str,
    until_date_iso: str,
    max_rows: int,
    timeout: int,
) -> None:
    try:
        client = CrossrefClient(HTTPClient(timeout=timeout))
        papers = client.fetch_recent_works(
            source=source,
            since_date=date.fromisoformat(since_date_iso),
            until_date=date.fromisoformat(until_date_iso),
            max_rows=max_rows,
        )
        queue.put(("ok", (papers, client.limit_reached, client.received_count)))
    except Exception as exc:  # pragma: no cover - worker failure path is exercised via parent handling.
        queue.put(("error", f"{type(exc).__name__}: {exc}"))


class ScienceMonitor:
    def __init__(
        self,
        root: Path | None = None,
        http_client: HTTPClient | None = None,
        crossref_client: CrossrefClient | None = None,
        storage: Storage | None = None,
    ) -> None:
        self.root = root or project_root()
        self.http = http_client or HTTPClient()
        self.crossref = crossref_client or CrossrefClient(self.http)
        self.use_isolated_crossref_fetch = crossref_client is None
        self.crossref_fetch_timeout = max(int(getattr(self.http, "timeout", 15) or 15), 15)
        self.sources = load_sources(self.root / "config" / "sources.json")
        self.topics = load_topics(self.root / "config" / "topics.json")
        self.runtime_config = load_runtime_config(self.root)
        self.classifier = TopicClassifier(self.topics)
        self.storage = storage or Storage(data_root(self.root) / "science_monitor.db")
        self.analysis_engine = AnalysisEngine(self.root)

    def close(self) -> None:
        self.storage.close()

    @with_run_events
    def update(
        self,
        report_date: date,
        days_back: int,
        max_per_source: int,
        hydrate: bool = True,
        source_ids: set[str] | None = None,
        progress_callback: Callable[[dict], None] | None = None,
    ) -> UpdateResult:
        since_date = report_date - timedelta(days=max(days_back - 1, 0))
        fetched_total = 0
        kept: list[Paper] = []
        errors: list[str] = []
        sources = self._iter_sources(source_ids)
        capped, details = [], []

        def publish(stage, index=0, **updates):
            values = dict(stage=stage, source_total=len(sources), source_index=index, source_completed=index, fetched_count=fetched_total, kept_count=len(kept))
            self._emit_progress(progress_callback, **{**values, **updates})

        publish("fetch_prepare", 0)

        if active_run():
            active_run().replace_work("fetch", {"fetch_source": len(sources)})
        for index, source in enumerate(sources, start=1):
            info = dict(source_id=source.id, journal=source.journal_title, limit=max_per_source,
                        received=0, parsed=0, retained=0, unique=0, capped=False, error="")
            details.append(info)
            publish("fetching", index, source_completed=index-1, current_source=source.id, current_journal=source.journal_title)
            try:
                with operation("fetch_source", source_id=source.id):
                    papers = self._fetch_recent_works(source, since_date, report_date, max_per_source)
            except Exception as exc:
                info["error"] = source_error(exc)
                errors.append(f"{source.id}: {info['error']}")
                publish("fetching", index, last_error=info["error"], current_source=source.id,
                        source_messages=source_messages(details))
                continue
            if getattr(self, "_limit_reached", False):
                capped.append(source.id)
                info["capped"] = True
            fetched_total += len(papers)
            retained = self._collect_kept_papers_from_source(papers, source, hydrate)
            info.update(received=getattr(self, "_received_count", len(papers)), parsed=len(papers), retained=len(retained))
            kept.extend(retained)
            publish("fetching", index, current_source=source.id, source_messages=source_messages(details))

        # Deduplicate across sources by DOI first, then title/date.
        publish("deduplicating", len(sources))
        deduped = self._deduplicate(kept)
        kept_count = self.storage.upsert_papers(deduped)
        if kept_count != len(deduped):
            errors.append(f"有 {len(deduped)-kept_count} 条论文身份冲突，请检查 paper_conflicts。")
        for info in details:
            info["unique"] = sum(p.source_id == info["source_id"] for p in deduped)
        publish("update_complete", len(sources), error_count=len(errors), kept_count=kept_count,
                source_details=details, source_messages=source_messages(details))
        return UpdateResult(
            fetched_count=fetched_total,
            kept_count=kept_count,
            report_date=report_date,
            error_count=len(errors),
            errors=errors, capped_sources=tuple(capped), source_details=details,
        )

    def generate_report(self, report_date: date) -> tuple[Path, dict]:
        return self.generate_windowed_report(report_date=report_date, window_days=7)

    @with_analysis_batch
    @with_run_events
    def generate_windowed_report(
        self,
        report_date: date,
        window_days: int = 7,
        progress_callback: Callable[[dict], None] | None = None,
        reuse_existing_summaries: bool | None = None,
        upgrade_abstract_summaries: bool | None = None,
        update_result: UpdateResult | None = None,
    ) -> tuple[Path, dict]:
        if not self.weekly_report_enabled():
            raise RuntimeError("Weekly report generation is disabled in config/runtime.json.")
        if run := active_run():
            run.options.update(run_update=update_result is not None, window_days=window_days, report_date=report_date.isoformat())
            run.replace_work("report", {"report_synthesis": 1, "index_sync": 1})
        self._emit_progress(progress_callback, stage="summary_generation", report_date=report_date.isoformat(), window_days=window_days)
        report_root = reports_root(self.root)
        report_path = report_root / f"{report_date.isoformat()} 周报.md"
        originals = {p:snapshot(p) for p in (report_path, report_root / "latest.md")}
        changes = {}
        skipped_summary_results: list[SkippedArticleSummary] = []
        with WeeklyChrome(self.root) as browser:
            if rebuild := getattr(run, "pdf_rebuild", None):
                browser.prepare_rebuild(run, rebuild)
            summary_results = self.generate_article_summary_results(
                report_date=report_date, window_days=window_days, progress_callback=progress_callback,
                reuse_existing_summaries=reuse_existing_summaries,
                upgrade_abstract_summaries=upgrade_abstract_summaries,
                skipped_summary_results=skipped_summary_results,
            )
            if rebuild:
                for key in run.pdf_retries:
                    browser.results[key]["analysis_failed"] = True
        self._emit_progress(
            progress_callback,
            stage="report_render",
            report_date=report_date.isoformat(),
            window_days=window_days,
            summary_count=len(summary_results),
        )
        markdown, stats = build_report(
            report_date,
            summary_results,
            missing_source_rows=self._missing_source_rows_for_report(
                report_date,
                window_days,
                summary_results,
                skipped_summary_results=skipped_summary_results,
            ),
            skipped_summary_rows=skipped_summary_results,
            window_days=window_days,
            analysis_engine=self.analysis_engine,
            root=self.root,
            require_analysis=True, changes=changes, update_result=update_result, browser_results=browser.results,
        )
        with operation("report_write"):
            sync_summary_report_links(summary_results, report_path, root=self.root, changes=changes)
            write_report(report_root, report_date, markdown, project=self.root, changes=changes, originals=originals)
            markdown = report_path.read_text()
        cleanup_unused_report_tag_wordclouds(self.root)
        if run:
            stats.update(run_id=run.run_id, run_stats=run.snapshot(), run_options=dict(run.options))
        self.storage.save_report(report_date=report_date, path=report_path, markdown=markdown, stats=stats,
                                 created_at=datetime.utcnow().isoformat(timespec="seconds"))
        self._emit_progress(
            progress_callback,
            stage="sync_output",
            report_date=report_date.isoformat(),
            window_days=window_days,
            paper_count=stats.get("paper_count", 0),
            journal_count=stats.get("journal_count", 0),
        )
        with operation("index_sync"):
            sync_out_library(self.root)
        if run:
            stats["run_stats"] = run.snapshot()
        return report_path, stats

    def generate_article_summary_files(self, report_date: date, window_days: int = 7, **options) -> list[Path]:
        results = self.generate_article_summary_results(report_date, window_days, **options)
        sync_out_library(self.root)
        return [item.output_path for item in results]

    @with_analysis_batch
    @with_run_events
    def generate_article_summary_results(
        self,
        report_date: date,
        window_days: int = 7,
        progress_callback: Callable[[dict], None] | None = None,
        reuse_existing_summaries: bool | None = None,
        upgrade_abstract_summaries: bool | None = None,
        skipped_summary_results: list[SkippedArticleSummary] | None = None,
    ):
        rows = self.weekly_rows(report_date, window_days)
        return generate_article_summary_results(
            rows=rows,
            template_path=config_templates_root(self.root) / "article_summary_template.md",
            output_dir=article_summaries_root(self.root),
            analysis_engine=self.analysis_engine,
            root=self.root,
            enable_live_fetch=True,
            require_analysis=True,
            progress_callback=progress_callback,
            reuse_existing_summaries=reuse_existing_summaries,
            upgrade_abstract_summaries=upgrade_abstract_summaries,
            skipped_summary_results=skipped_summary_results,
        )

    def weekly_rows(self, report_date, window_days):
        start_date = report_date - timedelta(days=max(window_days - 1, 0))
        rows = self.storage.get_recent_papers(start_date, report_date)
        rows = [row for row in rows if not self._row_is_non_research(row)
                and self._row_in_monitor_scope(row)]
        return rows

    def _missing_source_rows_for_report(
        self,
        report_date: date,
        window_days: int,
        summary_results: list,
        skipped_summary_results: list[SkippedArticleSummary] | None = None,
    ) -> list:
        rows = self.weekly_rows(report_date, window_days)
        summarized_dois = {str(item.row["doi"] or "").strip().lower() for item in summary_results if str(item.row["doi"] or "").strip()}
        summarized_titles = {str(item.row["title"] or "").strip().lower() for item in summary_results if str(item.row["title"] or "").strip()}
        skipped_summary_results = skipped_summary_results or []
        skipped_dois = {str(item.row.get("doi", "") or "").strip().lower() for item in skipped_summary_results if str(item.row.get("doi", "") or "").strip()}
        skipped_titles = {str(item.row.get("title", "") or "").strip().lower() for item in skipped_summary_results if str(item.row.get("title", "") or "").strip()}
        missing = []
        for row in rows:
            doi = str(row["doi"] or "").strip().lower()
            title = str(row["title"] or "").strip().lower()
            if (doi and doi in summarized_dois) or (not doi and title and title in summarized_titles):
                continue
            if (doi and doi in skipped_dois) or (not doi and title and title in skipped_titles):
                continue
            if not str(row["abstract"] or "").strip():
                missing.append(self._missing_source_diagnostic_row(row))
        return missing

    def _missing_source_diagnostic_row(self, row) -> dict:
        enriched = dict(row)
        try:
            material = resolve_summary_source_material(
                doi=str(row["doi"] or ""),
                url=str(row["url"] or ""),
                title=str(row["title"] or ""),
                journal=str(row["source_name"] or row["journal_title"] or ""),
                abstract=str(row["abstract"] or ""),
                authors=[item for item in str(row["authors"] or "").splitlines() if item.strip()],
                published_date=str(row["published_date"] or ""),
                http=HTTPClient(timeout=20),
                crossref=CrossrefClient(HTTPClient(timeout=20)),
                local_pdf_path=resolve_local_pdf_path(row),
                project_root=self.root,
            )
        except Exception as exc:
            enriched["summary_source_error"] = str(exc)
            enriched["summary_source_diagnostics"] = f"Source resolver: {type(exc).__name__}"
            enriched["summary_manual_search_urls"] = "\n".join(
                build_manual_search_urls(
                    doi=str(row["doi"] or ""),
                    title=str(row["title"] or ""),
                    url=str(row["url"] or ""),
                )
            )
            return enriched

        diagnostics = list(material.diagnostics)
        if material.summary_text:
            diagnostics.append(
                f"Source resolver: {material.source_kind} became available after summary generation; rerun the report to generate the article summary."
            )
        if diagnostics:
            enriched["summary_source_diagnostics"] = "\n".join(diagnostics)
        if material.manual_search_urls:
            enriched["summary_manual_search_urls"] = "\n".join(material.manual_search_urls)
        enriched["summary_source_kind"] = material.source_kind
        return enriched

    def sync_output_library(self):
        return sync_out_library(self.root)

    @with_run_events
    def run_daily(
        self,
        report_date: date,
        days_back: int = 7,
        max_per_source: int = 100,
        hydrate: bool = True,
        source_ids: set[str] | None = None,
        progress_callback: Callable[[dict], None] | None = None,
        reuse_existing_summaries: bool | None = None,
        upgrade_abstract_summaries: bool | None = None,
    ) -> tuple[UpdateResult, Path | None, dict]:
        if run := active_run():
            run.options.update(run_update=True, update_days_back=days_back, max_per_source=max_per_source,
                               hydrate=hydrate, source_ids=sorted(source_ids or []))
        self._emit_progress(progress_callback, stage="starting", report_date=report_date.isoformat(),
                            days_back=days_back, max_per_source=max_per_source, hydrate=hydrate)
        update_result = self.update(report_date=report_date, days_back=days_back, max_per_source=max_per_source,
                                    hydrate=hydrate, source_ids=source_ids, progress_callback=progress_callback)
        if not self.weekly_report_enabled():
            self._emit_progress(
                progress_callback,
                stage="summary_generation",
                report_date=report_date.isoformat(),
                window_days=days_back,
            )
            self.generate_article_summary_results(
                report_date,
                window_days=days_back,
                progress_callback=progress_callback,
                reuse_existing_summaries=reuse_existing_summaries,
                upgrade_abstract_summaries=upgrade_abstract_summaries,
            )
            self._emit_progress(progress_callback, stage="sync_output", report_date=report_date.isoformat(), window_days=days_back)
            sync_out_library(self.root)
            return (
                update_result,
                None,
                {
                    "report_date": report_date.isoformat(),
                    "window_days": days_back,
                    "paper_count": 0,
                    "journal_count": 0,
                    "highlight_count": 0,
                },
            )
        self._emit_progress(
            progress_callback,
            stage="building_report",
            report_date=report_date.isoformat(),
            window_days=days_back,
            fetched_count=update_result.fetched_count,
            kept_count=update_result.kept_count,
        )
        report_path, stats = self.generate_windowed_report(
            report_date, update_result=update_result,
            window_days=days_back,
            progress_callback=progress_callback,
            reuse_existing_summaries=reuse_existing_summaries,
            upgrade_abstract_summaries=upgrade_abstract_summaries,
        )
        self._emit_progress(
            progress_callback,
            stage="done",
            report_date=report_date.isoformat(),
            window_days=days_back,
            fetched_count=update_result.fetched_count,
            kept_count=update_result.kept_count,
            paper_count=stats.get("paper_count", 0),
            journal_count=stats.get("journal_count", 0),
        )
        return update_result, report_path, stats

    def weekly_report_enabled(self) -> bool:
        return True

    def list_sources(self) -> list[SourceConfig]:
        return list(self.sources)

    def _iter_sources(self, source_ids: set[str] | None) -> list[SourceConfig]:
        if not source_ids:
            return list(self.sources)
        return [source for source in self.sources if source.id in source_ids]

    def _emit_progress(self, callback: Callable[[dict], None] | None, **payload) -> None:
        if active_run():
            active_run().emit(**payload)
        elif callback:
            callback(payload)

    def _collect_kept_papers_from_source(
        self,
        papers: list[Paper],
        source: SourceConfig,
        hydrate: bool,
    ) -> list[Paper]:
        kept: list[Paper] = []
        for paper in papers:
            result = self.classifier.classify(paper, source)
            if result.out_of_scope:
                self._emit_scope_decision(paper.title, result.scope)
                continue
            if hydrate and self._should_hydrate_paper(paper, source, result):
                self._hydrate_paper(paper)
                result = self.classifier.classify(paper, source)
            self._emit_scope_decision(paper.title, result.scope)
            if self._should_drop_paper(paper, source, result):
                continue
            if not self.classifier.should_keep(result, source):
                continue
            paper.topics = result.topics
            paper.topic_labels = result.topic_labels
            paper.relevance_score = result.relevance_score
            paper.notes = result.matched_keywords + ([f"scope:{result.scope.rule_version}:{result.scope.decision}", *result.scope.reason_codes] if result.scope else [])
            if paper.doi or paper.title:
                paper.fingerprint = build_fingerprint(
                    paper.source_id,
                    paper.title,
                    paper.published_date,
                    paper.doi,
                )
            kept.append(paper)
        return kept

    def _fetch_recent_works(
        self,
        source: SourceConfig,
        since_date: date,
        until_date: date,
        max_rows: int,
    ) -> list[Paper]:
        if not self.use_isolated_crossref_fetch:
            papers = self.crossref.fetch_recent_works(
                source=source,
                since_date=since_date,
                until_date=until_date,
                max_rows=max_rows,
            )

            self._received_count = getattr(self.crossref, "received_count", len(papers))
            self._limit_reached = getattr(self.crossref, "limit_reached", len(papers) >= max_rows)
            return papers

        ctx = mp.get_context("spawn")
        queue = ctx.Queue()
        process = ctx.Process(
            target=_crossref_fetch_worker,
            args=(
                queue,
                source,
                since_date.isoformat(),
                until_date.isoformat(),
                max_rows,
                self.crossref_fetch_timeout,
            ),
        )
        process.start()
        # Read before joining: a large abstract payload may otherwise fill the queue pipe.
        try:
            status, payload = queue.get(timeout=self.crossref_fetch_timeout * ((max_rows+99)//100) + 5)
            if status != "ok":
                raise RuntimeError(payload)
            papers, self._limit_reached, self._received_count = payload
            return papers
        except Empty as exc:
            raise TimeoutError(f"{source.id} fetch worker timed out") from exc
        finally:
            process.join(0.3)
            if process.is_alive():
                process.terminate()
                process.join(2)
            queue.close()

    def _should_hydrate_paper(self, paper: Paper, source: SourceConfig, result) -> bool:
        if paper.abstract and len(paper.abstract) >= 80:
            return False
        if source.mode == "full":
            return True
        return bool(result.topics) or result.has_domain_anchor or result.has_strong_domain_anchor

    def _should_drop_paper(self, paper: Paper, source: SourceConfig, result) -> bool:
        if result.scope and result.scope.decision != "include":
            return True
        title = paper.title.strip().lower()
        if any(re.match(pattern, title) for pattern in NON_RESEARCH_TITLE_PATTERNS):
            return True
        if result.has_noise_conflict and not result.has_strong_domain_anchor:
            return True
        if source.mode == "full" and not result.topics and not result.has_strong_domain_anchor:
            return True
        if source.mode == "full" and self._only_auxiliary_topics(result.topics) and not result.has_strong_domain_anchor:
            return True
        return False

    def _emit_scope_decision(self, title, decision):
        self._emit_progress(None, operation="scope_decision", status="completed",
                            title=title, scope_decision=decision.decision,
                            reason_codes=list(decision.reason_codes), rule_version=decision.rule_version)

    def _row_in_monitor_scope(self, row) -> bool:
        decision = monitor_scope_decision(str(row["title"] or ""), str(row["abstract"] or ""))
        self._emit_scope_decision(str(row["title"] or ""), decision)
        return decision.decision == "include"

    def _row_is_non_research(self, row) -> bool:
        title = str(row["title"] or "").strip().lower()
        return any(re.match(pattern, title) for pattern in NON_RESEARCH_TITLE_PATTERNS)

    def _only_auxiliary_topics(self, topics: list[str]) -> bool:
        return bool(topics) and all(topic == "methods_models" for topic in topics)

    def _hydrate_paper(self, paper: Paper) -> None:
        if not paper.url and not paper.doi:
            return
        try:
            material = resolve_summary_source_material(
                doi=paper.doi,
                url=paper.url,
                title=paper.title,
                journal=paper.source_name or paper.journal_title,
                abstract=paper.abstract,
                authors=paper.authors,
                published_date=paper.published_date.isoformat(),
                http=self.http,
                crossref=self.crossref,
            )
        except Exception:
            return

        if material.abstract and (not paper.abstract or len(material.abstract) > len(paper.abstract)):
            paper.abstract = clean_abstract_text(material.abstract)
        if material.title and len(material.title) > len(paper.title) and len(material.title) < 240:
            paper.title = material.title
        if material.url and not paper.url:
            paper.url = material.url
        if material.authors and not paper.authors:
            paper.authors = list(material.authors)
        time.sleep(0.1)

    def _deduplicate(self, papers: list[Paper]) -> list[Paper]:
        by_key: dict[str, Paper] = {}
        for paper in sorted(papers, key=lambda item: (item.relevance_score, item.tier), reverse=True):
            key = self._paper_key(paper)
            existing = by_key.get(key)
            if existing is None:
                by_key[key] = paper
                continue
            if len(paper.abstract) > len(existing.abstract):
                by_key[key] = paper
        return list(by_key.values())

    def _paper_key(self, paper: Paper) -> str:
        if paper.doi:
            return f"doi::{canonical_doi(paper.doi)}"
        return f"title::{paper.title.strip().lower()}::{paper.authors}::{paper.published_date.year}"
