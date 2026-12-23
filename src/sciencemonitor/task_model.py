"""Immutable, secret-free routing identity shared by every stage of an analysis."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from uuid import uuid4

from .local_ollama import installed_digest, validate_local_analysis
from .project_config_markdown import parse_project_config_json_blocks

DEFAULT_ANALYSIS_CONFIG = json.loads((Path(__file__).resolve().parents[2] / "config/defaults/analysis.json").read_text())


def snapshot(config, provider=None):
    provider = provider or config.get("provider", "codex_local")
    settings = {**DEFAULT_ANALYSIS_CONFIG.get(provider, {}), **config.get(provider, {})}
    validate_local_analysis({**config, provider: settings}, provider)
    endpoint = settings.get("executable" if provider == "codex_local" else "base_url") or ""
    model = str(settings.get("model") or "").strip()
    if provider.endswith("_api") and not model:
        raise ValueError("请选择明确的模型，不能自动切换到默认型号。")
    return dict(provider=provider, requested_model=model, reported_model="", model_digest="",
                endpoint_id=hashlib.sha256(endpoint.strip().encode()).hexdigest(),
                local_ollama_only=bool(config.get("local_ollama_only")))


def enforce_current_policy(root, provider):
    # Settings may change during a long run. Only a tighter local policy takes effect.
    if provider == "ollama_api":
        return
    target = "config/analysis.json"
    file = root / target
    panel = root / "PROJECT_CONFIG.md"
    configs = [json.loads(file.read_text())] if file.exists() else []
    if panel.exists():
        configs.extend(parse_project_config_json_blocks(panel.read_text(), sync_targets=(target,)).values())
    for config in configs:
        validate_local_analysis(config, provider)


def route(engine):
    record = snapshot(engine.config, engine.provider)
    if engine.provider == "codex_local":
        executable = engine._resolve_codex_executable(engine.config["codex_local"], strict=False)
        if executable:
            record["endpoint_id"] = hashlib.sha256(executable.encode()).hexdigest()
    return record


def pin(engine, provider=None, *, verify=False, settings=None):
    record = route(engine)
    enforce_current_policy(engine.root, engine.provider)
    if (provider and provider != engine.provider) or getattr(engine, "_selection", record) != record:
        raise ValueError("该任务的后端、端点或模型发生变化。请另开任务。")
    if settings is not None and snapshot({**engine.config, provider: settings}, provider) != record:
        raise ValueError("该任务的后端、端点或模型发生变化。请另开任务。")
    engine._selection = record
    if verify and engine.provider == "ollama_api" and not getattr(engine, "_model_digest", ""):
        settings = engine.config["ollama_api"]
        engine._model_digest = installed_digest(settings.get("base_url"), record["requested_model"])


def identity(engine):
    return {**route(engine), "model_digest": getattr(engine, "_model_digest", "")}


def route_key(engine):
    info = identity(engine)
    if engine.provider == "codex_local" and not info["requested_model"]:
        # CLI defaults are unverified. Constrain their derivatives to the current engine.
        if not hasattr(engine, "_cli_task"):
            engine._cli_task = uuid4().hex
        info["task_id"] = engine._cli_task
    return hashlib.sha256(json.dumps(info, sort_keys=True).encode()).hexdigest()
