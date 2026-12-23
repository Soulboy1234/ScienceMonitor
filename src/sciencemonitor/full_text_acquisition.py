"""Bounded public full-text discovery. Never writes the output vault or calls an LLM."""
from __future__ import annotations

import hashlib
import json
import time
from pathlib import Path
from urllib.parse import urlparse

from tempfile import NamedTemporaryFile

from .article_source_cache import load_article_source_cache, write_article_source_cache, save_json
from .source_quality import UnusableDocument, identity_matches, pdf_material, quality_issues
from .article_source_text import prepare_scientific_source_text
from .config import data_root
from .run_events import observed_operation
from .full_text_discovery import discover_locations, discovery_requests
from .http import HTTPClient
from .html_extract import extract_full_text_from_html, extract_page_metadata, extract_pdf_urls, is_scientific_html_text, is_subscription_preview

RETRY_SECONDS = 86400
REQUEST_BUDGET_SECONDS = 40
MAX_CANDIDATES = 6


def _attempt_path(root: Path, doi: str, title: str) -> Path:
    key = hashlib.sha256((doi.lower().strip() or title.lower().strip()).encode()).hexdigest()[:24]
    return data_root(root) / 'fulltext_attempts' / (key + '.json')


def _read_attempt(root: Path, doi: str, title: str) -> dict:
    try:
        value = json.loads(_attempt_path(root, doi, title).read_text())
        return value if isinstance(value, dict) else {}
    except (OSError, ValueError):
        return {}


def retry_due(root: Path, doi: str, title: str) -> bool:
    record = _read_attempt(root, doi, title)
    if record.get('status') != 'unavailable' or record.get('retry_by_service'):
        return True
    # Historical records did not distinguish unavailable from not attempted.
    return time.time() >= record.get('next_retry_at', record.get('attempted_at', 0) + 60)


def restore_backoff(root, doi, title, http):
    if root is None or not isinstance(http, HTTPClient):
        return
    record = _read_attempt(root, doi, title)
    policy = http.source_policy
    for item in record.get('requests', []):
        if item.get('retry_after') is None:
            continue
        until = item.get('retry_at') or record.get('attempted_at', 0) + item['retry_after']
        service = item.get('reason_code') == 'rate_limited' or item.get('service_cooldown')
        key = (item['host'], item['operation']) if service else item.get('url_key')
        table = policy.cooldowns if service else policy.url_denials
        with policy.lock:
            if key and until > policy.clock():
                table[key] = max(table.get(key, 0), until)


def cached_material(root: Path | None, doi: str, title: str) -> dict | None:
    cached = load_article_source_cache(root, doi=doi, title=title) if root is not None else None
    if cached and cached.get('text_extractor_version') and cached.get('scientific_text'):
        return cached
    return None


def valid_article_text(text: str, doi: str, title: str) -> bool:
    return identity_matches(text[:4000], doi, title) and not quality_issues(text)


def _public_url(url: str) -> bool:
    try:
        parsed = urlparse(url)
        return parsed.scheme in ('https', 'http') and bool(parsed.hostname) and parsed.username is None
    except ValueError:
        return False


def _read_candidate(http, url, doi, title, timeout=8, *, details=None):
    raw = http.get_bytes(url, timeout=timeout) if isinstance(http, HTTPClient) else http.get_bytes(url)
    if raw.lstrip().startswith(b'%PDF-'):
        text, provenance = pdf_material(raw, doi, title, remote=True)
        if details is not None:
            details.update(provenance)
        return text, raw, []
    html = raw.decode('utf-8', errors='replace')
    text, is_full = extract_full_text_from_html(html)
    if is_subscription_preview(text):
        raise UnusableDocument('subscription_preview')
    links = extract_pdf_urls(html, url)
    if is_full:
        identity = {}
        page_title, _ = extract_page_metadata(html, identity=identity)
        cover = identity["doi"] + "\n" + (page_title or text[:1500])
        scientific_text = prepare_scientific_source_text(text)
        if is_scientific_html_text(scientific_text) and identity_matches(cover, doi, title) and not quality_issues(scientific_text):
            return scientific_text, b'', links
    return '', b'', links


@observed_operation("full_text_search")
def _search(http, doi: str, title: str, candidates: list[str], diagnostics: list[str], restricted_hosts=()) -> dict:
    deadline = time.monotonic() + REQUEST_BUDGET_SECONDS
    queue = list(dict.fromkeys(candidates))
    lookups = discovery_requests(doi, title)
    seen, versions = set(), {}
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
                queue.extend(discover_locations(raw, provider, doi, title, versions=versions))
                diagnostics.append(provider + ': ' + ('candidate locations found' if queue else 'no open location'))
            except Exception as exc:
                diagnostics.append(f'{provider}: {type(exc).__name__} {getattr(exc, "code", "")}')
            continue
        url = queue.pop(0)
        if url in seen or not _public_url(url) or urlparse(url).hostname in restricted_hosts:
            continue
        seen.add(url)
        try:
            provenance = {'identity_verified': True}
            if url in versions:
                provenance['version_kind'] = versions[url]
            text, pdf, links = _read_candidate(http, url, doi, title, timeout, details=provenance)
            if text:
                return dict(scientific_text=text, pdf_bytes=pdf, provenance=provenance, source_url=url)
            queue[0:0] = [link for link in links if link not in seen][:2]
            diagnostics.append(f'{urlparse(url).hostname}: no validated full text')
        except Exception as exc:
            detail = str(exc) if isinstance(exc, UnusableDocument) else getattr(exc, "code", "")
            diagnostics.append(f'{urlparse(url).hostname}: {type(exc).__name__} {detail}')
    return {}


def acquire_full_text(root: Path, doi: str, title: str, http, candidates: list[str], *,
                      journal: str = '', retry: bool = False, refresh: bool = False, diagnostics: list[str] | None = None,
                      restricted_hosts=()) -> dict:
    cached = cached_material(root, doi, title)
    if cached and not refresh:
        return cached
    if not retry and not refresh and not candidates and not retry_due(root, doi, title):
        return _read_attempt(root, doi, title)
    restore_backoff(root, doi, title, http)
    started = time.monotonic()
    messages = list(diagnostics or [])
    found = _search(http, doi, title, candidates, messages, restricted_hosts)
    raw_pdf = found.pop('pdf_bytes', b'')
    if found:
        pdf_path = ''
        if raw_pdf:
            pdf_path = str(store_pdf(root, raw_pdf))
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
        if any('UnusableDocument' in m or 'no validated full text' in m for m in messages):
            reasons.append('invalid_document')
        if any('TimeoutError' in m or 'URLError' in m for m in messages):
            reasons.append('timeout')
        if any('subscription_preview' in m for m in messages):
            reasons.append('subscription_preview')
        delays = {'subscription_preview': RETRY_SECONDS, 'rate_limited': 60, 'skipped_cooldown': 60, 'access_denied': 60, 'timeout': 120,
                  'http_error': 300, 'budget_exhausted': 300, 'invalid_document': 3600, 'no_open_copy': RETRY_SECONDS}
        record['reason_code'] = next((r for r in delays if r in reasons), record['reason_code'])
        record['retry_by_service'] = {
            r['host'] + '/' + r['operation']: r.get('retry_at') or record['attempted_at'] + delays.get(r['reason_code'], 300)
            for r in record['requests'] if r.get('reason_code')}
        record['next_retry_at'] = min(record['retry_by_service'].values(),
                                      default=record['attempted_at'] + delays[record['reason_code']])
        if cached:
            messages.append('refresh_failed: kept previously verified full text')
    save_json(_attempt_path(root, doi, title), record)
    return {**record, **(found or cached or {})}


def store_pdf(root, raw):
    path = data_root(root) / 'fulltext_pdfs' / (hashlib.sha256(raw).hexdigest()[:24] + '.pdf')
    path.parent.mkdir(parents=True, exist_ok=True)
    if not path.exists() or path.read_bytes() != raw:
        with NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
            tmp.write(raw)
        Path(tmp.name).replace(path)
    return path


def can_upgrade_summary(existing, row, root, http, resolve_material, *, allow_browser=False) -> bool:
    if root is None or http is None or '信息来源/仅摘要' not in existing.tags:
        return False
    doi, title = str(row['doi'] or ''), str(row['title'] or '')
    if cached_material(root, doi, title):
        return True
    if not allow_browser and not retry_due(root, doi, title):
        return False
    material = resolve_material()
    return material is not None and bool(material.scientific_text)
