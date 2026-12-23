"""Discover open copies by DOI, or a strictly matched arXiv title."""
import json
import os
import re
from urllib.parse import quote, urlencode
from xml.etree import ElementTree


def discovery_requests(doi: str, title: str) -> list[tuple[str, str]]:
    requests = []
    if doi:
        requests.extend([
            ('OpenAlex', 'https://api.openalex.org/works/https://doi.org/' + quote(doi, safe='/')),
            ('Semantic Scholar', 'https://api.semanticscholar.org/graph/v1/paper/DOI:' + quote(doi, safe='') + '?fields=externalIds,openAccessPdf'),
        ])
        if email := os.getenv('SCIENCEMONITOR_UNPAYWALL_EMAIL', '').strip():
            requests.insert(1, ('Unpaywall', 'https://api.unpaywall.org/v2/' + quote(doi, safe='/') + '?' + urlencode({'email': email})))
    words = re.findall(r'[a-zA-Z0-9]+', title)
    if len(words) >= 5:
        query = ' AND '.join('ti:'+word for word in words if len(word) > 2)
        requests.append(('arXiv', 'https://export.arxiv.org/api/query?' + urlencode({'search_query': query, 'max_results': 3})))
    return requests


def discover_locations(raw: str, provider: str, doi: str, title: str, *, versions=None) -> list[str]:
    if provider == 'arXiv':
        return _arxiv_locations(raw, title)
    payload = json.loads(raw)
    if provider in ('OpenAlex', 'Unpaywall'):
        if str(payload.get('doi', '')).lower().removeprefix('https://doi.org/') != doi.lower():
            return []
        locations = [payload.get('best_oa_location'), *(payload.get('locations') or payload.get('oa_locations') or [])]
        urls = []
        for loc in locations:
            if not isinstance(loc, dict) or not loc.get('is_oa', True):
                continue
            url = (loc.get('pdf_url') or loc.get('url_for_pdf') or loc.get('landing_page_url')
                   or loc.get('url_for_landing_page') or loc.get('url'))
            if isinstance(url, str) and url and url not in urls:
                urls.append(url)
                if versions is not None:
                    kind = {'acceptedVersion': 'accepted_manuscript', 'publishedVersion': 'published',
                            'submittedVersion': 'preprint'}.get(loc.get('version'))
                    if kind:
                        versions[url] = kind
        return urls
    actual = str((payload.get('externalIds') or {}).get('DOI', ''))
    if actual.lower() != doi.lower():
        return []
    location = payload.get('openAccessPdf') or {}
    url = location.get('url')
    return [url] if isinstance(url, str) and url and location.get('status') != 'CLOSED' else []


def _arxiv_locations(raw: str, title: str) -> list[str]:
    wanted = set(re.findall(r'[a-z0-9]+', title.lower()))
    urls = []
    ns = {'a': 'http://www.w3.org/2005/Atom'}
    for entry in ElementTree.fromstring(raw).findall('a:entry', ns):
        actual = set(re.findall(r'[a-z0-9]+', entry.findtext('a:title', '', ns).lower()))
        if not wanted or len(wanted & actual) / len(wanted | actual) < .9:
            continue
        urls.extend(link.get('href', '') for link in entry.findall('a:link', ns)
                    if link.get('type') == 'application/pdf' or link.get('title') == 'pdf')
    return urls
