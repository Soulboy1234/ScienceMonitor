"""Backward-compatible coverage metadata for generated notes; old notes remain unknown."""
import json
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
        return dict(source_status=source,analysis_coverage=coverage,analysis_manifest=str(data.get('analysis_manifest','')).split('/')[-1])
    except (ValueError,TypeError,AttributeError):
        return {}


def preserve_coverage_marker(text, metadata):
    text=MARKER.sub('',text).rstrip()
    if metadata:
        text+='\n\n<!-- sciencemonitor-analysis:'+json.dumps(metadata,ensure_ascii=False)+' -->'
    return text+'\n'


def attach_analysis_metadata(rendered, analysis, source_material, tags, body, one_sentence, recommendation):
    from pathlib import Path
    coverage = getattr(analysis, "coverage", {}) or {}
    metadata = dict(source_status="abstract" if "信息来源/仅摘要" in tags else "full_text" if source_material and source_material.scientific_text else "unknown",
                    analysis_coverage=coverage.get("analysis_coverage", "unknown"),
                    analysis_manifest=Path(coverage["manifest_path"]).name if coverage.get("manifest_path") else "")
    rendered = preserve_coverage_marker(rendered, metadata) if coverage else rendered
    fields = dict(body_hash=body_hash(body), one_sentence=one_sentence, recommendation=recommendation) if analysis else {}
    return preserve_summary_fields(rendered, fields), metadata


FIELDS=re.compile(r'<!-- sciencemonitor-summary:(\{[^\n]*\}) -->')


def body_hash(body):
    from hashlib import sha256
    return sha256(re.sub(r'\s+','',body).encode()).hexdigest()


def read_summary_fields(text, body):
    match=FIELDS.search(text)
    try:
        data=json.loads(match.group(1)) if match else {}
        return data if data.get('body_hash')==body_hash(body) and all(isinstance(data.get(k),str) for k in ('one_sentence','recommendation')) else {}
    except (ValueError,AttributeError,TypeError):
        return {}


def preserve_summary_fields(text, fields):
    text=FIELDS.sub('',text).rstrip()
    return text+('\n\n<!-- sciencemonitor-summary:'+json.dumps(fields,ensure_ascii=False)+' -->' if fields else '')+'\n'


def restore_note_metadata(repaired, original, body):
    metadata=read_coverage_marker(original)
    return preserve_summary_fields(preserve_coverage_marker(repaired,metadata),read_summary_fields(original,body)),metadata


def note_needs_reanalysis(path, root, *, doi="", title=""):
    from .analysis_capacity import reusable_analysis
    from .config import data_root
    from .article_source_cache import obsolete_html_source
    marker = read_coverage_marker(path.read_text())
    name = marker.get('analysis_manifest')
    if not name or marker.get('analysis_coverage') != 'complete':
        return False
    try:
        coverage = json.loads((data_root(root)/'analysis_manifests'/name).read_text())
    except (OSError, ValueError):
        return True
    if not isinstance(coverage, dict) or not reusable_analysis(dict(coverage=coverage)):
        return True
    source_hash = coverage.get('source_hash')
    return bool(source_hash and (doi or title) and obsolete_html_source(root, doi, title, source_hash))
