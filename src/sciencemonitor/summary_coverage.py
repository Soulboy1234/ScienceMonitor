"""Backward-compatible coverage metadata for generated notes; old notes remain unknown."""
import json
from pathlib import Path
import re

MARKER=re.compile(r'<!-- sciencemonitor-analysis:(\{[^\n]*\}) -->')


def read_coverage_marker(text):
    match=MARKER.search(text)
    if not match:return {}
    try:
        data=json.loads(match.group(1))
        source=data.get('source_status','unknown')
        coverage=data.get('analysis_coverage','unknown')
        if source not in {'full_text','abstract','missing','unknown'} or coverage not in {'complete','incomplete','provider_compressed','manual_material','unknown'}:
            return {}
        status=data.get("science_status","unknown")
        if status not in ("unknown","quotes_located","needs_review","conflict"):
            status="needs_review"
        return dict(source_status=source,analysis_coverage=coverage,science_status=status,note_contract=str(data.get("note_contract") or ""),
                    model_route=str(data.get("model_route") or ""),analysis_manifest=str(data.get('analysis_manifest','')).split('/')[-1])
    except (ValueError,TypeError,AttributeError):
        return {}


def preserve_coverage_marker(text, metadata):
    text=MARKER.sub('',text).rstrip()
    if metadata:
        text+='\n\n<!-- sciencemonitor-analysis:'+json.dumps(metadata,ensure_ascii=False)+' -->'
    return text+'\n'


def attach_analysis_metadata(rendered, analysis, source_material, tags, body, one_sentence, recommendation):
    coverage = getattr(analysis, "coverage", {}) or {}
    metadata = dict(source_status="abstract" if "信息来源/仅摘要" in tags else "full_text" if source_material and source_material.scientific_text else "unknown",
                    note_contract=coverage.get("note_contract", ""), model_route=coverage.get("model_route", ""),
                    science_status=coverage.get("science_review", {}).get("status","unknown"),
                    analysis_coverage=coverage.get("analysis_coverage", "unknown"),
                    analysis_manifest=Path(coverage["manifest_path"]).name if coverage.get("manifest_path") else "")
    rendered = preserve_coverage_marker(rendered, metadata) if coverage else rendered
    fields = dict(body_hash=body_hash(body, one_sentence, recommendation) if coverage else body_hash(body), one_sentence=one_sentence, recommendation=recommendation) if analysis else {}
    if metadata["science_status"] == "quotes_located" and coverage.get("reviewed_hash") != fields.get("body_hash"):
        metadata["science_status"] = "needs_review"
        rendered = preserve_coverage_marker(rendered, metadata)
    return preserve_summary_fields(rendered, fields), metadata


FIELDS=re.compile(r'<!-- sciencemonitor-summary:(\{[^\n]*\}) -->')


def body_hash(body, one_sentence=None, recommendation=None):
    from hashlib import sha256
    if one_sentence is None and recommendation is None:
        return sha256(re.sub(r'\s+','',body).encode()).hexdigest()
    values = [re.sub(r'\s+', ' ', body).strip(), one_sentence, recommendation]
    return sha256(json.dumps(values,ensure_ascii=False).encode()).hexdigest()


def read_summary_fields(text, body):
    match=FIELDS.search(text)
    try:
        data=json.loads(match.group(1)) if match else {}
        if not all(isinstance(data.get(k), str) for k in ("one_sentence", "recommendation")):
            return {}
        expected = body_hash(body, data["one_sentence"], data["recommendation"]) if MARKER.search(text) else body_hash(body)
        return data if data.get("body_hash") == expected else {}
    except (ValueError,KeyError,AttributeError,TypeError):
        return {}


def preserve_summary_fields(text, fields):
    text=FIELDS.sub('',text).rstrip()
    return text+('\n\n<!-- sciencemonitor-summary:'+json.dumps(fields,ensure_ascii=False)+' -->' if fields else '')+'\n'


def restore_note_metadata(repaired, original, body):
    metadata=read_coverage_marker(original)
    return preserve_summary_fields(preserve_coverage_marker(repaired,metadata),read_summary_fields(original,body)),metadata


def manifest_for(root, name, doi="", fingerprint=""):
    from .config import data_root
    from .utils import canonical_doi
    if not name or not name.endswith(".json") or name != Path(name).name:
        return {}
    path = data_root(root)/"analysis_manifests"/name
    try:
        record = json.loads(path.read_text()) if not path.is_symlink() else {}
    except (OSError, ValueError):
        return {}
    identity = record.get("paper_id") if isinstance(record, dict) else None
    if not isinstance(identity, str) or not identity:
        return {}
    if doi:
        return record if canonical_doi(identity) == canonical_doi(doi) else {}
    return record if fingerprint and fingerprint == identity else {}


def article_fields_hash(payload):
    from .analysis_capacity import content_hash
    fields = ("chinese_title", "tags", "body", "supplement", "one_sentence", "recommendation", "evidence_quotes")
    return content_hash(json.dumps([payload.get(k) for k in fields], sort_keys=True, ensure_ascii=False))


def reviewed_article(record, *, brief_source=None):
    from .analysis_capacity import VERSION, reusable_analysis
    from .science_review import REVIEW_VERSION
    if not isinstance(record, dict) or record.get("version") != VERSION or record.get("analysis_kind") != "article":
        return False
    review = record.get("science_review")
    if not isinstance(review, dict) or review.get("version") != REVIEW_VERSION or review.get("status") != "quotes_located":
        return False
    brief = "brief" in review
    size, spans = record.get("source_characters"), review.get("locations")
    if not (type(size) is int and size > 0 and record.get("source_hash") and isinstance(spans, list) and 1 <= len(spans) <= (10 if brief else 6)):
        return False
    if not record.get("reviewed_hash") or not reusable_analysis(dict(coverage=record)):
        return False
    chunks = record.get("chunks", [])
    if record.get("strategy") == "direct" and chunks != []:
        return False
    starts = set()
    for span in spans:
        if not isinstance(span, dict):
            return False
        start, end, quote = span.get("start"), span.get("end"), span.get("quote")
        if not (type(start) is int and type(end) is int and 0 <= start < end <= size and start not in starts
                and isinstance(quote, str) and quote.strip() and len(quote) == end - start):
            return False
        if record.get("strategy") == "chunked" and any(
                c["evidence_status"] == "references_only" and start < c["end"] and end > c["start"] for c in chunks):
            return False
        starts.add(start)
    inventory = record.get("fact_inventory", {})
    results = record.get("result_review", {})
    if not isinstance(inventory, dict) or any(not isinstance(v, dict) or v.get("after") is None for v in inventory.values()):
        return False
    if not isinstance(results, dict) or results.get("issues"):
        return False
    if any(type(review.get(k)) is not int for k in ("selected_claims", "checked_claims", "unselected_claims")):
        return False
    if brief or brief_source is not None:
        from .scientific_brief import valid_brief
        if not brief or record.get("provider") != "ollama_api" or not valid_brief(record, brief_source):
            return False
    count = review["selected_claims"]
    return (review.get("issues") == [] and not review.get("fact_gaps") and review.get("unselected_claims") == 0
            and count >= 0 and count == review["checked_claims"]
            and record.get("provider") in ("ollama_api", "openai_api", "openrouter_api")
            and (brief or record["provider"] != "ollama_api" or review.get("relation_status") == "matched")
            and record.get("strategy") in ("direct", "chunked") and record.get("analysis_coverage") == "complete"
            and record.get("covered_characters") == size)


def reviewed_note_title(root, row, text, fields):
    """Recover a verified translation even when a user's original filename survives."""
    marker = read_coverage_marker(text)
    if (not fields or not marker.get("model_route") or not marker.get("note_contract")
            or marker.get("analysis_coverage") != "complete" or marker.get("science_status") != "quotes_located"):
        return ""
    row = dict(row)
    record = manifest_for(root, marker["analysis_manifest"], row.get("doi"), row.get("fingerprint"))
    if (record.get("model_route") != marker["model_route"] or record.get("reviewed_hash") != fields["body_hash"]
            or not reviewed_article(record) or "brief" not in record["science_review"]):
        return ""
    return record["science_review"]["title_review"]["title"]


def guard_previous_summary(engine, previous):
    """Check the snapshot before any analysis, including a forced refresh."""
    from .analysis_capacity import IncompleteAnalysis
    from .article_summary_markdown import extract_summary_body
    from .output_guard import MANUAL
    from .scientific_brief import enabled
    if not previous or not enabled(engine):
        return
    text = previous.decode().replace("\r\n", "\n")
    if FIELDS.search(text):
        body = extract_summary_body(text)
        # Older notes bind only the body. This fallback never authorizes synthesis.
        if not (read_summary_fields(text, body) or read_summary_fields(MARKER.sub("", text), body)):
            raise IncompleteAnalysis("原笔记正文已有修改，保留原笔记。")
    elif not ((manual := MANUAL.search(text)) and "\n- 「好句子」\n" in manual[0]
              and re.search(r"(?m)^- _[^\n]+_\n- [^\n]+\n- 「补充信息」$", text[:manual.start()])):
        raise IncompleteAnalysis("未确认原笔记由程序生成，保留原笔记。")


def guard_brief_replacement(engine, previous, row, analysis, metadata):
    """A failed refresh cannot demote an existing reading, even if its version is stale."""
    from .analysis_capacity import IncompleteAnalysis, content_hash
    from .article_summary_markdown import extract_summary_body
    from .scientific_brief import enabled, read_fields
    if not previous or not enabled(engine):
        return
    record = manifest_for(engine.root, metadata["analysis_manifest"], row.get("doi"), row.get("fingerprint"))
    current = dict(getattr(analysis, "coverage", {}) or {})
    current.pop("note_contract", None)
    source = str(row.get("summary_full_text") or row["abstract"] or "")
    prior = read_fields(extract_summary_body(previous.decode()))
    required = {k for k, v in prior.items() if v != "现有材料未能明确这一项。"}
    if (metadata["science_status"] != "quotes_located" or current != record or record.get("source_hash") != content_hash(source)
            or not reviewed_article(record, brief_source=source) or record["science_review"].get("repair_error")
            or not required <= record["science_review"]["fields"].keys()):
        raise IncompleteAnalysis("复读未完成或有原有栏目缺失，保留原笔记。")


def note_needs_reanalysis(path, root, *, doi="", title="", row=None, engine=None):
    from .article_source_cache import obsolete_html_source
    from .article_summary_markdown import extract_summary_body
    from .task_model import route_key
    text = path.read_text()
    marker = read_coverage_marker(text)
    status = marker.get("science_status")
    if marker.get("analysis_coverage") == "incomplete" or status in ("conflict", "needs_review"):
        return True
    if hasattr(engine, "_article_cache_key"):
        if status == "quotes_located" and (not marker.get("note_contract") or marker.get("model_route") != route_key(engine)):
            return True
        if marker.get("note_contract") and row is not None and marker["note_contract"] != engine._article_cache_key(row):
            return True
    if status != "quotes_located" and not marker.get("analysis_manifest"):
        from .scientific_brief import enabled
        from .output_guard import MANUAL
        return bool(enabled(engine) and MANUAL.search(text) and "- 「补充信息」" in text)
    record = manifest_for(root, marker.get("analysis_manifest"), doi, dict(row).get("fingerprint") if row is not None else "")
    if marker.get("analysis_coverage") != "complete" or not reviewed_article(record):
        return True
    if engine is not None and record["science_review"].get("repair_error"):
        return True
    fields = read_summary_fields(text, extract_summary_body(text))
    if record.get("model_route") != marker.get("model_route") or fields.get("body_hash") != record["reviewed_hash"]:
        return True
    return bool((doi or title) and obsolete_html_source(root, doi, title, record["source_hash"]))


def pending_review(summary, engine=None):
    from .llm import AnalysisEngine
    coverage = getattr(summary, "analysis_coverage", "unknown")
    status = getattr(summary, "science_status", "unknown")
    if (coverage, status) == ("unknown", "unknown"):
        # A manually supplied preview may lack metadata. Never dispatch it to a provider.
        return isinstance(engine, AnalysisEngine) or bool(getattr(summary, "analysis_manifest", ""))
    if (coverage, status) != ("complete", "quotes_located"):
        return True
    if not isinstance(engine, AnalysisEngine):
        return False
    if not summary.note_contract or not engine.matches_route(summary):
        return True
    row = dict(summary.row)
    record = manifest_for(engine.root, summary.analysis_manifest, row.get("doi"), row.get("fingerprint"))
    fields = read_summary_fields(summary.rendered_markdown, summary.body)
    return (not reviewed_article(record) or record["provider"] != engine.provider or record.get("model_route") != summary.model_route
            or fields.get("body_hash") != record["reviewed_hash"]
            or fields.get("one_sentence") != summary.one_sentence or fields.get("recommendation") != summary.recommendation)


def partition_summaries(items, engine):
    available, pending = [], []
    for item in items:
        (pending if pending_review(item, engine) else available).append(item)
    return available, pending
