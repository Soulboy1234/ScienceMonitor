"""Fetch source material without generating summaries or touching the vault."""
from __future__ import annotations

from hashlib import sha256
from datetime import date, timedelta
from pathlib import Path
import re

import pymupdf

from .article_fetch import resolve_summary_source_material
from .article_source_cache import (load_article_source_cache, write_article_source_cache, save_json,
                                   article_source_cache_root, _article_source_cache_key, _read_source_record)
from .config import data_root
from .full_text_acquisition import store_pdf
from .source_quality import cover_doi, pdf_material
from .crossref import CrossrefClient
from .http import HTTPClient
from .topics import outside_monitor_scope


def add_fulltext_command(subparsers):
    parser = subparsers.add_parser('fulltext', help='Acquire/cache full text only; never write summaries or the output vault.')
    parser.add_argument('--doi', action='append', default=[], help='Target DOI, repeat for multiple papers; otherwise use date window.')
    parser.add_argument('--date', default=date.today().isoformat())
    parser.add_argument('--window-days', type=int, default=7)
    parser.add_argument('--retry', action='store_true', help='Retry failed source search, respecting service rate limits.')
    parser.add_argument('--refresh', action='store_true', help='Request a new copy, preserving a verified cache on failure.')
    parser.add_argument('--pdf-folder', help='Match local PDFs against the local database without network access.')
    parser.add_argument('--preview', action='store_true', help='Check --pdf-folder without saving any source.')


def _record_scan(root, path, raw, pages, reason):
    digest = sha256(raw).hexdigest()
    entry = data_root(root) / 'fulltext_scan_queue' / (digest + '.json')
    if not entry.exists():
        save_json(entry, dict(filename=path.name, pdf_sha256=digest, page_count=pages,
                              status='pending_review', reason=reason))


def _cover_version(cover):
    front = re.split(r'(?im)^\s*(?:abstract|introduction)\b', cover[:1000], maxsplit=1)[0]
    markers = {
        'preprint': r'arxiv:\s*\d{4}\.\d{4,5}|preprint(?:\s+(?:submitted|version|posted)\b|\s*$)',
        'accepted_manuscript': r'(?:author[’\x27]s?\s+)?accepted manuscript\b',
        'published': r'version of record\b',
    }
    kinds = [kind for kind, marker in markers.items() if re.search(r'(?im)^\s*(?:'+marker+')', front)]
    return kinds[0] if len(kinds)==1 else 'unspecified'


def _same_cached_pdf(root, doi, digest):
    file = article_source_cache_root(root) / (_article_source_cache_key(doi,'') + '.json')
    if not file.exists():
        return False
    stored = _read_source_record(file)
    if stored and stored.get('source_kind') == 'html_full_text':
        return False
    cached = load_article_source_cache(root,doi=doi)
    if not cached or cached.get('pdf_sha256') != digest:
        raise ValueError('cached_pdf_version_requires_review')
    return True


def _import_pdfs(args, monitor):
    if args.doi or args.retry or args.refresh:
        raise RuntimeError('--pdf-folder cannot be combined with --doi, --retry or --refresh')
    folder = Path(args.pdf_folder).expanduser()
    if not folder.is_dir():
        raise RuntimeError('--pdf-folder must be a directory')
    files = sorted(p for p in folder.iterdir() if p.suffix.lower() == '.pdf' and p.is_file() and not p.is_symlink())
    matched, conflicts = {}, set()
    failures = 0
    for path in files:
        try:
            raw = path.read_bytes()
            with pymupdf.open(stream=raw, filetype='pdf') as doc:
                pages = len(doc)
                cover = doc[0].get_text()
                if not cover.strip():
                    raise ValueError('scan_or_empty')
                doi = cover_doi(cover)
                title = (doc.metadata.get('title') or '').strip()
            row = monitor.storage.get_paper_by_doi(doi) if doi else None
            if not row and not doi and title:
                row = monitor.storage.search_paper_by_title(title)
            if not row:
                raise ValueError('identity_not_in_database')
            item = dict(row)
            doi = (item.get('doi') or '').lower()
            if not doi:
                raise ValueError('missing_doi')
            text, info = pdf_material(raw, doi, item['title'])
            info['version_kind'] = _cover_version(cover)
            _same_cached_pdf(monitor.root,doi,info['pdf_sha256'])
            if doi in matched and matched[doi][-1]['pdf_sha256'] != info['pdf_sha256']:
                conflicts.add(doi)
                raise ValueError('multiple_versions_require_review')
            print(f"{path.name} | {doi} | {info['pages_read']} pages | {info['extractor']} | {info['version_kind']} | {info['pdf_sha256'][:12]}")
            matched[doi] = path, item, text, info
        except (ValueError, OSError, RuntimeError, IndexError) as exc:
            failures += 1
            if not args.preview and str(exc) in {'scan_or_empty', 'empty_page_needs_review'}:
                _record_scan(monitor.root, path, raw, pages, str(exc))
            print(f'{path.name} | review required | {exc}')
    for doi in conflicts:
        matched.pop(doi)
    if not args.preview:
        for doi, (path, item, text, info) in matched.items():
            raw = path.read_bytes()
            if sha256(raw).hexdigest() != info['pdf_sha256']:
                raise RuntimeError(f'{path.name} changed during processing, please retry')
            if _same_cached_pdf(monitor.root,doi,info['pdf_sha256']):
                continue
            pdf = store_pdf(monitor.root, raw)
            write_article_source_cache(monitor.root, doi=doi, title=item['title'], journal=item.get('source_name',''),
                source_kind='local_pdf_full_text', source_url='', pdf_path=str(pdf), scientific_text=text,
                summary_packet='', pdf_page_limit=0, provenance=info)
    print(f"{'Preview' if args.preview else 'Imported'}: {len(matched)} unique articles, {failures} unresolved, {len(files)} files.")
    return int(bool(failures) or not files)


def handle_fulltext(args, monitor) -> int:
    if getattr(args, 'pdf_folder', None):
        return _import_pdfs(args, monitor)
    if getattr(args, 'preview', False):
        raise RuntimeError('--preview requires --pdf-folder')
    http = HTTPClient(timeout=12)
    crossref = CrossrefClient(http)
    day = date.fromisoformat(args.date)
    if args.window_days < 1:
        raise RuntimeError('--window-days must be positive')
    rows = [dict(row) for row in monitor.storage.get_recent_papers(day - timedelta(days=args.window_days-1), day)]
    missing_metadata = 0
    if args.doi:
        rows = []
        for value in dict.fromkeys(args.doi):
            doi = value.strip().removeprefix('https://doi.org/')
            try:
                stored = monitor.storage.get_paper_by_doi(doi)
                metadata = dict(stored) if stored is not None else load_article_source_cache(monitor.root, doi=doi)
                if not metadata:
                    metadata = crossref.lookup_work_by_doi(doi)
            except Exception:
                metadata = None
            if not metadata:
                print(f'{doi}: metadata unavailable; cannot validate article identity')
                missing_metadata += 1
                continue
            rows.append({**metadata, 'doi': doi})
    available = 0
    attempted = missing_metadata
    for row in rows:
        doi, title = row.get('doi', ''), row.get('title', '')
        if not args.doi and outside_monitor_scope(title, row.get('abstract', '')):
            continue
        attempted += 1
        material = resolve_summary_source_material(doi=doi, title=title, url=row.get('url', ''),
            journal=row.get('journal', row.get('source_name', '')), abstract=row.get('abstract', ''),
            authors=[], published_date=str(row.get('published_date', '')), http=http, crossref=crossref,
            project_root=monitor.root, retry_full_text=args.retry, refresh_full_text=getattr(args, "refresh", False))
        result = {'scientific_text': material.scientific_text, 'source_kind': material.source_kind,
                  'diagnostics': material.diagnostics}
        ok = bool(result.get('scientific_text'))
        available += int(ok)
        print(f'{doi}: {result.get("source_kind", "unavailable")} | {"full text available" if ok else "full text unavailable"}', flush=True)
        if not ok or any('refresh_failed' in d for d in material.diagnostics):
            print('  ' + '; '.join(result.get('diagnostics', [])), flush=True)
    print(f'Full text available: {available}/{attempted}; diagnostics: data/fulltext_attempts/. No output notes were written.')
    return 0 if available == attempted else 1
