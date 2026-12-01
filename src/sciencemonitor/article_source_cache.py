from __future__ import annotations

import hashlib
import json
from tempfile import NamedTemporaryFile
from pathlib import Path
from .config import data_root
from .html_extract import HTML_TEXT_EXTRACTOR_VERSION, is_scientific_html_text
from .utils import clean_abstract_text, clean_title_text

PDF_TEXT_EXTRACTOR_VERSION = "pdf_text_v2"


def article_source_cache_root(project_root: Path) -> Path:
    path = data_root(project_root) / "article_source_cache"
    path.mkdir(parents=True, exist_ok=True)
    return path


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
) -> str:
    cache_path = article_source_cache_root(project_root) / f"{_article_source_cache_key(doi, title)}.json"
    payload = {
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
    # Preserve the identity of a legacy HTML input when valid material
    # supersedes it, so old notes can still detect the superseded input.
    previous = _read_source_record(cache_path) or {}
    bypassed = previous.get("superseded_html_hashes", [])
    if previous.get("source_kind") == "html_full_text" and not _valid_html(previous):
        old_text = previous.get("scientific_text") or ""
        normalized = "\n".join(line.strip() for line in old_text.splitlines() if line.strip())
        bypassed = sorted(set(bypassed) | {hashlib.sha256(value.encode()).hexdigest() for value in (old_text, normalized)})
    if bypassed:
        payload["superseded_html_hashes"] = bypassed
    with NamedTemporaryFile(mode="w", dir=cache_path.parent, encoding="utf-8", delete=False) as temporary:
        temp_path = Path(temporary.name)
        try:
            temporary.write(json.dumps(payload, ensure_ascii=False, indent=2) + "\n")
            temporary.close()
            temp_path.replace(cache_path)
        finally:
            temp_path.unlink(missing_ok=True)
    return str(cache_path)


def load_article_source_cache(project_root: Path, *, doi: str = "", title: str = "") -> dict | None:
    cache_path = article_source_cache_root(project_root) / f"{_article_source_cache_key(doi, title)}.json"
    payload = _read_source_record(cache_path)
    if payload and (payload.get("source_kind") != "html_full_text" or _valid_html(payload)):
        return {**payload, "cache_path": str(cache_path)}
    return None


def obsolete_html_source(project_root: Path, doi: str, title: str, source_hash: str = "") -> bool:
    cache_path = article_source_cache_root(project_root) / f"{_article_source_cache_key(doi, title)}.json"
    payload = _read_source_record(cache_path) or {}
    if source_hash and source_hash in payload.get("superseded_html_hashes", []):
        return True
    if payload.get("source_kind") != "html_full_text" or _valid_html(payload):
        return False
    if not source_hash:
        return True
    text = payload.get("scientific_text") or ""
    normalized = "\n".join(line.strip() for line in text.splitlines() if line.strip())
    return any(hashlib.sha256(value.encode()).hexdigest() == source_hash for value in (text, normalized))


def _valid_html(payload: dict) -> bool:
    return (payload.get("text_extractor_version") == HTML_TEXT_EXTRACTOR_VERSION
            and is_scientific_html_text(str(payload.get("scientific_text") or "")))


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
