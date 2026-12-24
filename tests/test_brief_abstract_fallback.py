"""An incomplete full text must never masquerade as a completed full reading."""
import json
from pathlib import Path
from shutil import copyfile

import pytest

from sciencemonitor import article_summaries as summaries
from sciencemonitor.analysis_capacity import IncompleteAnalysis, ScientificConflict, content_hash
from sciencemonitor.article_fetch import SummarySourceMaterial
from sciencemonitor.llm import AnalysisProviderInvalidOutput, AnalysisProviderTimeout
from sciencemonitor.run_events import ReportStopped, RunEvents
from sciencemonitor.scientific_brief import BriefUnavailable
from sciencemonitor.summary_coverage import pending_review
from tests.test_scientific_brief import SOURCE, local

TEMPLATE = Path(__file__).resolve().parents[1] / "config/templates/article_summary_template.md"
FULL = "We sampled a separate full-text dataset under quiet conditions. " * 600


@pytest.fixture
def paper(local, monkeypatch):
    engine, row, calls = local
    copyfile(TEMPLATE.parents[1] / "focus_tags.json", engine.root / "config/focus_tags.json")
    row.update(source_name="Space Weather", authors="A. Author", url="", notes="", fingerprint="demo",
               published_date="2026-01-01", topic_labels="热层")
    material = SummarySourceMaterial(doi=row["doi"], scientific_text=FULL, source_kind="provided_pdf",
                                     abstract="Copied from PDF", summary_text="Selected full-text passages")
    monkeypatch.setattr(summaries, "resolve_summary_source_material", lambda **kw: material)
    monkeypatch.setattr(summaries, "matched_full_text", lambda *a: material)
    ask = engine._run_structured

    def select(prompt, schema, name, **kwargs):
        if schema["name"] == "source_chunk_evidence":
            calls.append(("chunk", []))
            return {"facts": []}
        return ask(prompt, schema, name, **kwargs)

    monkeypatch.setattr(engine, "_run_structured", select)
    skipped = []

    def generate(**options):
        return summaries.generate_article_summary_results(
            [row], TEMPLATE, engine.root / "out/auto/article_summaries", engine, engine.root,
            enable_live_fetch=True, skipped_summary_results=skipped, **options)

    return generate, engine, row, skipped, calls


def test_incomplete_full_text_keeps_receipt_and_independent_abstract(paper):
    generate, engine, row, skipped, calls = paper
    with RunEvents(engine.root) as run:
        [note] = generate()
        assert run.snapshot()["sources"]["abstract"] == 1
    assert not skipped and not pending_review(note, engine)
    assert note.source_status == "abstract" and "信息来源/仅摘要" in note.tags
    assert note.row["abstract"] == SOURCE and "summary_full_text" not in note.row
    assert "已取得全文" in note.supplement and "仅基于摘要" in note.supplement
    assert "未获得全文" not in note.rendered_markdown
    records = [json.loads(p.read_text()) for p in (engine.root / "data/analysis_manifests").glob("*.json")]
    assert {(m["source_hash"], m["analysis_coverage"]) for m in records} == {
        (content_hash(FULL.strip()), "incomplete"), (content_hash(SOURCE), "complete")}
    original = note.output_path.read_bytes() + "\n人工批注\n".encode()
    note.output_path.write_bytes(original)
    calls.clear()
    [again] = generate()
    assert calls == [("chunk", []), ("chunk", [])]
    assert note.output_path.read_bytes() == original
    assert "未获得全文" not in again.supplement and not pending_review(again, engine)


def test_previous_full_note_survives_failed_reanalysis(paper, monkeypatch):
    generate, engine, row, skipped, calls = paper
    material = SummarySourceMaterial(scientific_text=SOURCE, summary_text=SOURCE, source_kind="provided_pdf")
    with monkeypatch.context() as patch:
        patch.setattr(summaries, "resolve_summary_source_material", lambda **kw: material)
        [note] = generate()
    assert note.source_status == "full_text"
    original = note.output_path.read_bytes() + "\n人工批注\n".encode()
    note.output_path.write_bytes(original)
    calls.clear()
    [saved] = generate(reuse_existing_summaries=False)
    assert saved.source_status == "full_text" and saved.output_path.read_bytes() == original
    assert calls == [("chunk", []), ("chunk", [])]


@pytest.mark.parametrize("case", ["conflict", "stop", "disabled", "missing", "duplicate", "rebuild", "policy"])
def test_unsafe_or_explicit_rebuild_never_switches_sources(paper, monkeypatch, case):
    generate, engine, row, skipped, calls = paper
    if case == "missing":
        row["abstract"] = ""
    if case == "duplicate":
        row["abstract"] = FULL
    if case == "disabled":
        engine.config["article_summaries"]["grounded_brief"] = False
    errors = {"conflict": ScientificConflict, "stop": ReportStopped, "policy": ValueError}

    def fail(current, index):
        calls.append(current)
        if case == "policy":
            raise IncompleteAnalysis("failed") from ValueError("model route changed")
        raise errors.get(case, IncompleteAnalysis)("failure")

    monkeypatch.setattr(engine, "analyze_article", fail)
    with RunEvents(engine.root) as run:
        if case == "rebuild":
            run.pdf_rebuild = {"targets": {row["doi"]}}
            run.pdf_retries.add(row["doi"])
        if case == "stop":
            with pytest.raises(ReportStopped):
                generate()
        else:
            assert not generate() and len(skipped) == 1
        if case == "rebuild":
            assert row["doi"] in run.pdf_retries
    assert len(calls) == 1


def test_failed_abstract_explains_missing_evidence_instead_of_chunk_error(paper, monkeypatch):
    generate, engine, row, skipped, calls = paper

    def fail(current, index):
        calls.append(current)
        raise BriefUnavailable("没有可定位的科学原句。")

    monkeypatch.setattr(engine, "analyze_article", fail)
    assert not generate() and len(calls) == 2
    assert "摘要" in skipped[0].reason and "科学原句" in skipped[0].reason
    assert "分块" not in skipped[0].reason


def test_standalone_abstract_error_is_not_described_as_full_text(paper, monkeypatch):
    generate, engine, row, skipped, calls = paper
    material = SummarySourceMaterial(abstract=SOURCE, source_kind="stored_abstract", abstract_only=True)
    monkeypatch.setattr(summaries, "resolve_summary_source_material", lambda **kw: material)

    def fail(current, index):
        raise IncompleteAnalysis("internal failure")

    monkeypatch.setattr(engine, "analyze_article", fail)
    assert not generate()
    assert "摘要" in skipped[0].reason and "分块" not in skipped[0].reason


@pytest.mark.parametrize("outcome", ["supported", "partial", "invalid", "timeout", "unavailable",
                                      "conflict", "wrapped_conflict", "stopped", "stale_receipt"])
def test_retry_partial_full_reading_only_publishes_a_supported_replacement(paper, monkeypatch, outcome):
    generate, engine, row, skipped, calls = paper
    source = SOURCE + " We discuss possible heating mechanisms."
    material = SummarySourceMaterial(scientific_text=source, summary_text=SOURCE, source_kind="provided_pdf")
    monkeypatch.setattr(summaries, "resolve_summary_source_material", lambda **kw: material)
    ask = engine._run_structured
    attempts = []

    def request(prompt, schema, name, **kwargs):
        if schema["name"] == "brief_extract":
            attempts.append("full" if "possible heating mechanisms" in prompt else "abstract")
            if attempts[-1] == "abstract":
                assert any(stage == "brief_lookup" for stage, _ in calls)
                if outcome == "wrapped_conflict":
                    raise IncompleteAnalysis() from ScientificConflict()
                errors = {"invalid": AnalysisProviderInvalidOutput("ollama_api"),
                          "timeout": AnalysisProviderTimeout("ollama_api", timeout_seconds=20),
                          "unavailable": BriefUnavailable(), "conflict": ScientificConflict(), "stopped": ReportStopped()}
                if outcome in errors:
                    raise errors[outcome]
        answer = ask(prompt, schema, name, **kwargs)
        if schema["name"] == "brief_check" and (attempts[-1] == "full" or outcome == "partial"):
            answer["结果"] = False
        return answer

    monkeypatch.setattr(engine, "_run_structured", request)
    if outcome == "stale_receipt":
        analyze = engine.analyze_article
        def stale(current, index):
            result = analyze(current, index)
            if "summary_full_text" not in current:
                result.coverage["model_route"] = "outdated"
            return result
        monkeypatch.setattr(engine, "analyze_article", stale)
    if outcome in {"conflict", "wrapped_conflict"}:
        assert not generate() and "冲突" in skipped[0].reason
    elif outcome == "stopped":
        with pytest.raises(ReportStopped):
            generate()
    else:
        [note] = generate()
        assert not skipped
        if outcome == "supported":
            assert note.source_status == "abstract" and not pending_review(note, engine)
            assert "仅基于摘要" in note.supplement and "25%" in note.body
        else:
            assert note.source_status == "full_text" and pending_review(note, engine)
            assert note.analysis.coverage["source_hash"] == content_hash(source)
            assert "25%" not in note.body
    assert attempts == ["full", "abstract"]
