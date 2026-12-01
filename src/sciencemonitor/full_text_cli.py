"""Fetch source material without generating summaries or touching the vault."""
from __future__ import annotations

from datetime import date, timedelta

from .article_fetch import resolve_summary_source_material
from .crossref import CrossrefClient
from .http import HTTPClient
from .topics import outside_monitor_scope


def add_fulltext_command(subparsers):
    parser = subparsers.add_parser('fulltext', help='Acquire/cache full text only; never write summaries or the output vault.')
    parser.add_argument('--doi', action='append', default=[], help='Target DOI, repeat for multiple papers; otherwise use date window.')
    parser.add_argument('--date', default=date.today().isoformat())
    parser.add_argument('--window-days', type=int, default=7)
    parser.add_argument('--retry', action='store_true', help='Bypass the 24-hour failed-attempt cooldown.')


def handle_fulltext(args, monitor) -> int:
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
                metadata = dict(stored) if stored is not None else crossref.lookup_work_by_doi(doi)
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
            project_root=monitor.root, retry_full_text=args.retry)
        result = {'scientific_text': material.scientific_text, 'source_kind': material.source_kind,
                  'diagnostics': material.diagnostics}
        ok = bool(result.get('scientific_text'))
        available += int(ok)
        print(f'{doi}: {result.get("source_kind", "unavailable")} | {"full text available" if ok else "full text unavailable"}', flush=True)
        if not ok:
            print('  ' + '; '.join(result.get('diagnostics', [])), flush=True)
    print(f'Full text available: {available}/{attempted}; diagnostics: data/fulltext_attempts/. No output notes were written.')
    return 0 if available == attempted else 1
