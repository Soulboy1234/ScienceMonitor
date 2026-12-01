"""Per-engine Ollama residency for a report or summary batch."""
from __future__ import annotations

from contextlib import contextmanager
from functools import wraps
import json
import logging
from urllib import request

from .llm_api_support import resolve_base_url
from .utils import int_value


@contextmanager
def ollama_batch(engine):
    settings = engine.config.get("ollama_api", {})
    enabled = engine.provider == "ollama_api" and settings.get("keep_alive") in (0, "0") and settings.get("batch_keep_alive", "5m") not in (0, "0", "")
    if not enabled:
        yield
        return
    depth = getattr(engine, "_ollama_batch_depth", 0)
    engine._ollama_batch_depth = depth + 1
    if depth == 0:
        engine._ollama_batch_used = False
    try:
        yield
    finally:
        engine._ollama_batch_depth = depth
        if depth == 0 and engine._ollama_batch_used and settings.get("keep_alive") in (0, "0"):
            try:
                release_model(settings)
            except Exception as exc:
                # The finite batch TTL still expires; cleanup must not hide the task result.
                logging.getLogger(__name__).warning("Ollama batch model release failed: %s", exc)


def release_model(settings: dict) -> None:
    url = resolve_base_url(settings, default_url="http://127.0.0.1:11434/api/chat", provider_name="ollama_api")
    payload = {"model": settings.get("model", "gemma4:26b"), "messages": [], "stream": False, "keep_alive": 0}
    req = request.Request(url, data=json.dumps(payload).encode(), headers={"Content-Type": "application/json"}, method="POST")
    with request.urlopen(req, timeout=10) as response:
        response.read()


def with_analysis_batch(method):
    @wraps(method)
    def wrapped(self, *args, **kwargs):
        with ollama_batch(self.analysis_engine):
            return method(self, *args, **kwargs)
    return wrapped


def ollama_request_settings(engine, name: str) -> dict:
    settings = dict(engine.config.get("ollama_api", {}) or {})
    settings["think"] = False
    if getattr(engine, "_ollama_batch_depth", 0):
        settings["keep_alive"] = settings.get("batch_keep_alive", "5m")
    if str(name or "").startswith("deep_read"):
        deep_predict = max(0, int_value(settings.get("deep_read_num_predict")))
        if deep_predict > 0:
            settings["num_predict"] = deep_predict
        if str(settings.get("keep_alive")).strip() == "0":
            settings["keep_alive"] = str(settings.get("deep_read_stage_keep_alive", "1m") or "1m")
    return settings
