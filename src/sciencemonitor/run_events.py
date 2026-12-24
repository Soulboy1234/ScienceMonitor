"""Task-scoped events, conservative operation ETA and mutually exclusive outcomes."""
from __future__ import annotations

from collections import Counter
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime, timezone
from functools import wraps
import json
from pathlib import Path
import time
from uuid import uuid4

from .config import logs_root

_ACTIVE: ContextVar = ContextVar('science_monitor_run', default=None)
RESULTS = ('reused', 'created', 'updated', 'failed')
SOURCES = ('full_text', 'abstract', 'missing', 'unknown')


class ReportStopped(BaseException):
    """Cancellation must escape ordinary source retries and model fallbacks."""


def timestamp() -> str:
    return datetime.now(timezone.utc).isoformat(timespec='seconds')


def active_run():
    return _ACTIVE.get()


class RunEvents:
    def __init__(self, root: Path, callback=None, *, total: int = 0, run_id: str | None = None, profile: str = '', options=None):
        self.root, self.callback = root, callback
        self.control = None
        self.pdf_retries = set()
        self.run_id, self.seq = run_id or uuid4().hex, 0
        self.path = logs_root(root) / 'run_events' / f'{self.run_id}.jsonl'
        self.total, self.results = total, {}
        self.options = dict(options or {})
        self.tokens, self.measured, self.unknown_usage = Counter(), 0, 0
        self.actions, self.remaining, self.source_failures = Counter(), Counter(), Counter()
        self.source_failures_by_host = {}
        self.browser_by_host, self.affected_by_host, self.manual_pdfs = {}, {}, []
        self.work, self.inflight = {}, []
        self.profile = profile
        self.samples = self._history()
        self.paper_id, self.stage = '', 'starting'
        self.last_progress_at = timestamp()

    def _history(self):
        samples = {}
        folder = self.path.parent
        for path in sorted(folder.glob('*.jsonl'), key=lambda p: p.stat().st_mtime)[-20:]:
            for line in path.read_text().splitlines():
                try:
                    e = json.loads(line)
                    if e.get('status') == 'completed' and e.get('profile', '') == self.profile and e.get('duration_ms') is not None:
                        key=e['operation']+('|'+e['input_bucket'] if e.get('input_bucket') else '')
                        samples.setdefault(key, []).append(e['duration_ms']/1000)
                except (ValueError, KeyError):
                    continue
        return {k: v[-30:] for k, v in samples.items()}

    def __enter__(self):
        self.token = _ACTIVE.set(self)
        self.emit(operation='run', status='started')
        return self

    def __exit__(self, kind, value, tb):
        try:
            self.paper_id = ''
            self.remaining.clear()
            self.work.clear()
            self.inflight.clear()
            status = "stopped" if kind is ReportStopped else "failed" if kind else "completed"
            self.emit(operation="run", status=status, reason_code=kind.__name__ if kind else "")
        finally:
            _ACTIVE.reset(self.token)

    def configure_engine(self, engine):
        settings=getattr(engine, 'config', {}).get(getattr(engine, 'provider', ''), {})
        profile=str(getattr(engine, 'provider', ''))+':'+str(settings.get('model', ''))
        if profile != self.profile:
            self.profile=profile
            self.samples=self._history()

    def plan(self, remaining: dict):
        self.remaining.update(remaining)

    def replace_work(self, scope, counts):
        for key, count in self.work.get(scope, {}).items():
            self.remaining[key] = max(0, self.remaining[key]-count)
        self.work[scope] = Counter({k:max(0,v) for k,v in counts.items()})
        self.remaining.update(self.work[scope])

    def set_work(self, operation, count):
        counts = dict(self.work.get(self.paper_id, {}))
        counts = {k:v for k,v in counts.items() if k.split('|')[0] != operation}
        counts[operation] = count
        self.replace_work(self.paper_id, counts)

    def _consume(self, key):
        generic = key.split('|')[0]
        candidate = key if self.remaining[key] > 0 else generic
        if self.remaining[candidate] <= 0:
            return
        scopes = ([self.paper_id] if generic in {'model_analysis','source_resolution','note_write'} and self.paper_id in self.work else list(self.work))
        owner = next((s for s in scopes if self.work.get(s,{}).get(candidate,0)>0), None)
        if self.work and owner is None: return
        self.remaining[candidate] -= 1
        if owner is not None: self.work[owner][candidate] -= 1

    def _samples_for(self, key):
        if '|' in key:
            return self.samples.get(key, [])
        # Unknown input size: use the envelope of this operation's actual buckets.
        return [v for k,values in self.samples.items() if k.split('|')[0] == key for v in values]

    def eta(self):
        pending = Counter({k:n for k,n in self.remaining.items() if n>0})
        if self.inflight:
            pending[self.inflight[0]] += 1  # inclusive parents already contain child time
        samples = {k:self._samples_for(k) for k in pending}
        missing = [k for k,values in samples.items() if len(values)<2]
        if not pending or missing:
            return {'remaining_seconds':None, 'confidence':'estimating',
                    'reason':'insufficient_comparable_samples' if missing else 'no_pending_work',
                    'unknown_operations':missing, 'sample_count':sum(map(len,samples.values()))}
        low = sum(min(samples[k])*n*.75 for k,n in pending.items())
        high = sum(max(samples[k])*n*1.5 for k,n in pending.items())
        return {'remaining_seconds':[round(low,1),round(high,1)],
                'confidence':'low' if min(map(len,samples.values()))<5 else 'medium',
                'sample_count':sum(map(len,samples.values()))}

    def record_usage(self, tokens):
        if self.stage == "summary_generation" and self.paper_id:
            if tokens:
                self.tokens[self.paper_id] += tokens
                self.measured += 1
            else:
                self.unknown_usage += 1

    def summary_metrics(self):
        if not (self.total or self.results or self.tokens or self.unknown_usage):
            return {}
        total, papers = sum(self.tokens.values()), len(self.tokens)
        admissions = Counter(outcome[3] for outcome in self.results.values())
        return dict(summarized_count=admissions["eligible"], review_pending_count=admissions["pending_review"],
                    quote_location_count=sum(item[5] for item in self.results.values()),
                    fallback_reuse_count=sum(item[4] for item in self.results.values()),
                    summary_token_total=total, summary_token_samples=papers, summary_request_samples=self.measured,
                    summary_usage_unknown=self.unknown_usage, summary_avg_tokens=round(total/papers) if papers else None)

    def snapshot(self):
        outcomes = Counter(v[0] for v in self.results.values())
        sources = Counter(v[1] for v in self.results.values())
        coverage = Counter(v[2] for v in self.results.values())
        return {'results': {**{k: outcomes[k] for k in RESULTS}, 'pending': max(0, self.total-len(self.results))},
                'sources': {k: sources[k] for k in SOURCES}, 'coverage': dict(coverage), 'actions': dict(self.actions), 'source_failures':dict(self.source_failures),
                'affected_by_host': {h: len(papers) for h, papers in self.affected_by_host.items()},
                'manual_pdfs': list(self.manual_pdfs), 'pdf_retries': sorted(self.pdf_retries),
                'browser_by_host': {h: dict(c) for h, c in self.browser_by_host.items()},
                'source_failures_by_host': {host: dict(counts) for host, counts in self.source_failures_by_host.items()}}

    def emit(self, **values):
        self.seq += 1
        self.stage = values.get('stage', self.stage)
        self.last_progress_at = timestamp()
        event = dict(run_id=self.run_id, event_seq=self.seq, stage=self.stage, paper_id=self.paper_id,
                     operation='progress', status='progress', started_at=timestamp(), duration_ms=None,
                     reason_code='', profile=self.profile, last_progress_at=self.last_progress_at,
                     run_stats=self.snapshot(), eta=self.eta(), run_options=dict(self.options), **self.summary_metrics())
        event.update(values)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open('a') as stream:
            stream.write(json.dumps(event, ensure_ascii=False)+'\n')
        if self.callback:
            self.callback(event)

    @contextmanager
    def operation(self, operation: str, **values):
        if self.control:
            self.control.checkpoint(finishing=operation == "report_write")
        paused = self.control.paused_seconds if self.control else 0
        start, started_at = time.monotonic(), timestamp()
        bucket = values.get('input_bucket')
        sample_key = operation+('|'+bucket if bucket else '')
        if not values.get('unplanned'): self._consume(sample_key)
        self.inflight.append(sample_key)
        self.actions[operation] += 1
        self.emit(operation=operation, status='started', started_at=started_at, **values)
        status, reason = 'completed', ''
        try:
            yield
        except BaseException as exc:
            status = "stopped" if isinstance(exc, ReportStopped) else "failed"
            reason = type(exc).__name__
            raise
        finally:
            waited = self.control.paused_seconds - paused if self.control else 0
            duration = max(0, time.monotonic()-start-waited)
            self.inflight.pop()
            if status == 'completed':
                self.samples.setdefault(sample_key, []).append(duration)
            self.emit(operation=operation, status=status, started_at=started_at,
                      duration_ms=round(duration*1000, 2), reason_code=reason, **values)

    def finish_paper(self, paper_id, result, source='unknown', coverage='unknown', *, admission='', reason='', located=False):
        if result not in RESULTS or source not in SOURCES:
            raise ValueError('Invalid paper outcome/source')
        if paper_id not in self.results and result == "reused":
            self.actions["note_reuse"] += 1
        self.replace_work(paper_id, {})
        fallback = result == 'reused' and bool(reason)
        self.results[paper_id] = (result, source, coverage, admission, fallback, located)
        self.paper_id = ''
        self.emit(operation='paper_result', status='failed' if result == 'failed' else 'completed',
                  paper_id=paper_id, paper_tokens=self.tokens.get(paper_id), result=result, source=source,
                  coverage=coverage, admission=admission, quote_located=located, reason_code=reason, fallback_reuse=fallback)


@contextmanager
def operation(name, **values):
    run = active_run()
    if run:
        with run.operation(name, **values):
            yield
    else:
        yield


def observed_operation(name):
    def decorate(fn):
        @wraps(fn)
        def wrapped(*args, **kwargs):
            values = {}
            if name == 'model_analysis' and len(args)>3 and any(word in str(args[3]) for word in ("retry", "revision", "repair")) and active_run():
                active_run().actions["model_repairs"] += 1
                values["unplanned"] = True
            if name == 'model_analysis' and len(args)>1 and isinstance(args[1], str):
                size=len(args[1])
                values.update({'input_characters':size,'input_bucket':'small' if size<4000 else 'medium' if size<20000 else 'large'})
            with operation(name, **values):
                return fn(*args, **kwargs)
        return wrapped
    return decorate


def with_run_events(fn):
    @wraps(fn)
    def wrapped(self, *args, **kwargs):
        if active_run():
            return fn(self, *args, **kwargs)
        with RunEvents(self.root, kwargs.get('progress_callback')) as run:
            run.configure_engine(getattr(self, 'analysis_engine', None))
            self.last_run_id=run.run_id
            return fn(self, *args, **kwargs)
    return wrapped


def finish_summary(row, result, summary=None, *, engine=None, reason=""):
    run = active_run()
    if not run:
        return
    tags = summary.tags if summary else []
    source = ('abstract' if '信息来源/仅摘要' in tags else 'missing' if '信息来源/仅元数据' in tags else 'unknown')
    coverage = getattr(summary, 'analysis_coverage', 'unknown') if summary else 'incomplete'
    source = getattr(summary, 'source_status', 'unknown') if source == 'unknown' and summary else source
    if summary is None:
        effective = dict(row)
        if effective.get('summary_full_text'):
            source = 'full_text'
        elif effective.get('abstract'):
            source = 'abstract'
        elif effective.get('summary_source_kind'):
            source = 'missing'
    from .summary_coverage import pending_review
    from .report_review_notes import has_quote_location
    admission = "failed" if summary is None else "pending_review" if pending_review(summary, engine) else "eligible"
    run.finish_paper(run.paper_id, result, source, coverage, admission=admission, reason=reason,
                     located=bool(summary and has_quote_location(summary,run.root)))
