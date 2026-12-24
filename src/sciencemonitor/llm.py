from __future__ import annotations

import ast
import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
from dataclasses import asdict, dataclass, field
from datetime import date
from pathlib import Path
from sqlite3 import Row
from typing import Callable

from .ollama_runtime import ollama_request_settings
from .reporting_support import validate_report_topic_memberships
from .run_events import active_run, observed_operation
from .report_evidence import validate_evidence_payload
from .analysis_providers import SUPPORTED_ANALYSIS_PROVIDERS
from .task_model import DEFAULT_ANALYSIS_CONFIG, identity, pin, route_key
from .chatgpt_web_manual import (
    ManualResponsePending, load_manual_response, manual_status_counts, prepare_manual_request_bundle,
)
from .config import chatgpt_web_manual_root, llm_cache_root, llm_tmp_root, load_master_plan_preferences
from .llm_api_support import (
    StructuredOutputParseError, _ollama_system_prompt, _ollama_prompt_with_schema_contract, check_ollama_available,
    _extract_json_object_candidate, _ollama_json_repair_candidates, _parse_structured_output,
    _repair_structured_payload_aliases, resolve_api_key_source, resolve_base_url,
    run_ollama_structured, run_openai_structured, run_openrouter_structured,
)
from .llm_contracts import (
    EVIDENCE_LABELS, structured_schema, _prepare_article_source_text_for_prompt,
    build_article_prompt, build_article_schema, build_deep_read_prompt, build_deep_read_schema,
    build_manual_article_prompt, build_manual_deep_read_prompt, build_manual_report_prompt,
    build_ollama_deep_read_evidence_prompt_v2, build_ollama_deep_read_evidence_schema_v2,
    build_ollama_deep_read_final_prompt_v2, build_ollama_deep_read_revision_prompt_v2,
    build_report_prompt, build_report_schema,
)
from .models import ArticleSummaryResult
from .tag_review import review_generated_tags
from .model_diagnostics import api_call, record_codex_usage
from .analysis_capacity import (
    _atomic_json, complete_manifest, envelope_size, generation_guard, IncompleteAnalysis, ScientificConflict,
    prepare_source, reusable_analysis, selection_signature,
)
from .claim_review import RULES as SCOPE_RULES, GUIDE, audit_claims
from . import article_results, fact_inventory, scientific_brief
from .science_review import (ALIGNMENT_RULES, REVIEW_VERSION, clarify_duration, clarify_relation, clarify_method,
                             review_evidence, revision_prompt, scientific_conflicts, synthesis_context, synthesis_issues)
from .utils import clean_abstract_text, clean_title_text


SUPPORTED_REASONING_EFFORTS = ("low", "medium", "high", "xhigh")
DEFAULT_CODEX_EXECUTABLE_CANDIDATES = (
    Path("/Applications/Codex.app/Contents/Resources/codex"),
)





class AnalysisQuotaExceeded(RuntimeError):
    def __init__(self, provider: str, detail_path: Path, *, retry_after: str = "", phase: str = "analysis") -> None:
        self.provider = provider
        self.detail_path = detail_path
        self.retry_after = retry_after.strip()
        self.phase = phase
        message = f"{provider} {phase} stopped because the account hit its usage limit."
        if self.retry_after:
            message += f" Try again at {self.retry_after}."
        message += f" Details: {detail_path}"
        super().__init__(message)

    def ui_message(self) -> str:
        base = f"{self.provider} 额度已耗尽，本次任务已中止。"
        if self.retry_after:
            base += f" 可在 {self.retry_after} 后重试。"
        return base


class AnalysisProviderTimeout(RuntimeError):
    def __init__(
        self,
        provider: str,
        *,
        timeout_seconds: int,
        request_name: str = "",
        phase: str = "analysis",
    ) -> None:
        self.provider = provider
        self.timeout_seconds = int(timeout_seconds)
        self.request_name = request_name.strip()
        self.phase = phase
        message = f"{provider} {phase} timed out after {self.timeout_seconds}s."
        if self.request_name:
            message += f" Request: {self.request_name}."
        super().__init__(message)

    def ui_message(self) -> str:
        if self.provider == "ollama_api":
            if self.request_name.startswith("deep_read"):
                return (
                    f"Ollama 本地模型单次请求超过 {self.timeout_seconds} 秒，本次深度解读已暂停。"
                    " 已完成的中间结果会保留。"
                )
            return (
                f"Ollama 本地模型单次请求超过 {self.timeout_seconds} 秒，本次周报已暂停。"
                " 已完成的单篇总结会保留。"
            )
        return f"{self.provider} 单次请求超过 {self.timeout_seconds} 秒，本次任务已暂停。"


class AnalysisProviderInvalidOutput(RuntimeError):
    def __init__(
        self,
        provider: str,
        *,
        request_name: str = "",
        detail: str = "",
        raw_preview: str = "",
        detail_path: Path | None = None,
        phase: str = "analysis",
    ) -> None:
        self.provider = provider
        self.request_name = request_name.strip()
        self.detail = detail.strip()
        self.raw_preview = raw_preview.strip()
        self.detail_path = detail_path
        self.phase = phase
        message = f"{provider} {phase} returned invalid structured output."
        if self.request_name:
            message += f" Request: {self.request_name}."
        if self.detail:
            message += f" Detail: {self.detail}"
        if self.detail_path is not None:
            message += f" Details: {self.detail_path}"
        super().__init__(message)

    def ui_message(self) -> str:
        if self.provider == "ollama_api":
            if self.request_name.startswith("deep_read"):
                return "Ollama 本地模型返回的深度解读结构化 JSON 不完整或格式错误。"
            return "Ollama 本地模型返回的结构化 JSON 不完整或格式错误，该篇单篇总结已记录为未完成。"
        return f"{self.provider} 返回的结构化 JSON 不完整或格式错误。"


def _extract_codex_retry_after(stderr_text: str) -> str:
    match = re.search(r"try again at ([^.]+)\.", stderr_text, flags=re.IGNORECASE)
    if not match:
        return ""
    return str(match.group(1) or "").strip()


def _raise_codex_usage_limit(stderr_text: str, stderr_path: Path, *, phase: str) -> None:
    lowered = stderr_text.lower()
    if "usage limit" in lowered or "purchase more credits" in lowered or "upgrade to pro" in lowered:
        raise AnalysisQuotaExceeded(
            "codex_local",
            stderr_path,
            retry_after=_extract_codex_retry_after(stderr_text),
            phase=phase,
        )


def _summarize_codex_missing_output(stderr_text: str, stderr_path: Path) -> str:
    lowered = stderr_text.lower()
    if "usage limit" in lowered or "purchase more credits" in lowered or "upgrade to pro" in lowered:
        _raise_codex_usage_limit(stderr_text, stderr_path, phase="analysis")
    if "invalid json" in lowered or "schema" in lowered:
        return (
            "codex_local analysis finished without a valid structured response. "
            f"Details: {stderr_path}"
        )
    return (
        "codex_local analysis finished without writing structured output. "
        f"Details: {stderr_path}"
    )


def _summarize_codex_failure(returncode: int, stderr_text: str, stderr_path: Path) -> str:
    lowered = stderr_text.lower()
    if "usage limit" in lowered or "purchase more credits" in lowered or "upgrade to pro" in lowered:
        _raise_codex_usage_limit(stderr_text, stderr_path, phase="analysis")
    return f"codex_local analysis failed with exit code {returncode}. Details: {stderr_path}"


def _emit_analysis_progress(callback: Callable[[dict], None] | None, **payload: object) -> None:
    if callback is None:
        return
    callback(dict(payload))


@dataclass(frozen=True)
class ArticleAnalysis:
    chinese_title: str
    tags: list[str]
    body: str
    supplement: str
    recommendation: str
    one_sentence: str
    coverage: dict = field(default_factory=dict)


@dataclass(frozen=True)
class TopicInsight:
    label: str
    summary: str
    claims: list[dict] = field(default_factory=list)


@dataclass(frozen=True)
class JournalInsight:
    journal: str
    summary: str


@dataclass(frozen=True)
class ReportAnalysis:
    evidence_sections: dict[str, list[dict]] = field(default_factory=dict)
    reference_papers: list = field(default_factory=list)
    overview_bullets: list[str] = field(default_factory=list)
    daily_suggestions: list[str] = field(default_factory=list)
    preference_overview: str = ""
    work_implication: str = ""
    preference_paper_indices: list[int] = field(default_factory=list)
    work_implication_paper_indices: list[int] = field(default_factory=list)
    topic_insights: list[TopicInsight] = field(default_factory=list)
    journal_insights: list[JournalInsight] = field(default_factory=list)
    batch_diagnostics: list[dict] = field(default_factory=list)

    def topic_summary(self, label: str) -> str | None:
        for item in self.topic_insights:
            if item.label == label:
                return item.summary
        return None

    def journal_summary(self, journal: str) -> str | None:
        from .reporting_support import normalize_report_journal_name

        normalized = normalize_report_journal_name(journal)
        for item in self.journal_insights:
            if item.journal == journal or normalize_report_journal_name(item.journal) == normalized:
                return item.summary
        return None


@dataclass(frozen=True)
class DeepReadAnalysis:
    chinese_title: str
    tags: list[str]
    paper_type: str
    one_sentence_overview: str
    why: str
    how: str
    key_results: str
    contribution: str
    limitations: str
    reproducibility: str
    relation: str
    final_conclusion: str
    relation_to_my_work: str
    follow_up_questions: str
    needs_manual_review: str
    knowledge_position: str
    coverage: dict = field(default_factory=dict)


class AnalysisEngine:
    def __init__(self, root: Path, *, force_reanalysis: bool = False) -> None:
        self.force_reanalysis = force_reanalysis
        self.root = root
        self.config = self._load_config(root / "config" / "analysis.json")
        self.user_preferences = load_master_plan_preferences(root)
        self.provider = str(self.config.get("provider", "codex_local") or "codex_local")
        self.cache_root = llm_cache_root(root)
        self.cache_root.mkdir(parents=True, exist_ok=True)
        self.tmp_root = llm_tmp_root(root)
        self.tmp_root.mkdir(parents=True, exist_ok=True)

    def article_enabled(self) -> bool:
        return self.provider in SUPPORTED_ANALYSIS_PROVIDERS

    report_enabled = deep_read_enabled = article_enabled

    def analyze_article(self, row: Row, index: int) -> ArticleAnalysis | None:
        if not self.article_enabled():
            return None
        self._ensure_supported_provider()

        source = str(dict(row).get("summary_full_text") or row["abstract"] or "")
        cache_key = self._article_cache_key(row)
        if scientific_brief.enabled(self):
            return scientific_brief.analyze(self, row, source, cache_key)

        def check_article(data):
            conflicts = scientific_conflicts(row["title"], source, data)
            return conflicts + (synthesis_issues(source, data) if dict(row).get("summary_full_text") else [])
        verified = article_results.enabled(self, dict(row).get("summary_full_text"))
        facts, guide = article_results.prepare(row["title"], source) if verified else ({}, "")
        cached = self._read_json_cache("articles", cache_key)
        if cached and facts and not article_results.valid_cache(cached, source):
            cached = None
        from .summary_coverage import article_fields_hash, body_hash, reviewed_article
        reusable = cached and reusable_analysis(cached, source=source, root=self.root)
        if reusable:
            record = cached["coverage"]
            review = record.get("science_review")
            reusable = (record.get("article_fields_hash") == article_fields_hash(cached)
                        and record.get("model_route") == route_key(self)
                        and isinstance(review, dict) and review.get("version") == REVIEW_VERSION
                        and (review.get("status") == "needs_review" or reviewed_article(record)))
        if reusable and not check_article(cached):
            if run := active_run():
                run.set_work("model_analysis", 0)
                run.actions["article_cache_hits"] += 1
                run.emit(operation="article_cache", status="completed", science_status=review["status"])
            return self._article_from_payload(cached)

        def article_row(text):
            if text.startswith("MULTI_BLOCK_EVIDENCE"):
                text = self._anchored_source(text, source)
            return {**dict(row), "summary_full_text": text, "abstract": text}

        schema = self._generation_schema(self._article_schema())
        if not verified and self.provider=="ollama_api" and dict(row).get("summary_full_text") and len(source)>1000:
            facts, guide = fact_inventory.prepare(source, schema)
        prepared, coverage = prepare_source(self, source, str(row["doi"] or row["fingerprint"]), "article",
            lambda text: self._build_article_prompt(article_row(text))+guide, schema)
        effective = article_row(prepared) if coverage["strategy"] == "chunked" else row
        manual = self.provider == "chatgpt_web_manual"
        prompt = self._build_manual_article_prompt(effective) if manual else self._build_article_prompt(effective)+guide
        with generation_guard(self, coverage):
            issues = []
            for attempt in range(1 if manual else 2):
                request_name = f"article_{cache_key}" + ("_science_retry" if attempt else "")
                if not attempt and reusable and not verified and self.provider == "ollama_api":
                    payload = self._clarify_article(cached, source, request_name)
                    if payload is not cached and not check_article(payload):
                        break
                if attempt:
                    prompt = revision_prompt(prompt, payload, issues, self.config.get(self.provider, {}), schema)
                try:
                    payload = self._run_structured(prompt, schema, request_name,
                        reasoning_effort=self._analysis_reasoning_effort("article_summaries"),
                        manual_context=self._manual_context_for_article(effective) if manual else None)
                except AnalysisProviderInvalidOutput as exc:
                    if self.provider != "ollama_api":
                        raise
                    payload = self._recover_ollama_article_payload(effective, prompt, schema, request_name, exc)
                payload = fact_inventory.writing.compose(payload, facts)
                payload = self._clarify_article(payload, source, request_name)
                issues = check_article(payload)
                if not issues:
                    break
            payload = self._review_payload(payload, source, coverage, issues, deep=False, title=row["title"], facts=facts)
            result = self._article_from_payload({**payload, "coverage": coverage})
        coverage.update(model_route=route_key(self), article_fields_hash=article_fields_hash(payload),
                        reviewed_hash=body_hash(result.body, result.one_sentence, result.recommendation))
        result.coverage.update(complete_manifest(self, coverage))
        # Keep original tags so changes to the runtime taxonomy are applied on reuse.
        self._write_json_cache("articles", cache_key, {**payload, "coverage": result.coverage})
        return result

    def _clarify_article(self, payload, source, request_name):
        if self.provider != "ollama_api":
            return payload
        schema = structured_schema("method_clarification", {k: {"type":"string"} for k in ("revision", "method_id")})
        return clarify_method(payload, source, lambda p: self._run_structured(p, schema, request_name + "_method"))

    def _anchored_source(self, prepared, source):
        lead = re.search(r"(?im)^\s*(?:abstract|摘要)\b", source[:4000])
        start = lead.start() if lead else 0
        anchors = synthesis_context(source) if len(source)>5000 else ""
        if anchors:
            prepared=f"原文条件与数值核对段落，须区分推测、观测及对比条件。\n{GUIDE}\n{anchors}\n{prepared}"
        return f"原文开头或摘要节选（核对事件和对象）\n{source[start:start+900]}\n{prepared}"

    def _generation_schema(self, schema):
        if self.provider != "chatgpt_web_manual":
            schema["schema"]["properties"]["evidence_quotes"] = {"type":"array","items":{"type":"string"},"maxItems":6}
            schema["schema"]["required"].append("evidence_quotes")
        return schema

    def _review_payload(self, payload, source, coverage, issues, *, deep, title="", facts=None):
        verified = bool(facts and not deep and article_results.enabled(self, source))
        alignment = None
        if self.provider=="ollama_api" and not issues and payload.get("evidence_quotes") and (not deep or len(source)>1000):
            def request(prompt,schema):
                name = schema["name"] + "_" + coverage["source_hash"][:16]
                try:
                    if not envelope_size(self._ollama_settings_for_request(name),prompt,schema)["fits"]:
                        return {}
                    return self._run_structured(prompt,schema,name)
                except (AnalysisProviderInvalidOutput,IncompleteAnalysis):
                    return {}
                except AnalysisProviderTimeout:
                    if not name.startswith(("relation_", "fact_patch_")):
                        raise
                    return {}
            alignment = title, self.user_preferences.research_focus, request
            if facts and not deep and not verified:
                payload=fact_inventory.repair(payload,source,facts,request,
                    lambda p: scientific_conflicts(title,source,p)+synthesis_issues(source,p))
            audited=audit_claims(payload,source,request,True)
            if audited is not payload:
                conflicts=scientific_conflicts(title,source,audited) + ([] if deep else synthesis_issues(source,audited))
                if conflicts:
                    scope=audited["scope_review"]
                    scope["changes"]=[]
                    scope["issues"].append("修订后出现冲突，保留原句")
                    audited={**payload,"scope_review":scope}
                payload=audited
        if verified and facts and not issues and not deep:
            payload = article_results.finish(payload, coverage, title, source, facts,
                                             article_results.requester(self, coverage["source_hash"]))
            issues = scientific_conflicts(title, source, payload) + synthesis_issues(source, payload)
        if issues:
            coverage["science_review"] = dict(version=REVIEW_VERSION, status="conflict", issues=issues)
            raise ScientificConflict("科学事实冲突，需人工复核：" + "；".join(issues))
        payload = dict(payload)
        if self.provider == "chatgpt_web_manual":
            coverage["science_review"] = dict(version=REVIEW_VERSION, status="needs_review",
                                              issues=["人工中转的来源和结论需人工核对。"])
        else:
            if facts and not deep:
                coverage["fact_inventory"]=fact_inventory.report(facts,payload)
            review_evidence(payload, source, coverage, deep=deep, alignment=alignment)
        return payload

    def _article_from_payload(self, payload):
        fields = {key:str(payload[key]).strip() for key in ArticleAnalysis.__dataclass_fields__ if key not in {"tags", "coverage"}}
        return ArticleAnalysis(tags=self._normalize_tags([str(item).strip() for item in payload.get("tags", []) if str(item).strip()]), coverage=payload.get("coverage", {}), **fields)

    def matches_route(self, summary):
        self._ensure_supported_provider()
        return summary.model_route == route_key(self)

    @observed_operation("report_synthesis")
    def analyze_report(self, report_date: date, summaries: list[ArticleSummaryResult]) -> ReportAnalysis | None:
        if not self.report_enabled() or not summaries:
            return None
        self._ensure_supported_provider()

        from .summary_coverage import pending_review
        if any(pending_review(summary, self) for summary in summaries):
            raise ValueError("单篇总结尚待复核、模型不一致或缺少来源证明。")
        selected_summaries = list(summaries)
        summary_signature = json.dumps([
            (str(s.row["doi"] or s.row["fingerprint"] or s.note_title), s.tags,
             s.note_title, s.body, s.supplement, s.recommendation, s.one_sentence)
            for s in selected_summaries], ensure_ascii=False)
        signature_hash = hashlib.sha1(summary_signature.encode()).hexdigest()
        prompt = (self._build_manual_report_prompt if self.provider == "chatgpt_web_manual"
                  else self._build_report_prompt)(report_date, selected_summaries)
        schema = self._report_schema(selected_summaries)
        cache_key = self._task_key("report", "selection-v2", signature_hash, prompt, schema)
        def checked(data):
            data = validate_report_topic_memberships(data, selected_summaries)
            data = validate_evidence_payload(data, selected_summaries)
            analysis = self._report_from_payload(data, selected_summaries)
            reusable = "evidence_sections" in data and all(i.get("fallback") is False for i in analysis.batch_diagnostics)
            return data, analysis, reusable

        from .report_batches import bounded_report_payload
        automatic = self.provider not in {"codex_local", "chatgpt_web_manual"}
        for cached in (True, False):
            if cached:
                payload = self._read_json_cache("reports", cache_key)
                if not payload or not isinstance(payload.get("evidence_sections"), list):
                    continue
            elif automatic and not envelope_size(self.config.get(self.provider, {}), prompt, schema)["fits"]:
                payload = bounded_report_payload(self, report_date, selected_summaries, cache_key)
            else:
                payload = self._run_structured(prompt, schema, f"report_{cache_key}",
                    reasoning_effort=self._analysis_reasoning_effort("report"),
                    manual_context=self._manual_context_for_report(report_date, selected_summaries))
            try:
                payload, analysis, reusable = checked(payload)
            except (AttributeError, TypeError, ValueError):
                if cached:
                    continue
                raise
            if cached and reusable:
                return analysis
            if not reusable:
                repaired = automatic and "evidence_sections" in payload and bounded_report_payload(
                    self, report_date, selected_summaries, cache_key, repair=(payload, analysis.batch_diagnostics))
                if repaired:
                    payload, analysis, reusable = checked(repaired)
                elif cached:
                    continue
            if reusable:
                self._write_json_cache("reports", cache_key, payload)
            return analysis

    def analyze_deep_read(
        self,
        metadata: dict[str, str],
        full_text: str,
        related_summary: dict[str, str] | None = None,
        manual_context: dict | None = None,
        progress_callback: Callable[[dict], None] | None = None,
    ) -> DeepReadAnalysis | None:
        if not self.deep_read_enabled():
            return None
        self._ensure_supported_provider()

        raw_full_text = str(full_text or "").strip()
        normalized_full_text = clean_abstract_text(full_text)
        if self.provider != "chatgpt_web_manual" and not normalized_full_text:
            return None

        quality = self.provider == "ollama_api" and self._ollama_deep_read_quality_mode_enabled()
        manual = self.provider == "chatgpt_web_manual"
        schema = self._generation_schema(self._deep_read_schema())
        def prompt_for(text):
            if text.startswith("MULTI_BLOCK_EVIDENCE"):
                text = self._anchored_source(text, raw_full_text)
            if manual:
                return self._build_manual_deep_read_prompt(metadata, related_summary)
            if quality:
                return self._build_ollama_deep_read_final_retry_prompt_v2(metadata, text, related_summary, evidence_context="")
            return self._build_deep_read_prompt(metadata, text, related_summary)
        contracts = [prompt_for(""), schema, related_summary]
        if quality:
            contracts.extend([self._build_ollama_deep_read_evidence_prompt_v2(metadata, "", related_summary),
                              self._ollama_deep_read_evidence_schema_v2(),
                              self._build_ollama_deep_read_revision_prompt_v2(metadata, {}, [], "")])
        cache_key = self._task_key("deep_reads", metadata, raw_full_text, contracts)
        cached = self._read_json_cache("deep_reads", cache_key)
        title = metadata.get("title", "")
        fixed=None
        if cached and reusable_analysis(cached, "analysis_coverage", raw_full_text, root=self.root):
            if not scientific_conflicts(title, raw_full_text, cached):
                return self._deep_read_from_payload(cached)
            if quality:
                fixed=self._clarify_fields(cached,raw_full_text,cache_key)

        prepared, coverage = prepare_source(self, raw_full_text, str(metadata.get("doi") or title),
                                            "deep_read", prompt_for, schema)
        with generation_guard(self, coverage):
            if fixed and fixed is not cached and not scientific_conflicts(title,raw_full_text,fixed):
                payload=fixed
            elif quality:
                if coverage["strategy"] == "chunked":
                    prepared = self._anchored_source(prepared, raw_full_text)
                payload = self._run_ollama_deep_read_quality_v2(metadata, prepared, related_summary,
                    cache_key=cache_key, progress_callback=progress_callback, original_source=raw_full_text)
            else:
                payload = self._run_structured(prompt_for(prepared), schema, f"deep_read_{cache_key}",
                    reasoning_effort=self._analysis_reasoning_effort("deep_reads"),
                    manual_context=manual_context or self._manual_context_for_deep_read(metadata, prepared))
            payload = self._review_payload(payload, raw_full_text, coverage,
                scientific_conflicts(title, raw_full_text, payload), deep=True, title=title)
            result = self._deep_read_from_payload({**payload, "analysis_coverage": coverage})
        payload["analysis_coverage"] = complete_manifest(self, coverage)
        result.coverage.update(payload["analysis_coverage"])
        self._write_json_cache("deep_reads", cache_key, payload)
        return result

    def _report_from_payload(self, payload: dict, summaries=()) -> ReportAnalysis:
        return ReportAnalysis(
            evidence_sections={item["section"]:item["claims"] for item in payload.get("evidence_sections", [])},
            reference_papers=list(summaries),
            batch_diagnostics=[
                *payload.get("batch_diagnostics", []),
                *(payload.get("evidence_validation") or {}).get("issues", []),
                *(payload.get("reference_validation") or {}).get("issues", []),
            ],
            overview_bullets=self._normalize_text_list(payload.get("overview_bullets", [])),
            daily_suggestions=self._normalize_text_list(payload.get("daily_suggestions", [])),
            preference_overview=str(payload.get("preference_overview", "")).strip(),
            work_implication=str(payload.get("work_implication", "")).strip(),
            preference_paper_indices=self._normalize_index_list(payload.get("preference_paper_indices", [])),
            work_implication_paper_indices=self._normalize_index_list(payload.get("work_implication_paper_indices", [])),
            topic_insights=[
                TopicInsight(label=str(item["label"]).strip(), summary=str(item.get("summary", "")).strip(), claims=item.get("claims", []))
                for item in payload.get("topic_insights", [])
                if str(item.get("label", "")).strip() and str(item.get("summary", "")).strip()
            ],
            journal_insights=[
                JournalInsight(journal=str(item["journal"]).strip(), summary=str(item["summary"]).strip())
                for item in (payload.get("journal_insights") or [])
                if isinstance(item, dict) and str(item.get("journal", "")).strip() and str(item.get("summary", "")).strip()
            ],
        )

    def _normalize_index_list(self, values: object) -> list[int]:
        if not isinstance(values, list):
            return []
        normalized: list[int] = []
        for item in values:
            try:
                value = int(item)
            except Exception:
                continue
            if value <= 0 or value in normalized:
                continue
            normalized.append(value)
        return normalized[:4]

    def _deep_read_from_payload(self, payload: dict) -> DeepReadAnalysis:
        fields = {key:str(payload.get(key, "")).strip() for key in DeepReadAnalysis.__dataclass_fields__ if key not in {"tags", "coverage"}}
        return DeepReadAnalysis(coverage=payload.get("analysis_coverage", {}), tags=self._normalize_tags([str(item).strip() for item in payload.get("tags", []) if str(item).strip()]), **fields)


    def _run_ollama_deep_read_quality_v2(
        self,
        metadata: dict[str, str],
        full_text: str,
        related_summary: dict[str, str] | None,
        *,
        cache_key: str,
        original_source: str = "",
        progress_callback: Callable[[dict], None] | None = None,
    ) -> dict:
        evidence_payload = self._ollama_deep_read_evidence_payload_v2(
            metadata,
            full_text,
            related_summary,
            cache_key=cache_key,
            progress_callback=progress_callback,
        )
        evidence_context = self._format_ollama_deep_read_evidence_context_v2(evidence_payload)
        final_context = self._ollama_deep_read_final_context_v2(full_text)
        _emit_analysis_progress(progress_callback, stage="ollama_final", message="正在基于证据提纲生成最终深度解读。")
        schema = self._generation_schema(self._deep_read_schema())
        def final_prompt(outline):
            return self._build_ollama_deep_read_final_prompt_v2(metadata, final_context, related_summary, evidence_context=outline)
        prompt = final_prompt(evidence_context)
        omitted = not envelope_size(self._ollama_settings_for_request("deep_read"), prompt, schema)["fits"]
        if omitted:
            prompt = final_prompt("")
        retry_prompt = self._append_ollama_strict_json_retry_rules(prompt, stage="final")
        payload = self._run_ollama_deep_read_structured_with_repair(
            prompt,
            schema,
            f"deep_read_{cache_key}",
            stage="final",
            retry_prompt=retry_prompt,
            progress_callback=progress_callback,
        )
        payload = self._normalize_ollama_deep_read_payload(payload)
        issues = self._ollama_deep_read_quality_issues(payload, evidence_payload)
        from .verdict import duration_context
        issues.extend(scientific_conflicts(metadata.get("title", ""), original_source or full_text, payload))
        if issues:
            _emit_analysis_progress(progress_callback, stage="ollama_revision", message="正在修订深度解读初稿。")
            revision_prompt = self._build_ollama_deep_read_revision_prompt_v2(
                metadata,
                payload,
                issues,
                evidence_context + duration_context(original_source or full_text,issues),
            )
            try:
                revised = self._run_ollama_deep_read_structured_with_repair(
                    revision_prompt,
                    schema,
                    f"deep_read_revision_{cache_key[:20]}",
                    stage="revision",
                    retry_prompt=self._append_ollama_strict_json_retry_rules(revision_prompt, stage="revision"),
                    progress_callback=progress_callback,
                )
                payload = self._normalize_ollama_deep_read_payload(revised)
            except IncompleteAnalysis:
                payload["needs_manual_review"] += "\n修订超出容量或输出未完成，保留初稿，请人工复核。"
            except AnalysisProviderInvalidOutput:
                _emit_analysis_progress(
                    progress_callback,
                    stage="ollama_revision_skipped",
                    message="Ollama 修订阶段 JSON 仍无效，已保留最终初稿并标记人工复核。",
                )
                payload = self._mark_ollama_revision_skipped(payload)
        if omitted:
            payload["needs_manual_review"] += "\n容量受限，终稿保留全部输入材料，未附加模型提纲。"
        return self._clarify_fields(payload,original_source or full_text,cache_key)

    def _clarify_fields(self,payload,source,cache_key):
        from .verdict import LEVELS
        def relation_request(prompt,refs):
            schema=structured_schema("relation_review",dict(reference={"type":"string","enum":[*refs,""]},
                                     reason={"type":"string"},level={"type":"string","enum":list(LEVELS)}))
            return self._run_structured(prompt,schema,"deep_read_relation_"+cache_key[:20])
        payload=clarify_relation(payload,source,self.user_preferences.research_focus,relation_request)
        duration_schema=structured_schema("duration_review",{k:{"type":"string"} for k in ("quote","revision")})
        return clarify_duration(payload,source,lambda p:self._run_structured(
            p,duration_schema,"deep_read_duration_"+cache_key[:20]))

    def _ollama_deep_read_evidence_payload_v2(
        self,
        metadata: dict[str, str],
        full_text: str,
        related_summary: dict[str, str] | None,
        *,
        cache_key: str,
        progress_callback: Callable[[dict], None] | None = None,
    ) -> dict:
        evidence_key = hashlib.sha1(f"deep_read_evidence_v3|{cache_key}".encode("utf-8")).hexdigest()
        cached = self._read_json_cache("deep_read_evidence", evidence_key)
        if cached is not None:
            return cached
        _emit_analysis_progress(progress_callback, stage="ollama_evidence", message="正在用全文整理证据边界。")
        evidence_source_text = self._ollama_deep_read_final_context_v2(full_text)
        prompt = self._build_ollama_deep_read_evidence_prompt_v2(metadata, evidence_source_text, related_summary)
        retry_prompt = self._build_ollama_deep_read_evidence_retry_prompt_v2(metadata, evidence_source_text, related_summary)
        payload = self._run_ollama_deep_read_structured_with_repair(
            prompt,
            self._ollama_deep_read_evidence_schema_v2(),
            f"deep_read_evidence_v3_{cache_key[:20]}",
            stage="evidence",
            retry_prompt=retry_prompt,
            progress_callback=progress_callback,
        )
        self._write_json_cache("deep_read_evidence", evidence_key, payload)
        return payload

    def _run_ollama_deep_read_structured_with_repair(
        self,
        prompt: str,
        schema: dict,
        name: str,
        *,
        stage: str,
        retry_prompt: str | None = None,
        progress_callback: Callable[[dict], None] | None = None,
    ) -> dict:
        label=self._ollama_deep_read_stage_label(stage)
        for retry,body in enumerate((prompt,retry_prompt)):
            try:
                payload=self._run_structured(body,schema,name+("_json_retry" if retry else ""))
            except AnalysisProviderInvalidOutput as exc:
                payload=self._repair_ollama_deep_read_payload_from_error(schema,exc)
                if payload is None:
                    if retry or not retry_prompt:
                        raise
                    continue
                event="json_repaired_after_retry" if retry else "json_repaired"
                message=("严格重试" if retry else "")+" JSON 已本地修复。"
            else:
                if not retry:
                    return payload
                event,message="json_retried","严格重试 JSON 已通过。"
            _emit_analysis_progress(progress_callback,stage=f"ollama_{stage}_{event}",
                                    message=f"Ollama 深度解读{label}{message}")
            return payload

    def _repair_ollama_deep_read_payload_from_error(
        self,
        schema: dict,
        exc: AnalysisProviderInvalidOutput,
    ) -> dict | None:
        raw = self._invalid_output_text(exc)
        if not raw:
            return None
        schema_name = str((schema or {}).get("name", "") or "")
        if schema_name not in {"deep_read_analysis", "ollama_deep_read_evidence_v2"}:
            try:
                return _parse_structured_output("ollama_api", raw, schema=schema)
            except StructuredOutputParseError:
                return None
        for candidate in self._ollama_deep_read_json_repair_candidates(raw):
            payload = self._load_ollama_json_candidate(candidate)
            if not isinstance(payload, dict):
                continue
            payload = self._repair_ollama_deep_read_payload_keys(payload, schema)
            if not self._looks_like_ollama_deep_read_payload(payload, schema):
                continue
            completed = self._complete_ollama_deep_read_payload(payload, schema)
            try:
                return _parse_structured_output(
                    "ollama_api",
                    json.dumps(completed, ensure_ascii=False),
                    schema=schema,
                )
            except StructuredOutputParseError:
                continue
        return None

    def _ollama_deep_read_json_repair_candidates(self, raw: str) -> list[str]:
        sources: list[str] = []

        def add(value: str) -> None:
            clean = str(value or "").strip()
            if clean and clean not in sources:
                sources.append(clean)

        stripped = self._strip_ollama_json_fence(raw)
        add(raw)
        add(stripped)
        add(_extract_json_object_candidate(raw))
        add(_extract_json_object_candidate(stripped))
        add(self._slice_first_to_last_json_brace(stripped))

        candidates: list[str] = []
        for source in sources:
            repaired = self._repair_ollama_deep_read_json_text(source)
            for candidate in [source, repaired, *_ollama_json_repair_candidates(repaired)]:
                clean = str(candidate or "").strip()
                if clean and clean not in candidates:
                    candidates.append(clean)
        return candidates

    def _strip_ollama_json_fence(self, value: str) -> str:
        text = str(value or "").strip()
        if not text.startswith("```"):
            return text
        lines = text.splitlines()
        if lines and lines[0].lstrip().startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip().startswith("```"):
            lines = lines[:-1]
        return "\n".join(lines).strip()

    def _slice_first_to_last_json_brace(self, value: str) -> str:
        text = str(value or "").strip()
        start = text.find("{")
        end = text.rfind("}")
        if start < 0 or end <= start:
            return text
        return text[start:end + 1].strip()

    def _repair_ollama_deep_read_json_text(self, value: str) -> str:
        text = self._strip_ollama_json_fence(value)
        text = re.sub(r"(?m)^(\s*)[-*]\s+(?=\"[^\"]+\"\s*:)", r"\1", text)
        text = re.sub(r"(?m)^(\s*)[．。·、，,]+(?=\"[^\"]+\"\s*:)", r"\1", text)
        text = re.sub(r"(?m)^(\s*)[\u4e00-\u9fff]{1,2}(?=\"[^\"\n]+\"\s*[,}\]])", r"\1", text)
        text = re.sub(r'(?m)^(\s*)_([A-Za-z][A-Za-z0-9_]*)"\s*:', r'\1"\2":', text)
        text = re.sub(r'(?m)^(\s*)([A-Za-z_][A-Za-z0-9_]*)"\s*:', r'\1"\2":', text)
        text = re.sub(
            r'(?m)^(\s*)"?(?:_?open_questions|open_question|open_issues)"?\s*:',
            r'\1"open_questions":',
            text,
        )
        text = re.sub(
            r'(?m)^(\s*)"?(?:ers_findings|secondaryfindings|secondary_findings_list)"?\s*:',
            r'\1"secondary_findings":',
            text,
        )
        text = re.sub(r'(?<=[。.!?！？；;\)])""(?=\s*[,}\]])', r'"', text)
        text = re.sub(
            r'(?ms)^(\s*"reproducibility"\s*:\s*"(?:\\.|[^"\\])*")\s*\n\s*}\s*,\s*\n'
            r'(\s*"(?:relation|final_conclusion|relation_to_my_work|follow_up_questions|needs_manual_review|knowledge_position)"\s*:)',
            r"\1,\n\2",
            text,
        )
        for key in EVIDENCE_LABELS:
            if key == "research_problem":
                continue
            text = re.sub(
                rf'(?m)(^\s{{4}}"(?:\\.|[^"\\])*"\s*,?\s*\n)(\s{{2}}"{key}"\s*:)',
                r"\1  ],\n\2",
                text,
            )
        return text

    def _load_ollama_json_candidate(self, candidate: str) -> object | None:
        clean = str(candidate or "").strip()
        if not clean:
            return None
        try:
            return json.loads(clean)
        except json.JSONDecodeError:
            try:
                return ast.literal_eval(clean)
            except Exception:
                return None

    def _repair_ollama_deep_read_payload_keys(self, payload: dict, schema: dict) -> dict:
        return _repair_structured_payload_aliases(payload, schema)

    def _looks_like_ollama_deep_read_payload(self, payload: dict, schema: dict) -> bool:
        required = set(schema.get("schema",{}).get("required",[]))
        if not required or len(required-payload.keys())>2:
            return False
        if schema.get("name")=="ollama_deep_read_evidence_v2":
            return "research_problem" in payload and bool({"method_chain","hard_findings"} & payload.keys())
        return (schema.get("name")=="deep_read_analysis" and "one_sentence_overview" in payload
                and bool({"key_results","how"} & payload.keys()))

    def _complete_ollama_deep_read_payload(self, payload: dict, schema: dict) -> dict:
        schema_name = str((schema or {}).get("name", "") or "")
        required = [str(item) for item in (((schema or {}).get("schema") or {}).get("required", []) or [])]
        completed = dict(payload or {})
        missing = [key for key in required if key not in completed]
        if schema_name == "ollama_deep_read_evidence_v2":
            for key in required:
                value = completed.get(key)
                if key not in completed:
                    completed[key] = []
                elif isinstance(value, (dict,list)):
                    completed[key] = self._flatten_ollama_deep_read_json_value(value)
                else:
                    completed[key] = str(value or "").strip()
            return completed

        if schema_name == "deep_read_analysis":
            for key in required:
                if key == "tags":
                    completed[key] = self._normalize_ollama_tags(completed.get(key, []))
                    continue
                if key == "final_conclusion" and not str(completed.get(key, "") or "").strip():
                    completed[key] = self._fallback_ollama_final_conclusion(completed)
                    continue
                if key not in completed:
                    completed[key] = ""
            if missing:
                note = "Ollama 深度解读结构化输出缺少字段，已本地补齐：{}；需人工复核补齐内容。".format(
                    "、".join(missing)
                )
                existing = str(completed.get("needs_manual_review", "") or "").strip()
                completed["needs_manual_review"] = f"{existing}\n{note}".strip() if existing else note
            return completed
        return completed

    def _flatten_ollama_deep_read_json_value(self, value: object) -> list[str]:
        if isinstance(value, dict):
            parts: list[str] = []
            for raw_key, raw_value in value.items():
                label = str(raw_key).strip()
                flattened = self._flatten_ollama_deep_read_json_value(raw_value)
                if not flattened:
                    continue
                body = "；".join(flattened)
                parts.append(f"{label}：{body}" if label else body)
            return parts
        if isinstance(value, list):
            return [part for item in value for part in self._flatten_ollama_deep_read_json_value(item)]
        text = str(value or "").strip()
        return [text] if text else []

    def _fallback_ollama_final_conclusion(self, payload: dict) -> str:
        for key in ("one_sentence_overview", "relation", "contribution", "key_results"):
            value = self._stringify_ollama_deep_read_value(payload.get(key, ""), field=key).strip()
            if value:
                return value
        return "Ollama 输出缺少 final_conclusion，需依据正文和关键结果人工复核最终结论。"

    def _build_ollama_deep_read_evidence_retry_prompt_v2(
        self,
        metadata: dict[str, str],
        full_text: str,
        related_summary: dict[str, str] | None,
    ) -> str:
        prompt = self._build_ollama_deep_read_evidence_prompt_v2(metadata, full_text.strip(), related_summary)
        return self._append_ollama_strict_json_retry_rules(prompt, stage="evidence")

    def _build_ollama_deep_read_final_retry_prompt_v2(self, metadata, final_context, related_summary, *, evidence_context):
        prompt = self._build_ollama_deep_read_final_prompt_v2(
            metadata, final_context.strip(), related_summary, evidence_context=evidence_context)
        return self._append_ollama_strict_json_retry_rules(prompt, stage="final")

    def _ollama_deep_read_retry_context(self, text: str, *, max_chars: int) -> str:
        return str(text or "").strip()

    def _append_ollama_strict_json_retry_rules(self, prompt: str, *, stage: str) -> str:
        from .prompt_assets import prompt_requirement_lines
        rules = prompt_requirement_lines("ollama_json_retry.md")
        if stage in {"final", "revision"}:
            rules.append("schema 中的字符串字段必须输出字符串，不要输出对象或数组；需要分点时在同一个字符串内写 1. 2. 3.。")
        return "\n".join([str(prompt or "").strip(),"",*rules]).strip()

    def _ollama_deep_read_stage_label(self, stage: str) -> str:
        names = {"evidence": "证据阶段", "final": "最终阶段", "revision": "修订阶段"}
        return names.get(str(stage or "").strip(), "阶段")

    def _mark_ollama_revision_skipped(self, payload: dict) -> dict:
        adjusted = dict(payload or {})
        note = "Ollama 修订阶段结构化输出无效，已保留最终初稿；需人工复核修订建议。"
        existing = str(adjusted.get("needs_manual_review", "") or "").strip()
        adjusted["needs_manual_review"] = f"{existing}\n{note}".strip() if existing else note
        return adjusted

    def _format_ollama_deep_read_evidence_context_v2(self, payload: dict) -> str:
        lines: list[str] = []
        for key, label in EVIDENCE_LABELS.items():
            value = self._format_evidence_value(payload.get(key, ""), numbered=True)
            if value:
                lines.append(f"{label}：\n{value}")
        return "\n\n".join(lines)

    def _ollama_deep_read_final_context_v2(self, full_text: str, *, max_chars: int | None = None) -> str:
        # This helper is only used by the Ollama quality pipeline. Capacity is handled
        # before the pipeline; it must not silently discard raw source intervals.
        return str(full_text or "").strip()

    def _normalize_ollama_deep_read_payload(self, payload: dict) -> dict:
        normalized = dict(payload or {})
        if "chinese_title" not in normalized and "chinese_und_title" in normalized:
            normalized["chinese_title"] = normalized.get("chinese_und_title")
        required = self._deep_read_schema()["schema"]["required"]
        for key in required:
            if key == "tags":
                normalized[key] = self._normalize_ollama_tags(normalized.get(key, []))
                continue
            text_value = self._stringify_ollama_deep_read_value(normalized.get(key, ""), field=key)
            normalized[key] = self._repair_ollama_deep_read_terms(text_value)
        normalized["why"] = re.sub(r"^[:：\s]+", "", str(normalized.get("why", "") or "").strip())
        normalized["why"] = re.sub(r"^作者要解决的问题是[:：]\s*[:：]\s*", "作者要解决的问题是：", normalized["why"])
        return normalized

    def _normalize_ollama_tags(self, value: object) -> list[str]:
        if isinstance(value, list):
            return [str(item).strip() for item in value if str(item).strip()]
        text = str(value or "").strip()
        if not text:
            return []
        return [item.strip(" #") for item in re.split(r"[,，;；\s]+", text) if item.strip(" #")]

    def _stringify_ollama_deep_read_value(self, value: object, *, field: str = "") -> str:
        parsed = self._parse_ollama_structured_text(value)
        if parsed is not None and parsed is not value:
            return self._stringify_ollama_deep_read_value(parsed, field=field)
        if isinstance(value, list):
            return self._format_ollama_deep_read_list(value, field=field)
        if isinstance(value, dict):
            return self._format_ollama_deep_read_dict(value, field=field)
        return str(value or "").strip()

    def _parse_ollama_structured_text(self, value: object) -> object | None:
        if isinstance(value, (list, dict)):
            return None
        text = str(value or "").strip()
        if not ((text.startswith("[") and text.endswith("]")) or (text.startswith("{") and text.endswith("}"))):
            return None
        return self._load_ollama_json_candidate(text)

    def _format_ollama_deep_read_dict(self, value: dict, *, field: str) -> str:
        key_result_labels = ("硬结论", "次级结论", "合理推论", "需进一步研究讨论的结论")
        if field == "key_results":
            blocks: list[str] = []
            for label in key_result_labels:
                if label not in value:
                    continue
                body = self._format_ollama_deep_read_list(value.get(label), field=field)
                if body:
                    blocks.append(f"{label}：\n{body}")
            if blocks:
                return "\n".join(blocks)

        blocks = []
        for raw_key, raw_value in value.items():
            label = str(raw_key).strip()
            if not label:
                continue
            body = self._stringify_ollama_deep_read_value(raw_value, field=field).strip()
            if not body:
                continue
            blocks.append(f"{label}：\n{body}")
        return "\n".join(blocks)

    def _format_ollama_deep_read_list(self, value: object, *, field: str) -> str:
        if not isinstance(value, list):
            text = str(value or "").strip()
            return text
        items: list[str] = []
        for item in value:
            if isinstance(item, dict):
                item_text = self._format_ollama_deep_read_dict(item, field=field)
            elif isinstance(item, list):
                item_text = self._format_ollama_deep_read_list(item, field=field)
            else:
                item_text = str(item or "").strip()
            item_text = re.sub(r"^\s*\d+[.．、)）]\s*", "", item_text.strip())
            if item_text:
                items.append(item_text)
        return "\n".join(f"{index}. {item}" for index, item in enumerate(items, start=1))

    def _repair_ollama_deep_read_terms(self, value: str) -> str:
        text = str(value or "").strip()
        text = text.replace("这篇文章的目标是本文通过", "这篇文章通过")
        text = re.sub(r"^本文通过", "这篇文章通过", text)
        return text

    def _ollama_deep_read_quality_issues(self, payload: dict, evidence_payload: dict) -> list[str]:
        issues: list[str] = []
        core_length = sum(len(str(payload.get(k,""))) for k in DeepReadAnalysis.__dataclass_fields__
                          if k not in {"chinese_title","tags","paper_type","knowledge_position"})
        if core_length < 2600:
            issues.append("深度解读正文偏短，整体判断密度不足。")
        key_result_counts = self._ollama_key_result_counts(str(payload.get("key_results", "") or ""))
        sparse_labels = [label for label, count in key_result_counts.items() if count < 1]
        if sparse_labels:
            issues.append(f"以下类别缺少结果，请仅补充有原文支持的内容或说明证据不足：{'、'.join(sparse_labels)}。")
        if self._ollama_payload_contains_list_repr(payload):
            issues.append("存在 Python/JSON 列表字符串，需要改成逐条编号文本。")
        if len(str(payload.get("needs_manual_review", "") or "")) < 35:
            issues.append("需要人工复核的点过短，应明确列出图表、公式、抽取缺损或争议性解释。")
        evidence_text = json.dumps(evidence_payload, ensure_ascii=False)
        if "缺损" in evidence_text and "缺损" not in str(payload.get("needs_manual_review", "")):
            issues.append("证据预分析提到全文抽取缺损，最终报告需要在人工复核点中保留。")
        return issues

    def _ollama_key_result_counts(self, value: str) -> dict[str, int]:
        labels = ("硬结论", "次级结论", "合理推论", "需进一步研究讨论的结论")
        text = str(value or "")
        counts: dict[str, int] = {}
        for index, label in enumerate(labels):
            next_labels = labels[index + 1 :]
            if next_labels:
                next_pattern = "|".join(re.escape(item) for item in next_labels)
                pattern = rf"{re.escape(label)}[:：]?\s*(.*?)(?={next_pattern}[:：]?|\Z)"
            else:
                pattern = rf"{re.escape(label)}[:：]?\s*(.*)\Z"
            match = re.search(pattern, text, flags=re.S)
            body = match.group(1).strip() if match else ""
            numbered = re.findall(r"(?m)^\s*(?:\d+[.．、)）]|[-*])\s+", body)
            if numbered:
                counts[label] = len(numbered)
            else:
                sentences = [item for item in re.split(r"[。！？；]\s*", body) if item.strip()]
                counts[label] = len(sentences)
        return counts

    def _ollama_payload_contains_list_repr(self, payload: dict) -> bool:
        for value in payload.values():
            if not isinstance(value, str):
                continue
            text = value.strip()
            if text.startswith("[") and text.endswith("]"):
                return True
            if "['" in text or '["' in text:
                return True
        return False

    def _recover_ollama_article_payload(
        self,
        row: Row,
        prompt: str,
        schema: dict,
        request_name: str,
        exc: AnalysisProviderInvalidOutput,
    ) -> dict:
        repaired = self._repair_ollama_article_payload_from_error(row, schema, exc)
        if repaired is not None:
            return repaired

        retry_prompt = "\n".join(
            [
                prompt,
                "",
                "上一次输出不是合法的完整 JSON。本次必须只输出一个 JSON 对象，不能输出思考过程、Markdown、代码块或解释文字。",
                "required 字段即使证据不足也要保留；信息不足处用空字符串或空数组，不要省略字段。",
            ]
        )
        try:
            payload = self._run_ollama_structured(retry_prompt, schema, f"{request_name}_json_retry")
        except AnalysisProviderInvalidOutput:
            raise exc
        return self._coerce_article_payload(row, payload)

    def _repair_ollama_article_payload_from_error(
        self,
        row: Row,
        schema: dict,
        exc: AnalysisProviderInvalidOutput,
    ) -> dict | None:
        raw = self._invalid_output_text(exc)
        if not raw:
            return None
        extracted = _extract_json_object_candidate(raw)
        for candidate in [extracted, *_ollama_json_repair_candidates(extracted)]:
            payload = self._load_ollama_json_candidate(candidate)
            if not isinstance(payload, dict):
                continue
            if not self._looks_like_article_payload(payload, schema):
                continue
            coerced = self._coerce_article_payload(row, payload)
            if self._article_payload_has_required_keys(coerced, schema):
                return coerced
        return None

    def _invalid_output_text(self, exc: AnalysisProviderInvalidOutput) -> str:
        if exc.detail_path is not None and exc.detail_path.exists():
            text = exc.detail_path.read_text(encoding="utf-8", errors="replace")
            marker = "raw output:"
            if marker in text:
                return text.split(marker, 1)[1].strip()
            return text.strip()
        return exc.raw_preview.strip()

    def _article_payload_has_required_keys(self, payload: dict, schema: dict) -> bool:
        required = list(((schema or {}).get("schema") or {}).get("required", []) or [])
        return all(str(item) in payload for item in required)

    def _looks_like_article_payload(self, payload: dict, schema: dict) -> bool:
        required = {str(item) for item in (((schema or {}).get("schema") or {}).get("required", []) or [])}
        article_aliases = {"中文题目", "标题", "摘要", "标签", "一句话总结", "one_sentence_summary"}
        return bool(required.intersection(payload) or article_aliases.intersection(map(str,payload)))

    def _coerce_article_payload(self, row: Row, payload: dict) -> dict:
        row_title = str(row["title"] if "title" in row.keys() else "")
        coerced = dict(evidence_quotes=payload.get("evidence_quotes", []), tags=self._coerce_article_tags(payload.get("tags")))
        coerced["chinese_title"] = self._coerce_article_string_field(payload.get("chinese_title"),
                                                                    fallback=clean_title_text(row_title))
        for key in ("body", "supplement", "recommendation", "one_sentence"):
            coerced[key] = self._coerce_article_string_field(payload.get(key))
        return coerced

    def _coerce_article_string_field(self, value: object, *, fallback: str = "") -> str:
        if value is None:
            return fallback
        if isinstance(value, str):
            return clean_abstract_text(value) or fallback
        if isinstance(value, list):
            return clean_abstract_text("；".join(str(item).strip() for item in value if str(item).strip())) or fallback
        if isinstance(value, dict):
            return clean_abstract_text(json.dumps(value, ensure_ascii=False)) or fallback
        return clean_abstract_text(str(value)) or fallback

    def _coerce_article_tags(self, value: object) -> list[str]:
        raw_items: list[object]
        if isinstance(value, list):
            raw_items = value
        elif isinstance(value, str):
            text = value.strip()
            parsed = self._parse_ollama_structured_text(text)
            if isinstance(parsed, list):
                raw_items = parsed
            else:
                raw_items = re.split(r"[,，;；、\s]+", text)
        elif value is None:
            raw_items = []
        else:
            raw_items = [value]
        tags: list[str] = []
        for item in raw_items:
            clean = re.sub(r"\s+", "", str(item or "").strip().strip("#"))
            if clean and clean not in tags:
                tags.append(clean)
        return tags[:8]

    def _short_article_retry_row(self, row: Row) -> dict:
        if self.provider != "codex_local":
            return dict(row)
        short_row = dict(row)
        source_kind = str(short_row.get("summary_source_kind", "") or "").strip().lower()
        preserve_blocks = source_kind in {"html_full_text", "local_pdf_full_text", "downloaded_pdf", "provided_pdf"}
        source_text = _prepare_article_source_text_for_prompt(
            str(short_row.get("abstract", "") or ""),
            preserve_blocks=preserve_blocks,
        )
        max_chars = 2600 if preserve_blocks else 1600
        if len(source_text) > max_chars:
            source_text = source_text[:max_chars].rsplit(" ", 1)[0].strip() + (" ..." if not preserve_blocks else "\n...")
        short_row["abstract"] = source_text
        return short_row

    @observed_operation("model_analysis")
    def _run_structured(
        self,
        prompt: str,
        schema: dict,
        name: str,
        *,
        reasoning_effort: str = "",
        manual_context: dict | None = None,
    ) -> dict:
        pin(self)
        if self.provider in {"openai_api", "openrouter_api", "ollama_api"}:
            settings = self._ollama_settings_for_request(name) if self.provider == "ollama_api" else self.config.get(self.provider, {})
            if not envelope_size(settings, prompt, schema)["fits"]:
                raise IncompleteAnalysis("Request envelope exceeds conservative capacity; no input was silently discarded")
        if self.provider == "codex_local":
            return self._run_codex_structured(prompt, schema, name, reasoning_effort=reasoning_effort)
        if self.provider == "openai_api":
            return self._run_openai_structured(prompt, schema, name)
        if self.provider == "openrouter_api":
            return self._run_openrouter_structured(prompt, schema, name)
        if self.provider == "ollama_api":
            return self._run_ollama_structured(prompt, schema, name)
        if self.provider == "chatgpt_web_manual":
            return self._run_chatgpt_web_manual_structured(
                prompt,
                schema,
                name,
                reasoning_effort=reasoning_effort,
                manual_context=manual_context,
            )
        raise RuntimeError(f"Unsupported analysis provider: {self.provider}")

    def _run_codex_structured(self, prompt: str, schema: dict, name: str, *, reasoning_effort: str = "") -> dict:
        pin(self, "codex_local")
        schema_path = self.tmp_root / f"{name}_schema.json"
        output_path = self.tmp_root / f"{name}_output.json"
        stderr_path = self.tmp_root / f"{name}_codex.stderr.log"
        exec_root = Path(tempfile.mkdtemp(prefix="sciencemonitor_codex_exec_"))
        schema_path.write_text(json.dumps(schema["schema"], ensure_ascii=False), encoding="utf-8")
        output_path.unlink(missing_ok=True)
        stderr_path.unlink(missing_ok=True)

        settings = self.config.get("codex_local", {})
        codex_executable = self._resolve_codex_executable(settings)
        cmd = [
            codex_executable,
            "exec",
            "--sandbox",
            str(settings.get("sandbox", "read-only") or "read-only"),
            "--skip-git-repo-check",
            "--output-schema",
            str(schema_path),
            "--output-last-message",
            str(output_path),
            "--cd",
            str(exec_root),
        ]
        model = str(settings.get("model", "") or "").strip()
        if model:
            cmd.extend(["--model", model])
        normalized_effort = self._normalize_reasoning_effort(reasoning_effort)
        if normalized_effort:
            cmd.extend(["-c", f'model_reasoning_effort="{normalized_effort}"'])
        cmd.append(prompt)
        timeout = int(settings.get("timeout_seconds", 180) or 180)
        try:
            with stderr_path.open("w", encoding="utf-8") as stderr_handle:
                try:
                    subprocess.run(
                        cmd,
                        cwd=exec_root,
                        check=True,
                        timeout=timeout,
                        stdout=subprocess.DEVNULL,
                        stderr=stderr_handle,
                        env=self._subprocess_env(),
                    )
                except FileNotFoundError as exc:
                    raise RuntimeError(
                        f"Codex executable not found: {codex_executable}. "
                        "Set codex_local.executable in config/analysis.json or SCIENCEMONITOR_CODEX_BIN."
                    ) from exc
                except subprocess.TimeoutExpired as exc:
                    raise RuntimeError(
                        f"codex_local analysis timed out after {timeout}s. "
                        f"Details: {stderr_path}"
                    ) from exc
                except subprocess.CalledProcessError as exc:
                    stderr_text = stderr_path.read_text(encoding="utf-8") if stderr_path.exists() else ""
                    raise RuntimeError(
                        _summarize_codex_failure(exc.returncode, stderr_text, stderr_path)
                    ) from exc
        finally:
            shutil.rmtree(exec_root, ignore_errors=True)
            record_codex_usage(stderr_path)
        if not output_path.exists():
            stderr_text = stderr_path.read_text(encoding="utf-8") if stderr_path.exists() else ""
            raise RuntimeError(_summarize_codex_missing_output(stderr_text, stderr_path))
        return json.loads(output_path.read_text(encoding="utf-8"))

    def _api_request_settings(self, provider, name):
        settings = dict(self.config.get(provider, {}))
        if name.startswith(("source_chunk", "source_reduce")):
            settings["system_prompt"] = "Select only the supplied fragment IDs and their categories. Return JSON without quotations."
        return settings

    def _run_openai_structured(self, prompt: str, schema: dict, name: str) -> dict:
        settings = self._api_request_settings("openai_api", name)
        result = api_call(self, "openai_api", settings, prompt, schema, name, lambda: run_openai_structured(settings, prompt, schema))
        return result.payload

    def _run_openrouter_structured(self, prompt: str, schema: dict, name: str) -> dict:
        settings = self._api_request_settings("openrouter_api", name)
        result = api_call(self, "openrouter_api", settings, prompt, schema, name, lambda: run_openrouter_structured(settings, prompt, schema))
        return result.payload

    def _run_ollama_structured(self, prompt: str, schema: dict, name: str) -> dict:
        settings = self._ollama_settings_for_request(name)
        if not envelope_size(settings, prompt, schema)["fits"]:
            raise IncompleteAnalysis("Ollama request exceeds configured context")
        timeout_seconds = int(settings.get("timeout_seconds", 900) or 900)
        if getattr(self, "_ollama_batch_depth", 0):
            self._ollama_batch_used = True
        try:
            result = api_call(self, "ollama_api", settings, prompt, schema, name, lambda: run_ollama_structured(settings, prompt, schema, request_name=name))
        except TimeoutError as exc:
            raise AnalysisProviderTimeout(
                "ollama_api",
                timeout_seconds=timeout_seconds,
                request_name=name,
                phase="analysis",
            ) from exc
        except StructuredOutputParseError as exc:
            detail_path = self._write_invalid_provider_output(name, exc)
            if exc.detail == "output_length_limit_or_incomplete":
                raise IncompleteAnalysis(f"Model output ended at a length limit; incomplete response retained at {detail_path}") from exc
            raise AnalysisProviderInvalidOutput(
                "ollama_api",
                request_name=name,
                detail=exc.detail,
                raw_preview=exc.output_preview,
                detail_path=detail_path,
                phase="analysis",
            ) from exc
        return result.payload

    def _ollama_settings_for_request(self, name: str) -> dict:
        return ollama_request_settings(self, name)


    def _ollama_deep_read_quality_mode_enabled(self) -> bool:
        settings = self.config.get("ollama_api", {})
        return bool(settings.get("deep_read_quality_mode", True))

    def _ollama_deep_read_final_text(self, full_text: str) -> str:
        # Compatibility entry point; actual capacity handling is shared by all phases.
        return str(full_text or "").strip()

    def _format_evidence_value(self, value: object, *, numbered: bool = False) -> str:
        if isinstance(value, list):
            parts = [str(item).strip() for item in value if str(item).strip()]
            if numbered:
                return "\n".join(f"{index}. {part}" for index, part in enumerate(parts, start=1))
            return "；".join(parts)
        return str(value or "").strip()

    def _write_invalid_provider_output(self, name: str, exc: StructuredOutputParseError) -> Path:
        safe_name = re.sub(r"[^A-Za-z0-9_.-]+", "_", str(name or "analysis")).strip("_") or "analysis"
        path = self.tmp_root / f"{safe_name}_invalid_output.txt"
        path.write_text(
            "\n".join(
                [
                    f"provider: {exc.provider}",
                    f"detail: {exc.detail}",
                    "response metadata: " + json.dumps(getattr(exc, "metadata", {}), ensure_ascii=False),
                    "",
                    "raw output:",
                    exc.output_text,
                ]
            ),
            encoding="utf-8",
        )
        return path

    def _run_chatgpt_web_manual_structured(
        self,
        prompt: str,
        schema: dict,
        name: str,
        *,
        reasoning_effort: str = "",
        manual_context: dict | None = None,
    ) -> dict:
        pin(self, "chatgpt_web_manual")
        title = str((manual_context or {}).get("title", "") or name)
        request_kind = str((manual_context or {}).get("request_kind", "") or "analysis")
        bundle = prepare_manual_request_bundle(
            self.root,
            request_id=name,
            request_kind=request_kind,
            title=title,
            prompt=prompt,
            schema=schema,
            reasoning_effort=reasoning_effort,
            context=manual_context,
        )
        payload = load_manual_response(
            self.root,
            request_id=name,
            prompt_signature=bundle.prompt_signature,
            schema=schema,
        )
        if payload is not None:
            return payload
        raise ManualResponsePending(bundle)

    def provider_status(self) -> dict:
        codex_settings = self.config.get("codex_local", {})
        ollama_settings = self.config.get("ollama_api", {})
        codex_executable = self._resolve_codex_executable(codex_settings, strict=False)
        status = {}
        for provider in ("openai_api", "openrouter_api", "ollama_api"):
            prefix = provider.removesuffix("_api")
            settings = self.config.get(provider, {})
            defaults = DEFAULT_ANALYSIS_CONFIG[provider]
            status[prefix+"_base_url"] = resolve_base_url(settings, default_url=defaults["base_url"], provider_name=provider, strict=False)
            status[prefix+"_model"] = str(settings.get("model") or defaults["model"])
            if "api_key_env" in defaults:
                source = resolve_api_key_source(settings, env_name=defaults["api_key_env"], fallback_env_name=provider.upper()+"_KEY")
                status[prefix+"_api_key_source"] = source
                status[prefix+"_api_key_present"] = bool(source)
        manual_counts = manual_status_counts(self.root)
        return {
            **identity(self),
            "provider_supported": self.provider in SUPPORTED_ANALYSIS_PROVIDERS,
            "supported_providers": list(SUPPORTED_ANALYSIS_PROVIDERS),
            "codex_executable": codex_executable,
            "codex_available": bool(codex_executable),
            "codex_model": str(codex_settings.get("model", "") or "").strip(),
            "article_reasoning_effort": self._analysis_reasoning_effort("article_summaries"),
            "report_reasoning_effort": self._analysis_reasoning_effort("report"),
            "deep_read_reasoning_effort": self._analysis_reasoning_effort("deep_reads"),
            **status,
            "ollama_available": check_ollama_available(ollama_settings) if self.provider == "ollama_api" else False,
            "chatgpt_web_manual_root": str(chatgpt_web_manual_root(self.root)),
            "chatgpt_web_manual_pending": int(manual_counts.get("pending", 0)),
            "chatgpt_web_manual_ready": int(manual_counts.get("ready", 0)),
            "chatgpt_web_manual_stale": int(manual_counts.get("stale", 0)),
        }

    def _build_article_prompt(self, row: Row) -> str:
        return build_article_prompt(row, self.user_preferences, conserve_tokens=self.provider == "codex_local")

    _build_manual_article_prompt = staticmethod(build_manual_article_prompt)

    def _build_report_prompt(self, report_date: date, summaries: list[ArticleSummaryResult]) -> str:
        return build_report_prompt(report_date, summaries, self.user_preferences)

    _build_manual_report_prompt = staticmethod(build_manual_report_prompt)

    def _build_deep_read_prompt(
        self,
        metadata: dict[str, str],
        full_text: str,
        related_summary: dict[str, str] | None = None,
        evidence_context: str = "",
    ) -> str:
        return build_deep_read_prompt(metadata, full_text, related_summary, self.user_preferences, evidence_context=evidence_context)


    def _build_ollama_deep_read_evidence_prompt_v2(
        self,
        metadata: dict[str, str],
        full_text: str,
        related_summary: dict[str, str] | None = None,
    ) -> str:
        return build_ollama_deep_read_evidence_prompt_v2(metadata, full_text, related_summary, self.user_preferences)

    def _build_ollama_deep_read_final_prompt_v2(
        self,
        metadata: dict[str, str],
        final_context: str,
        related_summary: dict[str, str] | None = None,
        *,
        evidence_context: str,
    ) -> str:
        return build_ollama_deep_read_final_prompt_v2(metadata, final_context, related_summary,
                                                       self.user_preferences, evidence_context=evidence_context)

    def _build_ollama_deep_read_revision_prompt_v2(
        self,
        metadata: dict[str, str],
        current_payload: dict,
        issues: list[str],
        evidence_context: str,
    ) -> str:
        return build_ollama_deep_read_revision_prompt_v2(metadata, current_payload, issues,
                                                          evidence_context, self.user_preferences)

    _build_manual_deep_read_prompt = staticmethod(build_manual_deep_read_prompt)
    _deep_read_schema = staticmethod(build_deep_read_schema)
    _ollama_deep_read_evidence_schema_v2 = staticmethod(build_ollama_deep_read_evidence_schema_v2)
    _article_schema = staticmethod(build_article_schema)
    _report_schema = staticmethod(build_report_schema)

    def _task_key(self, task, *inputs):
        selection = selection_signature() if task in ("deep_reads", "article_summaries") else ""
        rules = (SCOPE_RULES, GUIDE, ALIGNMENT_RULES) if selection else ""
        signature = (selection, REVIEW_VERSION, rules, self._analysis_signature(task), asdict(self.user_preferences), inputs)
        return hashlib.sha256(json.dumps(signature, ensure_ascii=False, sort_keys=True, default=str).encode()).hexdigest()

    def _article_cache_key(self, row: Row) -> str:
        fields = dict.fromkeys(("title", "source_name", "published_date", "authors", "topic_labels", "abstract", "url"), "")
        fields.update(dict(row))
        identity = fields.get("doi") or fields.get("fingerprint")
        if scientific_brief.enabled(self):
            return self._task_key("article_summaries", identity, fields["title"], fields.get("summary_source_kind"),
                                  fields.get("summary_full_text") or fields["abstract"], scientific_brief.SIGNATURE)[:24]
        prompt = self._build_manual_article_prompt(fields) if self.provider == "chatgpt_web_manual" else self._build_article_prompt(fields)
        if article_results.enabled(self, fields.get("summary_full_text")):
            prompt += article_results.SIGNATURE
        elif self.provider=="ollama_api" and len(str(fields.get("summary_full_text") or ""))>1000:
            prompt += fact_inventory.GUIDE + fact_inventory.REVIEW
        return self._task_key("article_summaries", identity, fields.get("summary_source_kind"),
            fields.get("summary_full_text"), prompt, self._generation_schema(self._article_schema()))[:24]

    def _analysis_reasoning_effort(self, section: str) -> str:
        settings = self.config.get(section, {})
        if not isinstance(settings, dict):
            return ""
        return self._normalize_reasoning_effort(str(settings.get("reasoning_effort", "") or ""))

    def _normalize_reasoning_effort(self, value: str) -> str:
        clean = str(value or "").strip().lower()
        return clean if clean in SUPPORTED_REASONING_EFFORTS else ""

    def _analysis_signature(self, section: str) -> str:
        settings = self.config.get(self.provider, {})
        defaults = {"openai_api":"gpt-5-mini", "openrouter_api":"openai/gpt-5-mini", "ollama_api":"gemma4:26b"}
        model = str(settings.get("model") or "").strip() or defaults.get(self.provider,"default")
        if self.provider == "ollama_api":
            num_ctx = str(settings.get("num_ctx") or "").strip()
            num_predict = str(settings.get("num_predict") or "").strip()
            if section == "deep_reads":
                deep_num_predict = str(settings.get("deep_read_num_predict") or "").strip()
                final_chars = str(settings.get("deep_read_final_max_chars") or "").strip()
                quality = "quality_v2" if settings.get("deep_read_quality_mode", True) else "standard"
                model = (
                    f"{model}|ctx={num_ctx or 'default'}|predict={num_predict or 'default'}"
                    f"|deep_predict={deep_num_predict or 'default'}|final_chars={final_chars or 'default'}|deep_read={quality}"
                )
            else:
                quality = "quality" if settings.get("deep_read_quality_mode", True) else "standard"
                model = f"{model}|ctx={num_ctx or 'default'}|predict={num_predict or 'default'}|deep_read={quality}"
        elif self.provider == "chatgpt_web_manual":
            model = "chatgpt_web_manual"
        effort = self._analysis_reasoning_effort(section) or "default"
        options = {key: settings.get(key) for key in (
            "context_window", "max_output_tokens", "base_url", "system_prompt", "options")}
        if self.provider == "ollama_api":
            prefix = {"article_summaries":"article", "deep_reads":"deep_read"}.get(section, section)
            stages = [prefix] + (["deep_read_evidence"] if prefix == "deep_read" else [])
            if prefix != "report":
                stages.append("source_chunk")
            if prefix in ("article", "deep_read"):
                stages.extend(("claim_audit", "relation_alignment", "relation_reading"))
            if prefix=="deep_read":
                options["retry"]=self._append_ollama_strict_json_retry_rules("",stage="final")
            options.update(systems=[_ollama_system_prompt(stage) for stage in stages],
                           instructions=_ollama_prompt_with_schema_contract("", {}))
        if self.provider in ("ollama_api", "codex_local"):
            options["route"] = route_key(self)
        digest = hashlib.sha256(json.dumps(options, sort_keys=True).encode()).hexdigest()
        return f"{self.provider}|{model}|{effort}|{digest}"

    @observed_operation("cache_lookup")
    def _read_json_cache(self, namespace: str, key: str) -> dict | None:
        if getattr(self, "force_reanalysis", False):
            return None
        try:
            payload = json.loads((self.cache_root / namespace / f"{key}.json").read_text(encoding="utf-8"))
            if isinstance(payload, dict) and payload.pop("_model_route", None) == route_key(self):
                return payload
            return None
        except (OSError, ValueError):
            return None

    def _write_json_cache(self, namespace: str, key: str, payload: dict) -> None:
        pin(self)
        _atomic_json(self.cache_root / namespace / f"{key}.json", {**payload, "_model_route":route_key(self)})

    def _normalize_text_list(self, items: list) -> list[str]:
        normalized: list[str] = []
        if not isinstance(items, list):
            return normalized
        for item in items:
            text = str(item).strip()
            if not text:
                continue
            if "',' " in text or '","' in text or "。','" in text or "；','" in text or '。","' in text or '；","' in text:
                splitter = '","' if '","' in text else "','"
                for part in text.split(splitter):
                    clean = part.strip(" '\"")
                    if clean:
                        normalized.append(clean)
                continue
            normalized.append(text)
        return normalized

    def _load_config(self, path: Path) -> dict:
        if not path.exists():
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(DEFAULT_ANALYSIS_CONFIG, ensure_ascii=False, indent=2), encoding="utf-8")
            return json.loads(json.dumps(DEFAULT_ANALYSIS_CONFIG))
        payload = json.loads(path.read_text(encoding="utf-8"))
        merged = json.loads(json.dumps(DEFAULT_ANALYSIS_CONFIG))
        for key, value in payload.items():
            if isinstance(value, dict) and isinstance(merged.get(key), dict):
                merged[key].update(value)
            else:
                merged[key] = value
        for section in ("article_summaries", "report", "deep_reads"):
            if isinstance(merged.get(section), dict):
                merged[section].pop("fallback_to_rules", None)
        return merged

    def _ensure_supported_provider(self) -> None:
        pin(self, verify=True)
        if self.provider in SUPPORTED_ANALYSIS_PROVIDERS:
            return
        raise RuntimeError(
            "当前 analysis provider 已不再支持。现在只支持 codex_local、openai_api、openrouter_api、ollama_api 或 chatgpt_web_manual。"
        )

    def _resolve_codex_executable(self, settings: dict, strict: bool = True) -> str:
        candidate = (
            str(settings.get("executable", "") or "").strip()
            or os.environ.get("SCIENCEMONITOR_CODEX_BIN", "").strip()
            or os.environ.get("CODEX_BIN", "").strip()
        )
        if candidate:
            resolved = str(Path(candidate).expanduser()) if "/" in candidate else shutil.which(candidate)
            if resolved:
                return resolved
            if strict:
                raise RuntimeError(f"Configured Codex executable was not found: {candidate}")
            return ""
        resolved = shutil.which("codex")
        if resolved:
            return resolved
        for fallback in DEFAULT_CODEX_EXECUTABLE_CANDIDATES:
            if fallback.exists() and os.access(fallback, os.X_OK):
                return str(fallback)
        if strict:
            raise RuntimeError("codex_local provider requires the codex CLI to be installed and on PATH.")
        return ""

    def _subprocess_env(self) -> dict[str, str]:
        env = dict(os.environ)
        venv_bin = str(self.root / ".venv" / "bin")
        path_entries = [item for item in env.get("PATH", "").split(os.pathsep) if item]
        if not path_entries or path_entries[0] != venv_bin:
            env["PATH"] = os.pathsep.join([venv_bin, *[item for item in path_entries if item != venv_bin]])
        env.setdefault("VIRTUAL_ENV", str(self.root / ".venv"))
        env.setdefault("PYTHONNOUSERSITE", "1")
        return env

    def _normalize_tags(self, tags: list[str]) -> list[str]:
        return review_generated_tags(tags, root=self.root, max_tags=8, context="llm_analysis")








    def normalize_tags(self, tags: list[str]) -> list[str]:
        return self._normalize_tags(tags)

    def _manual_context_for_article(self, row: Row) -> dict:
        title = clean_title_text(str(row["title"] or ""))
        source_kind = str(row["summary_source_kind"] or "").strip() if "summary_source_kind" in row.keys() else ""
        return {
            "request_kind": "article_summary",
            "title": title or str(row["doi"] or row["fingerprint"] or "article"),
            "request_label": self._manual_request_label(
                str(row["doi"] or ""),
                str(row["fingerprint"] or ""),
                title,
            ),
            "resource_hints": {
                "title": title,
                "doi": str(row["doi"] or ""),
                "url": str(row["url"] or ""),
                "journal": str(row["source_name"] or ""),
                "published_date": str(row["published_date"] or ""),
                "authors": str(row["authors"] or "").replace("\n", ", "),
                "topic_labels": str(row["topic_labels"] or "").replace("\n", "、"),
            },
            "source_kind": source_kind,
        }

    def _manual_context_for_report(
        self,
        report_date: date,
        summaries: list[ArticleSummaryResult],
    ) -> dict:
        return {
            "request_kind": "weekly_report",
            "title": f"{report_date.isoformat()} 周报",
            "request_label": f"{report_date.isoformat()}_weekly_report",
            "resource_hints": {
                "report_date": report_date.isoformat(),
                "paper_count": str(len(summaries)),
                "paper_titles": "；".join(clean_title_text(str(item.row["title"] or "")) for item in summaries[:12]),
            },
        }

    def _manual_context_for_deep_read(self, metadata: dict[str, str], full_text: str) -> dict:
        return {
            "request_kind": "deep_read",
            "title": clean_title_text(str(metadata.get("title", "") or "")) or str(metadata.get("doi", "") or "deep_read"),
            "request_label": self._manual_request_label(
                str(metadata.get("doi", "") or ""),
                str(metadata.get("title", "") or ""),
            ),
            "resource_hints": {
                "title": str(metadata.get("title", "") or ""),
                "doi": str(metadata.get("doi", "") or ""),
                "url": str(metadata.get("url", "") or ""),
                "journal": str(metadata.get("journal", "") or ""),
                "published_date": str(metadata.get("published_date", "") or ""),
                "authors": str(metadata.get("authors", "") or ""),
            },
        }

    def _manual_request_label(self, *values: str) -> str:
        for value in values:
            clean = re.sub(r"[^0-9A-Za-z]+", "_", str(value or "").strip().lower()).strip("_")
            if clean:
                return clean[:64]
        return "request"
