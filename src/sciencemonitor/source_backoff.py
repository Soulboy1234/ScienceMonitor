"""Batch-local source circuit breaker. No sleeps and no model API policy changes."""
from __future__ import annotations

from collections import Counter

from hashlib import sha256
from email.utils import parsedate_to_datetime
from threading import Lock
import time
from urllib.error import HTTPError
from urllib.parse import urlsplit

from .run_events import active_run


class SourceCooldown(RuntimeError):
    def __init__(self, url, remaining):
        self.retry_after = max(0., remaining)
        super().__init__(f'skipped_cooldown: {urlsplit(url).hostname}; retry after {self.retry_after:.0f}s')


def retry_after_seconds(value, now):
    try:
        return max(0., float(value))
    except (ValueError, TypeError):
        try:
            return max(0., parsedate_to_datetime(value).timestamp()-now)
        except (ValueError, TypeError, OverflowError):
            return None


def url_key(url):
    return sha256(url.encode()).hexdigest()[:24]


def service_key(url):
    parts = urlsplit(url)
    # APIs share quotas across DOI/query paths; publisher HTML and PDFs remain separate.
    host = (parts.hostname or '').lower()
    scope = 'api' if host.startswith(('api.', 'export.')) else parts.path.strip('/').split('/')[0]
    return host, scope


class SourcePolicy:
    def __init__(self, clock=time.time):
        self.clock, self.lock = clock, Lock()
        self.cooldowns, self.url_denials, self.failures, self.probes = {}, {}, {}, set()
        self.diagnostics = []

    def _before(self, url):
        key, now = service_key(url), self.clock()
        with self.lock:
            until = max(self.cooldowns.get(key, 0), self.url_denials.get(url_key(url), 0))
            if until > now or key in self.probes:
                raise SourceCooldown(url, max(1., until-now))
            if key in self.cooldowns:
                self.probes.add(key)
        return key, key in self.probes

    def request(self, url, fetch):
        for attempt in range(2):
            start = time.monotonic()
            status, reason, outcome, retry = None, '', 'failed', None
            key = service_key(url)
            held_probe = False
            try:
                key, held_probe = self._before(url)
                result = fetch()
                status, outcome = 200, 'success'
                with self.lock:
                    self.cooldowns.pop(key, None)
                    self.failures = {k:v for k,v in self.failures.items() if k[0] != key}
                return result
            except SourceCooldown as exc:
                reason, retry, outcome = 'skipped_cooldown', exc.retry_after, 'skipped'
                raise
            except Exception as exc:
                status = exc.code if isinstance(exc, HTTPError) else None
                reason = {429: 'rate_limited', 403: 'access_denied', 404: 'no_open_copy'}.get(status, 'timeout' if isinstance(exc, TimeoutError) else 'http_error')
                now = self.clock()
                with self.lock:
                    counter_key = (key, status)
                    if status != 403:
                        self.failures.pop((key, 403), None)
                    count, last = self.failures.get(counter_key, (0, 0))
                    count = count+1 if now-last < 300 else 1
                    self.failures[counter_key] = count, now
                    if status == 429:
                        explicit = retry_after_seconds(exc.headers.get('Retry-After'), now) if exc.headers else None
                        retry = explicit if explicit is not None else min(300, 15*2**min(count-1, 5))
                        self.cooldowns[key] = now+retry
                    elif status == 403:
                        retry = 60
                        self.url_denials[url_key(url)] = now+retry
                        if count >= 3:
                            self.cooldowns[key] = now+60
                if attempt == 0 and (isinstance(exc, TimeoutError) or (status is not None and status >= 500)):
                    continue
                if reason in ('timeout', 'http_error'):
                    retry = 120 if reason == 'timeout' else 300
                raise
            finally:
                if held_probe:
                    with self.lock:
                        self.probes.discard(key)
                record = dict(provider=key[0], host=key[0], operation=key[1], http_status=status,
                              reason_code=reason, elapsed_ms=round((time.monotonic()-start)*1000, 2),
                              retry_after=retry, outcome=outcome, url_key=url_key(url),
                              service_cooldown=key in self.cooldowns,
                              retry_at=self.clock()+retry if retry is not None else None)
                self.diagnostics.append(record)
                run = active_run()
                if run:
                    if reason:
                        run.source_failures[reason] += 1
                        if run.paper_id:
                            run.affected_by_host.setdefault(key[0], set()).add(run.paper_id)
                        run.source_failures_by_host.setdefault(key[0], Counter())[reason] += 1
                    if outcome != 'skipped':
                        run.actions['source_requests'] += 1
                    run.emit(operation='source_request', status=outcome, reason_code=reason, source_diagnostic=record)


def policy_for_client():
    run = active_run()
    if run:
        if not hasattr(run, 'source_policy'):
            run.source_policy = SourcePolicy()
        return run.source_policy
    return SourcePolicy()
