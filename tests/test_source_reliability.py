"""Offline checks using generated PDFs and synthetic publisher responses."""
from hashlib import sha256
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from urllib.error import HTTPError


from sciencemonitor.article_fetch import resolve_summary_source_material
from sciencemonitor.article_source_cache import load_article_source_cache
from sciencemonitor.deep_reads import _resolve_full_text
from sciencemonitor.full_text_acquisition import acquire_full_text, valid_article_text
from sciencemonitor.full_text_cli import handle_fulltext
from sciencemonitor.full_text_discovery import discover_locations, discovery_requests
from sciencemonitor.html_extract import extract_full_text_from_html, is_scientific_html_text
from tests.test_full_text_acquisition import DOI, TITLE, TEXT, HTTP, pdf_bytes
from tests.test_article_fetch import FakeCrossrefClient

OFFLINE = {'deep_read': {'search_full_text_when_pdf_missing': False, 'pdf_page_limit': 40}}
META = {'doi': DOI, 'title': TITLE}
URL = 'https://publisher.test/main.pdf'


def test_cached_all_pages_can_feed_offline_deep_read(tmp_path):
    raw = pdf_bytes()
    acquire_full_text(tmp_path, DOI, TITLE, HTTP({URL: raw}), [URL])
    result = _resolve_full_text(tmp_path, META, None, OFFLINE)
    assert result.success
    entry = load_article_source_cache(tmp_path, doi=DOI)
    assert entry['page_count'] == entry['pages_read'] == 3
    assert entry['pdf_sha256'] == sha256(raw).hexdigest()
    assert entry['page_offsets'] and not entry['truncated']
    assert entry['extraction_quality'] == 'passed'
    path = Path(entry['pdf_path'])
    path.write_bytes(pdf_bytes(TEXT.replace(DOI, '10.2345/different')))
    assert not _resolve_full_text(tmp_path, META, None, OFFLINE).success


def test_reject_identity_conflict_and_supplements(tmp_path):
    wrong = TEXT.replace(DOI, '10.1234/other')
    assert not valid_article_text(wrong, DOI, TITLE)
    for payload in (wrong, 'Supporting information\n' + TEXT):
        pdf = tmp_path / 'wrong.pdf'
        pdf.write_bytes(pdf_bytes(payload))
        assert not _resolve_full_text(tmp_path, META, pdf, OFFLINE).success
        assert not load_article_source_cache(tmp_path, doi=DOI)


def test_disallow_silent_pdf_truncation(tmp_path):
    pdf = tmp_path / 'paper.pdf'
    pdf.write_bytes(pdf_bytes())
    result = _resolve_full_text(tmp_path, META, pdf, {'deep_read': {'pdf_page_limit': 2}})
    assert not result.success and '3' in result.message
    assert not load_article_source_cache(tmp_path, doi=DOI)


def test_wrong_html_identity_is_rejected_before_abstract_and_cache(tmp_path):
    url = 'https://publisher.test/page'
    html = '<head><title>Different Solar Flare Detection Models</title><meta name="citation_abstract" content="wrong abstract"></head>'
    html += '<article><h2>Introduction</h2>' + 'Observations of the corona. '*140 + '<h2>Results</h2>good</article>'
    result = resolve_summary_source_material(**META, url=url, journal='', published_date='', authors=[],
        abstract='right', project_root=tmp_path, http=HTTP({url: html}), crossref=FakeCrossrefClient())
    assert not result.scientific_text and result.abstract == 'right'
    assert not load_article_source_cache(tmp_path, doi=DOI)


def test_script_pollution_and_navigation_after_twelfth_kilobyte():
    text = 'Introduction\n' + 'Density observational data. '*540 + '\nResults\nSolar wind'
    assert not is_scientific_html_text(text + '\nwindow.isSafari = /abc/.test(navigator.userAgent);')
    html = '<article><h2>Introduction</h2>' + 'Density observational data. '*540
    html += '<button>Zoom out</button><h2>Results</h2><p>O/N<sub>2</sub> = −1.2</p></article>'
    cleaned, full = extract_full_text_from_html(html)
    assert full and 'Zoom out' not in cleaned and 'O/N₂ = −1.2' in cleaned


def test_refresh_failure_keeps_verified_copy(tmp_path):
    previous = acquire_full_text(tmp_path, DOI, TITLE, HTTP({URL: pdf_bytes()}), [URL])
    saved = Path(previous['cache_path']).read_bytes()
    client = HTTP({})
    result = resolve_summary_source_material(**META, url=URL, journal='', published_date='', authors=[],
        abstract='', project_root=tmp_path, http=client, crossref=FakeCrossrefClient(), refresh_full_text=True)
    assert client.calls and result.scientific_text and result.diagnostics
    assert Path(previous['cache_path']).read_bytes() == saved


def test_new_candidate_not_blocked_by_previous_api_failure(tmp_path):
    api = discovery_requests(DOI, TITLE)[0][1]
    unavailable = HTTP({api: HTTPError(api,429,'slow',{'Retry-After': '60'},None)})
    acquire_full_text(tmp_path, DOI, TITLE, unavailable, [])
    http = HTTP({URL: pdf_bytes()})
    assert acquire_full_text(tmp_path, DOI, TITLE, http, [URL])['scientific_text']
    assert http.calls == [URL]


def test_unpaywall_opt_in_and_repository_doi(monkeypatch):
    monkeypatch.delenv('SCIENCEMONITOR_UNPAYWALL_EMAIL', raising=False)
    assert 'Unpaywall' not in dict(discovery_requests(DOI, TITLE))
    monkeypatch.setenv('SCIENCEMONITOR_UNPAYWALL_EMAIL', 'owner@example.test')
    assert 'Unpaywall' in dict(discovery_requests(DOI, TITLE))
    raw = json.dumps({'doi': DOI, 'oa_locations': [{'url_for_pdf': URL}]})
    assert discover_locations(raw, 'Unpaywall', DOI, TITLE) == [URL]
    assert not discover_locations(raw, 'Unpaywall', DOI+'x', TITLE)


def test_local_batch_preview_does_not_write_and_import_never_calls_network(tmp_path):
    folder = tmp_path/'pdfs'
    folder.mkdir()
    (folder/'test.pdf').write_bytes(pdf_bytes())
    storage = SimpleNamespace(get_paper_by_doi=lambda doi: META if doi == DOI else None)
    monitor = SimpleNamespace(root=tmp_path, storage=storage)
    args = SimpleNamespace(pdf_folder=str(folder), preview=True, doi=[], retry=False, refresh=False)
    with patch('sciencemonitor.http.request.urlopen', side_effect=AssertionError('must stay offline')):
        assert handle_fulltext(args, monitor) == 0
        assert not (tmp_path/'data').exists()
        args.preview = False
        assert handle_fulltext(args, monitor) == 0
        assert _resolve_full_text(tmp_path, META, None, OFFLINE).success


def test_batch_conflicting_local_copies_leave_no_cache(tmp_path):
    (tmp_path / 'v1.pdf').write_bytes(pdf_bytes())
    (tmp_path / 'v2.pdf').write_bytes(pdf_bytes(TEXT.replace('observations', 'observers')))
    args = SimpleNamespace(pdf_folder=str(tmp_path), preview=False, doi=[], retry=False, refresh=False)
    storage = SimpleNamespace(get_paper_by_doi=lambda _: META)
    assert handle_fulltext(args, SimpleNamespace(root=tmp_path, storage=storage)) == 1
    assert not load_article_source_cache(tmp_path, doi=DOI)


def test_block_wrong_doi_even_if_page_title_matches(tmp_path):
    html = f'<meta name="citation_title" content="{TITLE}"><meta content="10.1234/other" name="citation_doi">'
    html += '<article><h2>Introduction</h2>' + 'Density changes during storms. '*150 + '<h2>Results</h2>observations</article>'
    result = resolve_summary_source_material(**META, url=URL, journal='', published_date='', authors=[],
        abstract='right', project_root=tmp_path, http=HTTP({URL: html}), crossref=FakeCrossrefClient())
    assert not result.scientific_text


def test_429_retry_clock_and_url_specific_access_denial_survive_new_client(tmp_path):
    from sciencemonitor.http import HTTPClient
    from sciencemonitor.full_text_acquisition import restore_backoff
    api = discovery_requests(DOI, TITLE)[0][1]
    def fail(url, *args):
        raise HTTPError(url,429 if url == api else 403,'wait',{'Retry-After':'120'},None)
    client = HTTPClient()
    with patch.object(client, '_fetch_response_bytes', side_effect=fail):
        rec = acquire_full_text(tmp_path, DOI, TITLE, client, [URL])
    assert rec['reason_code'] == 'rate_limited'
    assert rec['next_retry_at'] - rec['attempted_at'] <= 61
    new_client = HTTPClient()
    restore_backoff(tmp_path, DOI, TITLE, new_client)
    with patch.object(new_client, '_fetch_response_bytes', return_value=(b'ok', None)) as fetch:
        for url in (URL, api):
            try:
                new_client.get_text(url)
            except RuntimeError:
                pass
        assert not fetch.called
        assert new_client.get_text('https://publisher.test/second.pdf') == 'ok'


def test_abstract_cannot_establish_body_by_mentions_of_methods_and_results():
    abstract = TITLE + '\n' + DOI + '\nAbstract\n' + 'The results follow our methods. ' * 120
    assert not valid_article_text(abstract, DOI, TITLE)


def test_preserve_section_boundaries_and_measurements():
    from sciencemonitor.article_source_text import prepare_scientific_source_text
    source = 'Abstract\nDensity changes.\n1 Introduction\nModel.\n2.1 Results\nIMF Bz = −3 nT.\n3 Summary and Conclusions\nNo decrease.'
    result = prepare_scientific_source_text(source)
    for term in ('1 Introduction', '2.1 Results', '3 Summary and Conclusions'):
        assert '\n' + term + '\n' in result
    assert 'IMF Bz = −3 nT.' in result and 'No decrease.' in result


def test_refresh_invalidates_only_superseded_source_and_preserves_identical_cache(tmp_path):
    from sciencemonitor.article_source_cache import obsolete_html_source
    first = HTTP({URL: pdf_bytes()})
    result = acquire_full_text(tmp_path, DOI, TITLE, first, [URL])
    path = Path(result["cache_path"])
    previous = path.read_bytes()
    old_hash = sha256(result["scientific_text"].encode()).hexdigest()
    acquire_full_text(tmp_path, DOI, TITLE, first, [URL], refresh=True)
    assert path.read_bytes() == previous
    other = HTTP({URL: pdf_bytes(TEXT.replace('observations', 'measurements'))})
    updated = acquire_full_text(tmp_path, DOI, TITLE, other, [URL], refresh=True)
    new_hash = sha256(updated["scientific_text"].encode()).hexdigest()
    assert old_hash != new_hash
    assert obsolete_html_source(tmp_path, DOI, TITLE, old_hash)
    assert not obsolete_html_source(tmp_path, DOI, TITLE, new_hash)
    acquire_full_text(tmp_path, DOI, TITLE, first, [URL], refresh=True)
    assert not obsolete_html_source(tmp_path, DOI, TITLE, old_hash)


def test_incomplete_cache_cannot_feed_summary(tmp_path):
    entry = acquire_full_text(tmp_path, DOI, TITLE, HTTP({URL: pdf_bytes()}), [URL])
    path = Path(entry['cache_path'])
    data = json.loads(path.read_text())
    data["pages_read"] -= 1
    path.write_text(json.dumps(data))
    assert not load_article_source_cache(tmp_path, doi=DOI)


def test_repository_version_and_cli_reuse_without_database_record(tmp_path):
    api = discovery_requests(DOI, TITLE)[0][1]
    location = {"pdf_url": URL, "is_oa": True, "version": "acceptedVersion"}
    remote = HTTP({api: json.dumps({"doi": DOI, "locations": [location]}), URL: pdf_bytes()})
    acquire_full_text(tmp_path, DOI, TITLE, remote, [])
    assert load_article_source_cache(tmp_path, doi=DOI)['version_kind'] == "accepted_manuscript"
    args = SimpleNamespace(date="2025-01-01", window_days=7, doi=[DOI], retry=False)
    storage = SimpleNamespace(get_paper_by_doi=lambda _: None, get_recent_papers=lambda *_: [])
    with patch("sciencemonitor.http.request.urlopen", side_effect=AssertionError("must stay offline")) as network:
        assert handle_fulltext(args, SimpleNamespace(root=tmp_path, storage=storage)) == 0
        network.assert_not_called()


def test_timeout_and_429_scope_survive_skipped_retry(tmp_path):
    from sciencemonitor.http import HTTPClient
    from sciencemonitor.full_text_acquisition import restore_backoff
    api = discovery_requests(DOI, TITLE)[0][1]
    def fail(url, *args):
        if url == URL:
            raise TimeoutError('offline')
        raise HTTPError(url, 429, 'wait', {'Retry-After': '120'}, None)
    for _ in range(2):
        with patch.object(HTTPClient, '_fetch_response_bytes', side_effect=fail):
            acquire_full_text(tmp_path, DOI, TITLE, HTTPClient(), [URL])
    client = HTTPClient()
    restore_backoff(tmp_path, DOI, TITLE, client)
    with patch.object(client, '_fetch_response_bytes', return_value=(b'ok', None)) as fetch:
        for url in (URL, api + '/other_doi'):
            try:
                client.get_text(url)
            except RuntimeError:
                pass
        assert not fetch.called


def test_historical_pdf_revalidation_marks_only_changed_inputs_stale(tmp_path):
    from sciencemonitor.article_source_cache import obsolete_html_source
    item = acquire_full_text(tmp_path, DOI, TITLE, HTTP({URL: pdf_bytes()}), [URL])
    path = Path(item['cache_path'])
    entry = json.loads(path.read_text())
    old_text = entry['scientific_text'].replace("observations", "observable")
    old_hash = sha256(old_text.encode()).hexdigest()
    new_hash = entry['text_sha256']
    assert old_hash != new_hash
    entry.update(text_extractor_version="pdf_text_v2", scientific_text=old_text, text_sha256=old_hash)
    path.write_text(json.dumps(entry))
    before = path.read_bytes()
    assert obsolete_html_source(tmp_path, DOI, TITLE, old_hash)
    assert not obsolete_html_source(tmp_path, DOI, TITLE, new_hash)
    assert path.read_bytes() == before


def test_split_section_numbers_and_plural_combined_headings():
    from sciencemonitor.source_quality import quality_issues
    from sciencemonitor.article_source_text import prepare_scientific_source_text
    raw = "Abstract\nA new model.\n1\nIntroduction\n" + "Density at solar minimum. " * 150
    raw += "\n2\nData and model construction\n3\nCH-Therm-2018 model results\n6\nDiscussions and summary\nA new model."
    result = prepare_scientific_source_text(raw)
    assert not quality_issues(result)
    assert "\n6 Discussions and summary\n" in result
    assert "\n2 Data and model construction\n" in result
    assert "\n3 CH-Therm-2018 model results\n" in result


def test_abstract_source_must_be_compatible_with_identity():
    from tests.test_article_fetch import FakeHTTPClient
    from sciencemonitor.article_fetch import resolve_external_abstract_material
    oa = discovery_requests(DOI,TITLE)[0][1]
    wrong = json.dumps({'doi': '10.1234/other', 'abstract_inverted_index': {'wrong': [0]}})
    result = resolve_external_abstract_material(**META, http=FakeHTTPClient({oa: wrong}))
    assert not result.abstract and any('identity_mismatch' in error for error in result.diagnostics)
    item = resolve_summary_source_material(doi='', title=TITLE, url='', journal='', abstract='known',
        authors=[], published_date='', http=HTTP({}),
        crossref=FakeCrossrefClient(by_title={'title':'Study of other planets', 'doi':'10.1234/other', 'abstract':'wrong abstract'}))
    assert item.abstract == 'known' and not item.doi


def test_explicit_pdf_path_is_not_a_public_source_url(tmp_path):
    pdf = tmp_path / 'paper.pdf'
    pdf.write_bytes(pdf_bytes())
    result = _resolve_full_text(tmp_path, META, pdf, OFFLINE)
    assert result.success and str(tmp_path) not in result.source_url
    assert str(tmp_path) not in load_article_source_cache(tmp_path, doi=DOI)['source_url']


def test_subscription_page_with_reference_material_never_becomes_fulltext(tmp_path):
    page = 'https://publisher.test/article'
    html = f'<meta name="citation_title" content="{TITLE}"><meta name="citation_pdf_url" content="{URL}">'
    html += '<meta name="citation_abstract" content="Verified abstract"><article><h2>Abstract</h2>'
    html += '<p>This is a preview of subscription content, <a>log in via an institution</a></p>'
    html += '<h2>Access this article</h2><h2>References</h2><h3>Results</h3>' + 'Data availability. '*200
    html += '<h3>Introduction</h3></article>'
    assert not extract_full_text_from_html(html)[1]
    client = HTTP({page:html})
    resolver = FakeCrossrefClient(by_doi={**META, 'pdf_urls':[URL]})
    result = resolve_summary_source_material(**META, url=page, journal='', published_date='', authors=[],
        abstract='', http=client, crossref=resolver, project_root=tmp_path)
    assert result.abstract_only and not result.scientific_text and result.abstract == 'Verified abstract'
    assert URL not in client.calls
    assert any('subscription_preview' in d for d in result.diagnostics)
    attempt = json.loads(next((tmp_path/'data/fulltext_attempts').glob('*.json')).read_text())
    assert attempt['reason_code']=='subscription_preview'
    # Independent public repositories are still available.
    api = discovery_requests(DOI,TITLE)[0][1]
    repo = 'https://repository.test/copy.pdf'
    client = HTTP({page:html, api:json.dumps({'doi':DOI,'locations':[{'pdf_url':repo}]}),repo:pdf_bytes()})
    result = resolve_summary_source_material(**META, url=page, journal='', published_date='', authors=[],
        abstract='', http=client, crossref=resolver, project_root=tmp_path, retry_full_text=True)
    assert result.scientific_text and URL not in client.calls and repo in client.calls


def test_html_preserves_scientific_scripts_and_rejects_legacy_flattening(tmp_path):
    from sciencemonitor.article_source_cache import obsolete_html_source, write_article_source_cache
    from sciencemonitor.html_extract import extract_page_metadata
    value = ('At 10<sup>−1</sup> with ∼10<sup>25</sup>–10<sup>26</sup> s<sup>−1</sup>, '
             'O<sup>+</sup> and O/N<sub>2</sub>, IMF B<sub><em>z</em></sub>.')
    html = f'<article><section class="abstract"><p>{value}</p></section><h2>Introduction</h2>'
    html += 'Data recorded at solar maximum. ' * 120 + '<h2>Results</h2>'
    html += '<p>O<script type="math/tex">{}_{2}^{+}</script>, <script type="math/tex; mode=display">10^{-12}</script></p>'
    html += '<script type="math/tex">window.bad = 42;</script><script>window.bad = 24;</script>'
    html += '<p><math><msup><mn>10</mn><mrow><mo>−</mo><mn>3</mn></mrow></msup></math></p></article>'
    text, full = extract_full_text_from_html(html)
    assert full and 'window.bad' not in text
    assert '10⁻¹' in text and '∼10²⁵–10²⁶ s⁻¹' in text
    assert 'O⁺' in text and 'O/N₂' in text and 'B_{z}' in text
    assert 'O₂⁺' in text and '10⁻¹²' in text and '10⁻³' in text
    _, abstract = extract_page_metadata(html)
    assert '10²⁵–10²⁶ s⁻¹' in abstract
    path = Path(write_article_source_cache(tmp_path, **META, journal='', source_kind='html_full_text',
        source_url='https://publisher.test', pdf_path='', scientific_text=text, summary_packet='', provenance={'identity_verified':True}))
    payload = json.loads(path.read_text())
    assert load_article_source_cache(tmp_path, doi=DOI)
    payload.update(text_extractor_version='html_text_v2')
    path.write_text(json.dumps(payload))
    assert not load_article_source_cache(tmp_path, doi=DOI)
    assert obsolete_html_source(tmp_path, DOI, TITLE, payload['text_sha256'])


def test_rendered_html_abstract_preferred_when_metadata_lost_scientific_notation(tmp_path):
    html = f'<meta name="citation_title" content="{TITLE}"><article><h2>Abstract</h2>'
    html += '<p>O<sup>+</sup> escape reaches 10<sup>25</sup> s<sup>−1</sup> during the observed event, as estimated with a numerical model.</p>'
    html += '<button>Download</button><p>Previous article in issue</p><h2>Introduction</h2>'
    html += 'Density response to storms. ' * 140 + '<h2>Results</h2><p>Observation.</p></article>'
    for client in (HTTP({URL:html}), HTTP({})):
        result = resolve_summary_source_material(**META, url=URL, journal='', published_date='', authors=[],
            abstract='The estimate reads 1025 s−1.', project_root=tmp_path, http=client, crossref=FakeCrossrefClient())
        assert '10²⁵ s⁻¹' in result.summary_text and '10²⁵ s⁻¹' in result.abstract
        assert 'Previous article in issue' not in result.scientific_text


def test_plural_supplement_and_unrelated_title_mentions_are_not_articles(tmp_path):
    for label in ("Supplementary Materials for", "Supplement to", "Supplemental material for"):
        assert not valid_article_text(label + "\n" + TEXT, DOI, TITLE)
        result = acquire_full_text(tmp_path, DOI, TITLE, HTTP({URL:pdf_bytes(label + "\n" + TEXT)}), [URL])
        assert not result.get('scientific_text')
    body = TEXT.split('Abstract\n')[1]
    for prefix in (TITLE.replace('major', 'minor') + '\nAbstract\n',
                   'Effects of magnetic reconnection\nAbstract\nPrior studies examined ' + TITLE):
        raw = pdf_bytes(prefix + '\n' + body)
        assert not acquire_full_text(tmp_path, DOI, TITLE, HTTP({URL:raw}), [URL]).get('scientific_text')
    assert not load_article_source_cache(tmp_path, doi=DOI)
    assert valid_article_text(TEXT.replace(DOI,'').replace('during major', 'during\nmajor'), DOI, TITLE)


def test_v3_incomplete_or_negative_provenance_must_not_be_reused(tmp_path):
    result = acquire_full_text(tmp_path, DOI, TITLE, HTTP({URL:pdf_bytes()}), [URL])
    path = Path(result['cache_path'])
    original = json.loads(path.read_text())
    for key in ('pdf_sha256','text_sha256','extraction_quality','identity_verified','page_count','pages_read'):
        item = dict(original)
        del item[key]
        path.write_text(json.dumps(item))
        assert not load_article_source_cache(tmp_path, doi=DOI), key
    for changes in (dict(pdf_path=''),dict(extraction_quality='rejected'),dict(identity_verified=False),
                    dict(scientific_text='Only a short abstract',text_sha256=sha256(b'Only a short abstract').hexdigest())):
        path.write_text(json.dumps({**original,**changes}))
        assert not load_article_source_cache(tmp_path, doi=DOI), changes
    path.write_text(json.dumps(original))
    assert load_article_source_cache(tmp_path, doi=DOI)
    Path(original['pdf_path']).unlink()
    assert not load_article_source_cache(tmp_path, doi=DOI)


def test_legacy_pdf_must_be_recovered_from_original_and_not_just_claimed_metadata(tmp_path):
    result = acquire_full_text(tmp_path, DOI, TITLE, HTTP({URL:pdf_bytes()}), [URL])
    path = Path(result['cache_path'])
    original = json.loads(path.read_text())
    item = dict(doi=DOI,title=TITLE,scientific_text='old partial',source_kind='downloaded_pdf',pdf_page_limit=0,
                pdf_path=original['pdf_path'],text_extractor_version='pdf_text_v2')
    path.write_text(json.dumps(item))
    assert load_article_source_cache(tmp_path,doi=DOI)['scientific_text']==original['scientific_text']
    Path(original['pdf_path']).write_bytes(pdf_bytes('Supplementary Materials for\n'+TEXT))
    assert not load_article_source_cache(tmp_path,doi=DOI)


def test_preprint_title_typography_abbreviations_and_prepositions_are_constrained():
    from sciencemonitor.source_quality import identity_matches
    variants = [
        ('Radio detection to monitor large flares', 'Radio detection for monitoring large flares', False),
        ('Analysis of CME trajectories', 'Analysis of coronal mass ejection trajectories', True),
        ('Analysis of magnetic field observations', 'Analysis of low magnetic field observations', False),
        ('Solar flare detection to operational monitoring M5+ class active regions',
         'Solar flare detection for operational monitoring of M5+ class active regions', True),
        ('Detection of HI absorption', 'Detection of H I absorption', True),
    ]
    for cover,title,expected in variants:
        assert identity_matches(cover + '\nAbstract\nOther data.', DOI, title) is expected


def test_citation_inside_abstract_does_not_identify_wrong_paper():
    wrong = "A different study\nAbstract\nPrior work: " + TEXT
    assert not valid_article_text(wrong, DOI, TITLE)


def test_modern_html_record_missing_hash_or_verification_is_not_reusable(tmp_path):
    from sciencemonitor.article_source_cache import write_article_source_cache
    path = Path(write_article_source_cache(tmp_path, **META, journal='', source_kind='html_full_text',
        source_url=URL, pdf_path='', scientific_text=TEXT, summary_packet='', provenance={'identity_verified':True}))
    original = json.loads(path.read_text())
    assert load_article_source_cache(tmp_path,doi=DOI)
    for key in ('text_sha256','identity_verified','extraction_quality'):
        item = dict(original)
        del item[key]
        path.write_text(json.dumps(item))
        assert not load_article_source_cache(tmp_path,doi=DOI), key


def test_batch_scan_queue_is_preview_safe_and_idempotent(tmp_path):
    import pymupdf
    with pymupdf.open() as doc:
        doc.new_page()
        raw = doc.tobytes()
    pdf = tmp_path/'scan.pdf'
    pdf.write_bytes(raw)
    args = SimpleNamespace(pdf_folder=str(tmp_path),preview=True,doi=[],retry=False,refresh=False)
    monitor = SimpleNamespace(root=tmp_path,storage=SimpleNamespace())
    assert handle_fulltext(args,monitor)==1
    assert not (tmp_path/'data').exists()
    args.preview=False
    assert handle_fulltext(args,monitor)==1
    digest=sha256(raw).hexdigest()
    path=tmp_path/'data/fulltext_scan_queue'/f'{digest}.json'
    item=json.loads(path.read_text())
    assert item['pdf_sha256']==digest and item['page_count']==1 and item['status']=='pending_review'
    assert 'scientific_text' not in item
    stamp=path.stat().st_mtime_ns
    assert handle_fulltext(args,monitor)==1
    assert path.stat().st_mtime_ns==stamp and pdf.read_bytes()==raw
    assert list((tmp_path/'data').rglob('*.pdf'))==[]


def test_import_existing_cached_pdf_conflict_is_not_overwritten(tmp_path):
    raw=pdf_bytes()
    original=acquire_full_text(tmp_path, DOI,TITLE,HTTP({URL:raw}),[URL])
    path=Path(original['cache_path'])
    before=path.read_bytes()
    pdf=tmp_path/'preprint.pdf'
    pdf.write_bytes(pdf_bytes(TEXT.replace('observations','estimates')))
    args=SimpleNamespace(pdf_folder=str(tmp_path),preview=True,doi=[],retry=False,refresh=False)
    monitor=SimpleNamespace(root=tmp_path,storage=SimpleNamespace(get_paper_by_doi=lambda _:META))
    for preview in (True,False):
        args.preview=preview
        assert handle_fulltext(args,monitor)==1
        assert path.read_bytes()==before
    pdf.write_bytes(raw)
    assert handle_fulltext(args,monitor)==0 and path.read_bytes()==before


def test_import_version_requires_explicit_cover_evidence(tmp_path):
    args=SimpleNamespace(pdf_folder=str(tmp_path),preview=False,doi=[],retry=False,refresh=False)
    for marker,kind in (('Preprint submitted to Example Journal','preprint'),('Accepted manuscript','accepted_manuscript'),
                        ('Version of record','published'),('','unspecified')):
        root=tmp_path/kind
        root.mkdir()
        args.pdf_folder=str(root)
        (root/'preprint.pdf').write_bytes(pdf_bytes(marker+'\n'+TEXT))
        monitor=SimpleNamespace(root=root,storage=SimpleNamespace(get_paper_by_doi=lambda _:META))
        assert handle_fulltext(args,monitor)==0
        assert load_article_source_cache(root,doi=DOI)['version_kind']==kind
