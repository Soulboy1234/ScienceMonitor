"""Bounded public full-text discovery. Never writes the output vault or calls an LLM."""
from __future__ import annotations

import hashlib
import json
import re
import time
from pathlib import Path
from urllib.parse import urlparse

import pymupdf

from .article_source_cache import load_article_source_cache, write_article_source_cache
from .article_source_text import prepare_scientific_source_text
from .config import data_root
from .run_events import observed_operation
from .full_text_discovery import discover_locations, discovery_requests
from .http import HTTPClient
from .html_extract import extract_full_text_from_html, extract_page_metadata, extract_pdf_urls, is_scientific_html_text

RETRY_SECONDS = 86400
REQUEST_BUDGET_SECONDS = 40
MAX_CANDIDATES = 6


def _attempt_path(root: Path, doi: str, title: str) -> Path:
    key = hashlib.sha256((doi.lower().strip() or title.lower().strip()).encode()).hexdigest()[:24]
    return data_root(root) / 'fulltext_attempts' / (key + '.json')


def _read_attempt(root: Path, doi: str, title: str) -> dict:
    try:
        return json.loads(_attempt_path(root, doi, title).read_text())
    except (OSError, ValueError):
        return {}


def retry_due(root: Path, doi: str, title: str) -> bool:
    record = _read_attempt(root, doi, title)
    return record.get('status') != 'unavailable' or time.time() - record.get('attempted_at', 0) >= RETRY_SECONDS


def cached_material(root: Path | None, doi: str, title: str) -> dict | None:
    if root is None:
        return None
    cached = load_article_source_cache(root, doi=doi, title=title)
    if cached and cached.get('scientific_text'):
        return cached
    return None


def valid_article_text(text: str, doi: str, title: str) -> bool:
    """Require article identity near the start and substantial scientific body."""
    head = text[:4000].lower()
    if re.search(r'\b(supporting\s+information|supplementary\s+material|supplementary\s+information)\b', head[:250]):
        return False
    tokens = set(re.findall(r'[a-z0-9]{3,}', title.lower()))
    words = set(re.findall(r'[a-z0-9]{3,}', head))
    title_match = len(tokens) >= 4 and len(tokens & words) / len(tokens) >= .8
    doi_match = bool(doi and doi.lower() in head[:4000])
    identity = title_match or (doi_match and not tokens)
    sections = sum(bool(re.search(r'\b'+word+r'\b', text.lower())) for word in ('introduction', 'methods', 'results', 'discussion', 'conclusions', 'conclusion'))
    return identity and len(text) >= 3000 and sections >= 2


def _public_url(url: str) -> bool:
    parsed = urlparse(url)
    return parsed.scheme in ('https', 'http') and bool(parsed.hostname) and not parsed.username


def _read_candidate(http, url: str, doi: str, title: str, timeout: float = 8) -> tuple[str, bytes, list[str]]:
    raw = http.get_bytes(url, timeout=timeout) if isinstance(http, HTTPClient) else http.get_bytes(url)
    if raw.lstrip().startswith(b'%PDF-'):
        with pymupdf.open(stream=raw, filetype='pdf') as doc:
            if doc.needs_pass:
                raise ValueError('encrypted PDF')
            if len(doc) > 80:
                raise ValueError('PDF exceeds 80-page acquisition limit')
            text = '\n'.join(page.get_text() for page in doc)
        if not valid_article_text(text, doi, title):
            raise ValueError('PDF identity/body validation failed (wrong paper, supplement, scan or insufficient text)')
        return prepare_scientific_source_text(text), raw, []
    html = raw.decode('utf-8', errors='replace')
    text, is_full = extract_full_text_from_html(html)
    links = extract_pdf_urls(html, url)
    if is_full:
        page_title, _ = extract_page_metadata(html)
        scientific_text = prepare_scientific_source_text(text)
        if is_scientific_html_text(scientific_text) and valid_article_text(page_title + '\n' + text, doi, title):
            return scientific_text, b'', links
    return '', b'', links


@observed_operation("full_text_search")
def _search(http, doi: str, title: str, candidates: list[str], diagnostics: list[str]) -> dict:
    deadline = time.monotonic() + REQUEST_BUDGET_SECONDS
    queue = list(dict.fromkeys(candidates))
    lookups = discovery_requests(doi, title)
    seen = set()
    while (queue or lookups) and len(seen) < MAX_CANDIDATES:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            diagnostics.append('Full text: request time budget exhausted')
            break
        timeout = min(getattr(http, "timeout", 20), 8, max(.1, remaining))
        if not queue:
            provider, api = lookups.pop(0)
            try:
                raw = http.get_text(api, timeout=timeout) if isinstance(http, HTTPClient) else http.get_text(api)
                queue.extend(discover_locations(raw, provider, doi, title))
                diagnostics.append(provider + ': ' + ('candidate locations found' if queue else 'no open location'))
            except Exception as exc:
                diagnostics.append(f'{provider}: {type(exc).__name__} {getattr(exc, "code", "")}')
            continue
        url = queue.pop(0)
        if url in seen or not _public_url(url):
            continue
        seen.add(url)
        try:
            text, pdf, links = _read_candidate(http, url, doi, title, timeout)
            if text:
                return {'scientific_text': text, 'pdf_bytes': pdf, 'source_url': url}
            queue[0:0] = [link for link in links if link not in seen][:2]
            diagnostics.append(f'{url}: no validated full text')
        except Exception as exc:
            diagnostics.append(f'{url}: {type(exc).__name__} {getattr(exc, "code", "")} {str(exc)[:160]}')
    return {}


def acquire_full_text(root: Path, doi: str, title: str, http, candidates: list[str], *,
                      journal: str = '', retry: bool = False, diagnostics: list[str] | None = None) -> dict:
    cached = cached_material(root, doi, title)
    if cached:
        return cached
    if not retry and not retry_due(root, doi, title):
        return _read_attempt(root, doi, title)
    started = time.monotonic()
    messages = list(diagnostics or [])
    found = _search(http, doi, title, candidates, messages)
    raw_pdf = found.pop('pdf_bytes', b'')
    if found:
        pdf_path = ''
        if raw_pdf:
            path = data_root(root) / 'fulltext_pdfs' / (hashlib.sha256(raw_pdf).hexdigest()[:24] + '.pdf')
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(raw_pdf)
            pdf_path = str(path)
        found.update(doi=doi, title=title, journal=journal, pdf_path=pdf_path,
                     source_kind='downloaded_pdf' if raw_pdf else 'html_full_text')
        found['cache_path'] = write_article_source_cache(root, **found, summary_packet='',
                                                       pdf_page_limit=0 if raw_pdf else None)
    record = {'doi': doi, 'title': title, 'attempted_at': time.time(), 'status': 'available' if found else 'unavailable',
              'diagnostics': messages, 'source_url': found.get('source_url', ''),
              'elapsed_ms': round((time.monotonic()-started)*1000, 2),
              'requests': list(getattr(getattr(http, 'source_policy', None), 'diagnostics', []))[getattr(http, '_paper_diagnostic_start', 0):],
              'reason_code': 'available' if found else 'budget_exhausted' if any('budget exhausted' in m for m in messages) else 'no_open_copy'}
    if not found:
        reasons = [r.get('reason_code') for r in record['requests']]
        if any('validation failed' in m or 'no validated full text' in m for m in messages):
            reasons.append('invalid_document')
        record['reason_code'] = next((reason for reason in ('rate_limited', 'skipped_cooldown', 'access_denied', 'budget_exhausted', 'invalid_document') if reason in reasons), record['reason_code'])
    path = _attempt_path(root, doi, title)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(record, ensure_ascii=False, indent=2)+'\n')
    return {**record, **found}


def can_upgrade_summary(existing, row, root, http, resolve_material) -> bool:
    if root is None or http is None or '信息来源/仅摘要' not in existing.tags:
        return False
    doi, title = str(row['doi'] or ''), str(row['title'] or '')
    if cached_material(root, doi, title):
        return True
    if not retry_due(root, doi, title):
        return False
    material = resolve_material()
    return material is not None and bool(material.scientific_text)
