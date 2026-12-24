"""Keep response metadata even when structured output cannot be used."""
import hashlib
import json
import time

from .analysis_capacity import envelope_size
from .config import logs_root
from .run_events import active_run, timestamp
from .token_monitor import record_api_usage, parse_codex_total_tokens
from .task_model import identity, pin


def record_response(engine, settings, prompt, schema, name, *, usage=None, metadata=None, status='success', error=''):
    metadata=metadata or {}
    known=metadata.get('usage_available', True) and bool(usage) and any(k in usage for k in ('total_tokens','input_tokens','output_tokens','prompt_tokens','completion_tokens'))
    record_api_usage(engine.root,provider=engine.provider,model=str(settings.get('model','')),raw_usage=usage,
                     request_name=name,usage_known=known,status=status,response_metadata=metadata)
    record=dict(timestamp=timestamp(),provider=engine.provider,model=settings.get('model',''),request_name=name,
                prompt_characters=len(prompt),prompt_hash=hashlib.sha256(prompt.encode()).hexdigest(),
                budget=envelope_size(settings,prompt,schema),usage=usage if known else None,usage_state='known' if known else 'unknown',
                response_metadata=metadata,status=status,error=error)
    record.update(identity(engine), reported_model=metadata.get("model") or "")
    run=active_run()
    if run: record.update(run_id=run.run_id, paper_id=run.paper_id, stage=run.stage)
    path=logs_root(engine.root)/'model_diagnostics'/'responses.jsonl'
    path.parent.mkdir(parents=True,exist_ok=True)
    with path.open('a') as stream:stream.write(json.dumps(record,ensure_ascii=False)+'\n')


def api_call(engine, provider, settings, prompt, schema, name, call):
    started=time.monotonic_ns()
    try:
        pin(engine, provider, settings=settings)
        result=call()
        if digest := getattr(result, "metadata", {}).get("model_digest"):
            engine._model_digest = digest
    except Exception as exc:
        meta={**getattr(exc,'metadata',{}),'request_duration_ns':time.monotonic_ns()-started}
        record_response(engine,settings,prompt,schema,name,usage=getattr(exc,'usage',None),metadata=meta,status='failed',error=type(exc).__name__)
        raise
    record_response(engine,settings,prompt,schema,name,usage=result.usage,metadata=getattr(result,'metadata',{}))
    return result


def record_codex_usage(stderr_path):
    if run := active_run():
        run.actions["model_requests"] += 1
        try:
            tokens = parse_codex_total_tokens(stderr_path)
        except OSError:
            tokens = None
        run.record_usage(tokens)
