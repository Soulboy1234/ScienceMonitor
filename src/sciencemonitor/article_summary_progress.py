from __future__ import annotations

from typing import Callable

from .llm import AnalysisEngine


def build_summary_progress_tracker(analysis_engine: AnalysisEngine | None, *, total: int) -> dict[str, object]:
    provider = ""
    model = ""
    reasoning_effort = ""
    if analysis_engine is not None:
        # Display the selected model without probing a service for a progress label.
        if getattr(analysis_engine, "provider", "") == "ollama_api" and hasattr(analysis_engine, "config"):
            status = {"provider": "ollama_api", "ollama_model": analysis_engine.config["ollama_api"]["model"]}
        else:
            status = analysis_engine.provider_status()
        provider = str(status.get("provider", "") or "")
        if provider == "codex_local":
            model = str(status.get("codex_model", "") or "本机默认")
            reasoning_effort = str(status.get("article_reasoning_effort", "") or "")
        elif provider == "openai_api":
            model = str(status.get("openai_model", "") or "")
        elif provider == "openrouter_api":
            model = str(status.get("openrouter_model", "") or "")
        elif provider == "ollama_api":
            model = str(status.get("ollama_model", "") or "")
    return {
        "summary_total": int(total),
        "summary_completed": 0,
        "summary_current_index": 0,
        "summary_current_title": "",
        "summary_current_journal": "",
        "summary_provider": provider,
        "summary_model": model,
        "summary_reasoning_effort": reasoning_effort,
        "summary_skipped": 0,
    }


def emit_summary_progress(
    callback: Callable[[dict], None] | None,
    tracker: dict[str, object],
    *,
    current_index: int | None = None,
    current_title: str | None = None,
    current_journal: str | None = None,
) -> None:
    from .run_events import active_run
    run = active_run()
    if callback is None and run is None:
        return
    numbers = "total completed current_index skipped".split()
    strings = "current_title current_journal provider model reasoning_effort".split()
    values = {"stage":"summary_generation"}
    values.update({"summary_"+key:int(tracker.get("summary_"+key, 0) or 0) for key in numbers})
    values.update({"summary_"+key:str(tracker.get("summary_"+key, "") or "") for key in strings})
    values.update({key:value for key,value in {"summary_current_index":current_index,"summary_current_title":current_title,"summary_current_journal":current_journal}.items() if value is not None})
    run.emit(**values) if run else callback(values)


def mark_summary_progress_completed(tracker: dict[str, object]) -> None:
    tracker["summary_completed"] = int(tracker.get("summary_completed", 0) or 0) + 1
    tracker["summary_current_index"] = int(tracker.get("summary_completed", 0) or 0)


def mark_summary_progress_skipped(tracker: dict[str, object]) -> None:
    mark_summary_progress_completed(tracker)
    tracker["summary_skipped"] = int(tracker.get("summary_skipped", 0) or 0) + 1
