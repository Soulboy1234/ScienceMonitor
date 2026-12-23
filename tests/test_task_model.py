"""Synthetic prompts exercise real dispatch. No service or credential is needed."""
import json
import subprocess
from unittest.mock import Mock, patch

import pytest

from sciencemonitor import local_ollama
from sciencemonitor.chatgpt_web_manual import ManualResponsePending, import_manual_response
from sciencemonitor.config_ui import _save_from_form
from sciencemonitor.llm import AnalysisEngine
from sciencemonitor.llm_contracts import structured_schema

SCHEMA = structured_schema("test", dict(answer={"type": "string"}))
ANSWER = {"answer": "synthetic"}


def make_engine(root, provider="ollama_api", model="test:v1", **extra):
    (root / "config").mkdir(exist_ok=True)
    data = {"provider": provider, provider: dict(model=model), **extra}
    (root / "config/analysis.json").write_text(json.dumps(data))
    return AnalysisEngine(root)


def run(engine, name="article_test"):
    return engine._run_structured("synthetic", SCHEMA, name)


@pytest.mark.parametrize("provider", ["openai_api", "openrouter_api", "codex_local", "ollama_api"])
@pytest.mark.parametrize("restriction", [{}, {"local_ollama_only": False}])
def test_save_and_reload_unrestricted(tmp_path, provider, restriction):
    from tests.test_config_ui import _write_ui_project
    _write_ui_project(tmp_path)
    make_engine(tmp_path, **restriction)
    form = {"provider": [provider], provider.removesuffix("_api").removesuffix("_local") + "_model": ["test:v2"]}
    _save_from_form(tmp_path, form)
    engine = AnalysisEngine(tmp_path)
    assert engine.provider == provider
    assert engine.config[provider]["model"] == "test:v2"


@pytest.mark.parametrize("provider", ["openai_api", "openrouter_api"])
def test_api_only_calls_selected_model_even_on_retry(tmp_path, provider, monkeypatch):
    from sciencemonitor import llm_api_support as api
    engine = make_engine(tmp_path, provider)
    settings = engine.config[provider]
    monkeypatch.setenv(settings["api_key_env"], "synthetic-secret")
    calls = []
    reported = "test:v1"

    def respond(req, timeout):
        payload = json.loads(req.data)
        calls.append(req.full_url)
        assert "models" not in payload and payload["model"] == "test:v1"
        content = json.dumps(ANSWER)
        body = {"model": reported, "output_text": content, "choices": [{"message": {"content": content}}]}
        response = Mock()
        response.__enter__ = lambda _: response
        response.__exit__ = lambda *args: None
        response.read.return_value = json.dumps(body).encode()
        return response

    monkeypatch.setattr(api, "_open_api_request", respond)
    for name in ("article", "source_chunk_a", "article_json_retry", "claim_audit", "report"):
        assert run(engine, name) == ANSWER
    reported = "test:v1-other"
    with pytest.raises(RuntimeError, match="模型"):
        run(engine)
    assert calls == [settings["base_url"]] * 6
    events = [json.loads(s) for s in (tmp_path / "log/model_diagnostics/responses.jsonl").read_text().splitlines()]
    assert events[-1]["status"] == "failed" and events[-1]["response_metadata"]["model"] == reported
    assert all(e["endpoint_id"] and e["requested_model"] == "test:v1" for e in events)
    assert "synthetic-secret" not in json.dumps(events)
    assert not list(engine.cache_root.rglob("*.json"))


@pytest.mark.parametrize("provider", ["openai_api", "openrouter_api"])
def test_no_fallback_or_key_leak(tmp_path, provider, monkeypatch):
    engine = make_engine(tmp_path, provider)
    monkeypatch.delenv(engine.config[provider]["api_key_env"], raising=False)
    monkeypatch.delenv(provider.upper() + "_KEY", raising=False)
    with pytest.raises(RuntimeError, match="API key"):
        run(engine)
    assert not (tmp_path / "data/chatgpt_web_manual/requests").exists()


@pytest.mark.parametrize("configured", ["", "specified"])
def test_codex_flags_and_unverified_status(tmp_path, configured, monkeypatch):
    from pathlib import Path
    engine = make_engine(tmp_path, "codex_local", configured)
    monkeypatch.setattr(engine, "_resolve_codex_executable", lambda *a, **kw: "/synthetic/codex")

    def invoke(cmd, **kwargs):
        assert cmd[0] == "/synthetic/codex"
        assert ("--model" in cmd) == bool(configured)
        if configured:
            assert cmd[cmd.index("--model") + 1] == configured
        Path(cmd[cmd.index("--output-last-message") + 1]).write_text(json.dumps(ANSWER))

    monkeypatch.setattr(subprocess, "run", invoke)
    assert run(engine) == ANSWER
    from sciencemonitor.task_model import snapshot
    record = snapshot(engine.config)
    assert record["requested_model"] == configured and not record["reported_model"]


def test_manual_stays_explicit_and_local_tightening_stops_it(tmp_path):
    engine = make_engine(tmp_path, "chatgpt_web_manual", "")
    with pytest.raises(ManualResponsePending):
        run(engine)
    import_manual_response(tmp_path, request_id="article_test", response_text=json.dumps(ANSWER))
    assert run(engine) == ANSWER
    (tmp_path / "config/analysis.json").write_text('{"local_ollama_only":true}')
    with pytest.raises(ValueError, match="Ollama"):
        run(engine)


def test_selection_pins_children_retries_endpoint_and_cache(tmp_path):
    engine = make_engine(tmp_path, "openai_api")
    with patch.object(engine, "_run_openai_structured", return_value=ANSWER) as send:
        assert run(engine) == ANSWER
        key = engine._task_key("report", "same")
        for field, value in (("model", "new"), ("base_url", "https://different.invalid/v1")):
            before = engine.config[engine.provider][field]
            engine.config[engine.provider][field] = value
            with pytest.raises(ValueError):
                run(engine, "source_chunk_test")
            engine.config[engine.provider][field] = before
        engine.provider = "openrouter_api"
        with pytest.raises(ValueError):
            run(engine, "report_retry")
        engine.provider = "openai_api"
        later = make_engine(tmp_path, "openai_api", "new")
        assert key != later._task_key("report", "same")
        assert run(engine) == ANSWER
        make_engine(tmp_path, local_ollama_only=True)
        with pytest.raises(ValueError, match="Ollama"):
            run(engine)
        assert send.call_count == 2


def test_manual_export_refused_under_restriction(tmp_path):
    from sciencemonitor.config_ui_support import create_manual_request_from_ui
    make_engine(tmp_path, local_ollama_only=True)
    with pytest.raises(ValueError, match="Ollama"):
        create_manual_request_from_ui(tmp_path, request_kind="article_summary", title="synthetic", doi="")
    assert not list(tmp_path.rglob("prompt*"))


@pytest.mark.parametrize("restricted", [True, False])
def test_changed_local_digest_blocks_next_role_and_changes_new_task_cache(tmp_path, restricted, monkeypatch):
    engine = make_engine(tmp_path, local_ollama_only=restricted)
    sent = []
    digest = "first"

    class Connection:
        status = 200
        def __init__(self, host, port, timeout):
            assert host == "127.0.0.1" and port == 11434
        def request(self, method, path, **kwargs):
            sent.append((method, path))
        def getresponse(self):
            return self
        def read(self):
            if sent[-1][0] == "GET":
                return json.dumps({"models": [dict(name="test:v1", size=100, digest=digest)]}).encode()
            return json.dumps(dict(model="test:v1", message=dict(content=json.dumps(ANSWER)))).encode()
        def close(self):
            pass

    monkeypatch.setattr(local_ollama, "HTTPConnection", Connection)
    monkeypatch.setattr("urllib.request.urlopen", lambda *a, **kw: pytest.fail("unexpected network"))
    engine._ensure_supported_provider()
    old = engine._task_key("report", "same")
    assert run(engine) == ANSWER
    digest = "updated"
    with pytest.raises(RuntimeError, match="摘要"):
        run(engine, "claim_audit")
    later = AnalysisEngine(tmp_path)
    later._ensure_supported_provider()
    assert old != later._task_key("report", "same")
    assert sent.count(("POST", "/api/chat")) == 1


def test_folder_inherits_engine(tmp_path, monkeypatch):
    from sciencemonitor import deep_reads
    folder = tmp_path / "pdfs"
    folder.mkdir()
    for name in ("a", "b"):
        (folder / f"{name}.pdf").write_bytes(b"synthetic")
    selected = make_engine(tmp_path, "codex_local", "one")
    seen = []

    def inspect(**kw):
        seen.append(kw["analysis_engine"])
        make_engine(tmp_path, "openai_api", "two")
        return deep_reads.DeepReadResult(False, "synthetic")

    monkeypatch.setattr(deep_reads, "run_deep_read", inspect)
    deep_reads.run_deep_read_folder(tmp_path, object(), folder, analysis_engine=selected)
    assert seen == [selected, selected]


def test_dispatch_rejects_private_adapter_or_modified_child_settings(tmp_path, monkeypatch):
    engine = make_engine(tmp_path, "openai_api")
    monkeypatch.setattr("sciencemonitor.llm.run_openai_structured", lambda *a: pytest.fail("wrong model sent"))
    monkeypatch.setattr(engine, "_api_request_settings", lambda *a: {"model": "different"})
    with pytest.raises(ValueError):
        run(engine, "source_chunk_0")
    with pytest.raises(ValueError):
        engine._run_codex_structured("synthetic", SCHEMA, "wrong")
    with pytest.raises(ValueError):
        engine._run_ollama_structured("synthetic", SCHEMA, "wrong")


def test_cached_result_must_be_bound_to_selected_origin(tmp_path):
    engine = make_engine(tmp_path, "openai_api")
    engine._write_json_cache("articles", "same", ANSWER)
    assert engine._read_json_cache("articles", "same") == ANSWER
    for provider, model in (("openrouter_api", "test:v1"), ("openai_api", "test:v2")):
        another = make_engine(tmp_path, provider, model)
        assert another._read_json_cache("articles", "same") is None
    (engine.cache_root / "articles/same.json").write_text(json.dumps(ANSWER))
    assert engine._read_json_cache("articles", "same") is None


def test_codex_can_clear_explicit_model_and_wont_reuse_unverified_cli_default(tmp_path):
    from tests.test_config_ui import _write_ui_project
    _write_ui_project(tmp_path)
    make_engine(tmp_path, "codex_local", "name")
    _save_from_form(tmp_path, {"provider":["codex_local"],"codex_model":[""]})
    first = AnalysisEngine(tmp_path)
    assert first.config["codex_local"]["model"] == ""
    first._write_json_cache("articles", "same", ANSWER)
    assert first._read_json_cache("articles", "same") == ANSWER
    assert AnalysisEngine(tmp_path)._read_json_cache("articles", "same") is None


def test_foreign_machine_summary_never_sent_to_report(tmp_path, monkeypatch):
    from dataclasses import replace
    from datetime import date
    from tests.test_reporting import _sample_summary, _write_minimal_report_project
    from sciencemonitor.reporting import build_report
    from sciencemonitor.task_model import route_key
    _write_minimal_report_project(tmp_path)
    first = make_engine(tmp_path, "openai_api", "one")
    summary = replace(_sample_summary(), model_route=route_key(first))
    other = make_engine(tmp_path, "openai_api", "two")
    monkeypatch.setattr(other, "_run_structured", lambda *a, **kw: pytest.fail("foreign summary sent"))
    _, stats = build_report(date(2026, 1, 4), [summary], root=tmp_path, analysis_engine=other)
    assert stats["review_pending_count"] == 1 and not stats["summarized_count"]
    with pytest.raises(ValueError):
        other.analyze_report(date(2026, 1, 4), [summary])
