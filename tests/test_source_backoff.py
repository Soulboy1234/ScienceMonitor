from datetime import datetime, timezone
from email.utils import format_datetime
from urllib.error import HTTPError
from unittest.mock import patch

import pytest

from sciencemonitor.http import HTTPClient
from sciencemonitor.source_backoff import SourcePolicy, SourceCooldown


def error(url, status, retry=None):
    return HTTPError(url, status, 'test', {'Retry-After': retry} if retry else {}, None)


@pytest.mark.parametrize('header', ['120', format_datetime(datetime.fromtimestamp(1120, timezone.utc))])
def test_rate_limit_shared_per_api_and_respects_retry_after(header):
    now = [1000.]
    policy = SourcePolicy(clock=lambda: now[0])
    url = 'https://api.semanticscholar.org/graph/v1/paper/DOI:a'
    with pytest.raises(HTTPError):
        policy.request(url, lambda: (_ for _ in ()).throw(error(url, 429, header)))
    with pytest.raises(SourceCooldown):
        policy.request(url.replace('DOI:a', 'DOI:b'), lambda: pytest.fail('cooldown must not request'))
    assert policy.request('https://open.example/paper', lambda: 'ok') == 'ok'
    now[0] = 1121
    assert policy.request(url, lambda: 'probe') == 'probe'
    assert policy.diagnostics[-1]['outcome'] == 'success'


def test_publisher_403_is_url_scoped_and_404_does_not_ban():
    policy = SourcePolicy()
    a, b = 'https://publisher.example/pdf/a', 'https://publisher.example/article/b'
    with pytest.raises(HTTPError):
        policy.request(a, lambda: (_ for _ in ()).throw(error(a, 403)))
    with pytest.raises(SourceCooldown):
        policy.request(a, lambda: pytest.fail('URL denial cached'))
    assert policy.request(b, lambda: 'article') == 'article'
    with pytest.raises(HTTPError):
        policy.request(b, lambda: (_ for _ in ()).throw(error(b, 404)))
    assert policy.request(b, lambda: 'still available') == 'still available'


def test_repeated_scope_denials_trigger_short_cooldown():
    policy = SourcePolicy()
    for i in range(3):
        url = f'https://publisher.example/pdf/{i}'
        with pytest.raises(HTTPError):
            policy.request(url, lambda: (_ for _ in ()).throw(error(url, 403)))
    with pytest.raises(SourceCooldown):
        policy.request('https://publisher.example/pdf/four', lambda: pytest.fail('scope cooldown'))
    assert policy.request('https://publisher.example/article/x', lambda: 'ok') == 'ok'


def test_transient_retry_is_bounded_and_no_sleep():
    policy = SourcePolicy()
    calls = []
    def timeout():
        calls.append(1)
        raise TimeoutError('offline')
    with pytest.raises(TimeoutError):
        policy.request('https://open.example/a', timeout)
    assert len(calls) == 2
    assert policy.diagnostics[-1]['reason_code'] == 'timeout'


def test_http_batch_skips_second_429_and_request_timeout_is_local():
    http = HTTPClient(timeout=20)
    url = 'https://api.semanticscholar.org/graph/v1/paper/a'
    with patch('sciencemonitor.http.request.urlopen', side_effect=error(url, 429, '120')) as request:
        with pytest.raises(HTTPError):
            http.get_bytes(url, timeout=1)
        with pytest.raises(SourceCooldown):
            http.get_bytes(url.rsplit('/', 1)[0]+'/b', timeout=2)
    assert request.call_count == 1
    assert http.timeout == 20


def test_other_failures_reset_consecutive_403_scope_denials():
    policy=SourcePolicy()
    for i,code in enumerate([403,403,404,403]):
        url=f'https://publisher.example/pdf/{i}'
        with pytest.raises(HTTPError):policy.request(url,lambda: (_ for _ in ()).throw(error(url,code)))
    assert policy.request('https://publisher.example/pdf/next',lambda:'ok')=='ok'
