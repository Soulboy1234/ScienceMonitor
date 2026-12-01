"""Discover open copies by DOI, or a strictly matched arXiv title."""
import json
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
    words = re.findall(r'[a-zA-Z0-9]+', title)
    if len(words) >= 5:
        query = ' AND '.join('ti:'+word for word in words if len(word) > 2)
        requests.append(('arXiv', 'https://export.arxiv.org/api/query?' + urlencode({'search_query': query, 'max_results': 3})))
    return requests


def discover_locations(raw: str, provider: str, doi: str, title: str) -> list[str]:
    if provider == 'arXiv':
        return _arxiv_locations(raw, title)
    payload = json.loads(raw)
    if provider == 'OpenAlex':
        if str(payload.get('doi', '')).lower().removeprefix('https://doi.org/') != doi.lower():
            return []
        locations = [payload.get('best_oa_location'), *payload.get('locations', [])]
        return list(dict.fromkeys(str(loc.get('pdf_url') or loc.get('landing_page_url'))
            for loc in locations if isinstance(loc, dict) and loc.get('is_oa', True)
            and (loc.get('pdf_url') or loc.get('landing_page_url'))))
    actual = str((payload.get('externalIds') or {}).get('DOI', ''))
    if actual.lower() != doi.lower():
        return []
    return [str((payload.get('openAccessPdf') or {}).get('url', ''))]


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
