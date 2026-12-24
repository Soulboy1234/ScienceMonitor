from __future__ import annotations

import hashlib
import json
import time
from tempfile import NamedTemporaryFile
from pathlib import Path
from .config import data_root
from .html_extract import HTML_TEXT_EXTRACTOR_VERSION, is_scientific_html_text
from .source_quality import UnusableDocument, pdf_material, quality_issues
from .utils import clean_abstract_text, clean_title_text

PDF_TEXT_EXTRACTOR_VERSION = "pdf_text_v3"


def article_source_cache_root(project_root: Path) -> Path:
    return data_root(project_root) / "article_source_cache"


def _text_hashes(text):
    if not isinstance(text, str) or not text:
        return set()
    normalized = "\n".join(line.strip() for line in text.splitlines() if line.strip())
    return {hashlib.sha256(value.encode()).hexdigest() for value in (text, normalized)}


def write_article_source_cache(
    project_root: Path,
    *,
    doi: str,
    title: str,
    journal: str,
    source_kind: str,
    source_url: str,
    pdf_path: str,
    scientific_text: str,
    summary_packet: str,
    pdf_page_limit: int | None = None,
    provenance: dict | None = None,
) -> str:
    cache_path = article_source_cache_root(project_root) / f"{_article_source_cache_key(doi, title)}.json"
    payload = {
        **(provenance or {}),
        "acquired_at": time.time(),
        "text_sha256": hashlib.sha256(scientific_text.encode()).hexdigest(),
        "version_kind": "preprint" if "arxiv.org/" in source_url.lower() else (provenance or {}).get("version_kind", "unspecified"),
        "doi": doi,
        "title": title,
        "journal": journal,
        "source_kind": source_kind,
        "source_url": source_url,
        "pdf_path": pdf_path,
        "scientific_text": scientific_text,
        "summary_packet": summary_packet,
    }
    if pdf_page_limit is not None:
        payload["pdf_page_limit"] = pdf_page_limit
        payload["text_extractor_version"] = PDF_TEXT_EXTRACTOR_VERSION
    if source_kind == "html_full_text":
        payload["text_extractor_version"] = HTML_TEXT_EXTRACTOR_VERSION
        payload.setdefault("extraction_quality", "passed")
        if not _valid_html(payload):
            payload["extraction_quality"] = "rejected"
    # Keep only superseded input hashes. A -> B -> A must allow reuse of A.
    previous = _read_source_record(cache_path) or {}
    bypassed = set(previous.get("superseded_source_hashes", previous.get("superseded_html_hashes", [])))
    bypassed.update(_text_hashes(previous.get("scientific_text")))
    if previous.get("source_kind") != "html_full_text" or _valid_html(previous):
        bypassed.difference_update(_text_hashes(scientific_text))
    if bypassed:
        payload["superseded_source_hashes"] = sorted(bypassed)
    if previous and {**previous, "acquired_at": payload["acquired_at"]} == payload:
        return str(cache_path)
    save_json(cache_path, payload)
    return str(cache_path)


def save_json(cache_path, payload):
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(mode="w", dir=cache_path.parent, encoding="utf-8", delete=False) as temporary:
        temp_path = Path(temporary.name)
        try:
            temporary.write(json.dumps(payload, ensure_ascii=False, indent=2) + "\n")
            temporary.close()
            temp_path.replace(cache_path)
        finally:
            temp_path.unlink(missing_ok=True)


def load_article_source_cache(project_root: Path, *, doi: str = "", title: str = "") -> dict | None:
    cache_path = article_source_cache_root(project_root) / f"{_article_source_cache_key(doi, title)}.json"
    payload = _read_source_record(cache_path)
    if not payload or payload.get("truncated") or (doi and str(payload.get("doi", "")).lower() != doi.lower()):
        return None
    if payload.get("identity_verified") is False or payload.get("extraction_quality") not in (None, "passed"):
        return None
    text = payload.get("scientific_text")
    if not isinstance(text, str) or not text.strip():
        return None
    if payload.get("text_sha256") and payload["text_sha256"] != hashlib.sha256(text.encode()).hexdigest():
        return None
    if payload.get("source_kind") == "html_full_text":
        if not _valid_html(payload):
            return None
    elif not _verify_pdf(payload):
        return None
    return {**payload, "cache_path": str(cache_path)}


def _verify_pdf(payload):
    # Older partial/unknown PDFs may be upgraded locally without a network lookup.
    path = Path(str(payload.get("pdf_path", ""))).expanduser()
    if not path.is_file() or payload.get("source_kind") not in {"provided_pdf", "local_pdf_full_text", "downloaded_pdf"}:
        return False
    old_swsc = str(payload.get("doi", "")).lower().startswith("10.1051/swsc/") and payload.get("swsc_layout") != 1
    if payload.get("text_extractor_version") == PDF_TEXT_EXTRACTOR_VERSION and not old_swsc:
        count = payload.get("page_count")
        if (type(count) is not int or count <= 0 or payload.get("pages_read") != count
                or not payload.get("pdf_sha256") or not payload.get("text_sha256")
                or payload.get("identity_verified") is not True or payload.get("extraction_quality") != "passed"
                or quality_issues(payload["scientific_text"])):
            return False
        try:
            return hashlib.sha256(path.read_bytes()).hexdigest() == payload["pdf_sha256"]
        except OSError:
            return False
    try:
        raw = path.read_bytes()
        if old_swsc and payload.get("pdf_sha256") and hashlib.sha256(raw).hexdigest() != payload["pdf_sha256"]:
            return False
        text, details = pdf_material(raw, payload.get("doi"), payload.get("title") or "",
                                     remote=payload.get("source_kind") == "downloaded_pdf")
    except (OSError, UnusableDocument):
        return False
    payload.update(details, scientific_text=text, text_extractor_version=PDF_TEXT_EXTRACTOR_VERSION,
                   text_sha256=hashlib.sha256(text.encode()).hexdigest(), summary_packet="", pdf_page_limit=0)
    return details["identity_verified"]


def obsolete_html_source(project_root: Path, doi: str, title: str, source_hash: str = "") -> bool:
    """Check legacy web inputs and superseded PDF text without updating disk records."""
    cache_path = article_source_cache_root(project_root) / f"{_article_source_cache_key(doi, title)}.json"
    payload = _read_source_record(cache_path) or {}
    if source_hash and source_hash in payload.get("superseded_source_hashes", payload.get("superseded_html_hashes", [])):
        return True
    if payload.get("source_kind") != "html_full_text":
        if source_hash and source_hash in _text_hashes(payload.get("scientific_text")):
            verified = load_article_source_cache(project_root, doi=doi, title=title)
            return not verified or source_hash not in _text_hashes(verified["scientific_text"])
        return False
    if _valid_html(payload):
        return False
    if not source_hash:
        return True
    return source_hash in _text_hashes(payload.get("scientific_text"))


def _valid_html(payload: dict) -> bool:
    text = str(payload.get("scientific_text") or "")
    return (payload.get("text_extractor_version") == HTML_TEXT_EXTRACTOR_VERSION and not payload.get("truncated")
            and payload.get("text_sha256") == hashlib.sha256(text.encode()).hexdigest()
            and payload.get("identity_verified") is True and payload.get("extraction_quality") == "passed"
            and is_scientific_html_text(text) and not quality_issues(text))


def _read_source_record(cache_path: Path) -> dict | None:
    try:
        payload = json.loads(cache_path.read_text(encoding="utf-8"))
    except (ValueError, OSError):
        return None
    return payload if isinstance(payload, dict) else None


def _article_source_cache_key(doi: str, title: str) -> str:
    identity = clean_abstract_text(doi).lower() or clean_title_text(title).lower()
    identity = f"source_v4|{identity}"
    return hashlib.sha1(identity.encode("utf-8")).hexdigest()[:24]
