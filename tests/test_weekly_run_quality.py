import json
from pathlib import Path

import pytest

from sciencemonitor.article_source_cache import load_article_source_cache, write_article_source_cache
from sciencemonitor.html_extract import extract_full_text_from_html, html_text_has_web_code


FIXTURES = Path(__file__).parent / "fixtures"


@pytest.mark.parametrize("sample", json.loads((FIXTURES / "weekly_html_pollution.json").read_text()))
def test_real_polluted_html_cache_is_rejected(tmp_path, sample):
    write_article_source_cache(
        tmp_path, doi=sample["doi"], title="", journal="", source_kind="html_full_text",
        source_url=sample["source_url"], pdf_path="", scientific_text=sample["prefix"], summary_packet="",
    )
    assert html_text_has_web_code(sample["prefix"])
    assert load_article_source_cache(tmp_path, doi=sample["doi"]) is None


def test_article_structure_and_scientific_qualifications_survive_html_extraction():
    result = "The response was not observed without northward IMF; the control remained stable."
    html = (
        "<head><script>window.bad = 1;</script></head><body>"
        "<nav>Do not include this navigation</nav><article><h2>Introduction</h2>"
        "<p>" + "The measurements characterize the solar wind. " * 100 + "</p>"
        "<noscript>Script fallback</noscript><h2>Results</h2><p>" + result + "</p>"
        "<style>html{margin:0}</style><h2>References</h2><p>Doe et al. (2026).</p></article>"
        "<footer>Do not include this footer</footer></body>"
    )
    text, is_full = extract_full_text_from_html(html)
    assert is_full
    assert f"Results\n\n{result}\n\nReferences" in text
    assert all(word not in text for word in ("window.bad", "Script fallback", "margin:0", "Do not include"))


def test_real_weekly_selection_is_bounded_and_conclusions_render_once(tmp_path):
    from dataclasses import replace
    from datetime import date

    from tests.test_report_quality_regressions import engine_for_batch
    from tests.test_weekly_admission import reviewed_notes
    from sciencemonitor.report_batches import checked_batch_claims
    from sciencemonitor.report_evidence import evidence_catalog, validate_evidence_payload
    from sciencemonitor.reporting import build_report
    from tests.test_reporting import _sample_summary, _write_minimal_report_project

    fixture = json.loads((FIXTURES / "weekly_report_duplicate_selection.json").read_text())
    _write_minimal_report_project(tmp_path)
    base = _sample_summary()
    summaries = [
        replace(base, row=item["row"], one_sentence=item.get("one_sentence", ""),
                body=item.get("body", ""), tags=[], recommendation="",
                output_path=tmp_path / "out" / "auto" / "article_summaries" / f"paper-{index}.md")
        for index, item in enumerate(fixture["papers"])
    ]
    original = fixture["sections"]
    assert original["overview"] == original["daily_suggestions"]
    parts = fixture["parts"].values()
    for part in parts:
        claims, diagnostics = checked_batch_claims(part, evidence_catalog(summaries))
        assert len(claims) <= 4
        if len(part["claims"]) > 4:
            assert any(item["reason"] == "batch_claim_budget" for item in diagnostics)
    payload = {"evidence_sections": [{"section": key, "claims": value} for key, value in original.items()]}
    checked = validate_evidence_payload(payload, summaries)
    assert [len(item["claims"]) for item in checked["evidence_sections"]] == [8, 4]
    assert len(checked["evidence_validation"]["issues"]) == 2

    engine = engine_for_batch(tmp_path)
    summaries = reviewed_notes(engine, summaries)
    analysis = engine._report_from_payload(checked, summaries)
    engine.analyze_report = lambda *_: analysis
    markdown, stats = build_report(date(2026, 11, 20), summaries, root=tmp_path, analysis_engine=engine)
    overview = markdown.split("### 整体观察\n", 1)[1].split("\n### ", 1)[0]
    assert len([line for line in overview.splitlines() if line.startswith("- ")]) == 9
    before_roundup, roundup = markdown.split("## 各期刊主题汇总", 1)
    assert all(before_roundup.count(claim["text"]) <= 1 for claim in original["overview"])
    assert all(roundup.count(claim["text"]) <= 1 for claim in original["overview"])
    assert stats["summarized_count"] == 28
    assert all(f"paper-{index}|" in markdown for index in range(28))


def test_analysis_failure_preserves_acquired_material(tmp_path):
    from sciencemonitor.run_events import RunEvents, finish_summary

    with RunEvents(tmp_path, total=2) as run:
        run.paper_id = "a"
        finish_summary({"summary_full_text": "validated page", "abstract": "abstract"}, "failed")
        run.paper_id = "b"
        finish_summary({"summary_source_kind": "page_abstract", "abstract": "abstract"}, "failed")
        stats = run.snapshot()
    assert stats["sources"] == {"full_text": 1, "abstract": 1, "missing": 0, "unknown": 0}
    assert stats["coverage"] == {"incomplete": 2}


def test_legacy_html_revalidation_preserves_pdf_and_old_hash(tmp_path):
    from hashlib import sha256

    from sciencemonitor.article_source_cache import obsolete_html_source

    doi = "10.1234/source"
    text = "Introduction\n\n" + ("The solar wind was measured. " * 150) + "\n\nResults\n\nThe density did not change."
    material = dict(doi=doi, title="Example", journal="", source_url="https://example.test",
                    scientific_text=text, summary_packet="", pdf_path="")
    cache = Path(write_article_source_cache(tmp_path, source_kind="html_full_text", provenance={'identity_verified':True}, **material))
    assert load_article_source_cache(tmp_path, doi=doi)
    entry = json.loads(cache.read_text())
    del entry["text_extractor_version"]
    cache.write_text(json.dumps(entry))
    old_hash = sha256(text.encode()).hexdigest()
    assert load_article_source_cache(tmp_path, doi=doi) is None
    assert obsolete_html_source(tmp_path, doi, "", old_hash)
    from tests.test_full_text_acquisition import DOI, TITLE, TEXT, pdf_bytes
    from sciencemonitor.source_quality import pdf_material
    raw = pdf_bytes(TEXT.replace(DOI,doi).replace(TITLE,"Example"))
    pdf = tmp_path / "example.pdf"
    pdf.write_bytes(raw)
    verified, info = pdf_material(raw, doi, "Example")
    material.update(pdf_path=str(pdf), scientific_text=verified, pdf_page_limit=0, provenance=info)
    write_article_source_cache(tmp_path, source_kind="downloaded_pdf", **material)
    assert load_article_source_cache(tmp_path, doi=doi)["source_kind"] == "downloaded_pdf"
    assert obsolete_html_source(tmp_path, doi, "", old_hash)
    assert not obsolete_html_source(tmp_path, doi, "", "another_hash")


def test_report_link_preserves_literal_hash_in_note_name(tmp_path, monkeypatch):
    from urllib.parse import unquote, urlsplit

    from sciencemonitor.report_evidence import report_paper_link

    monkeypatch.setattr("sciencemonitor.config.output_root", lambda root=None: tmp_path)
    path = tmp_path / "auto" / "article_summaries" / "GLE #77事件.md"
    link = report_paper_link(path, "A report of GLE #77")
    target = urlsplit(link.split("](", 1)[1][:-1])
    assert not target.fragment
    assert (tmp_path / "research_reports" / unquote(target.path)).resolve() == path


def test_weekly_job_finishes_with_explicit_partial_status(tmp_path, monkeypatch):
    from sciencemonitor.config_ui_report_jobs import _run_report_job_worker
    from sciencemonitor.config_ui_runtime import read_config_ui_runtime_state

    monkeypatch.setattr(
        "sciencemonitor.config_ui_report_jobs._execute_with_heartbeat",
        lambda *args: {
            "title": "周报已生成（有缺项）", "paper_count": "34", "summarized_count": "30",
            "skipped_summary_count": "3", "missing_source_count": "1", "report_batch_fallbacks": "2",
        },
    )
    _run_report_job_worker(tmp_path, {})
    job = read_config_ui_runtime_state(tmp_path)["report_job"]
    assert job["status"] == "partial"
    assert job["paper_count"] == 34 and job["summarized_count"] == 30
    assert job["summary_skipped"] == 3 and job["missing_source_count"] == 1
    assert job["report_batch_fallbacks"] == 2
    assert job["eta"] == {"remaining_seconds": [0, 0], "confidence": "completed"}


def test_report_tag_audit_ignores_scientific_event_numbers():
    from sciencemonitor.tag_review import _extract_output_line_tags

    assert _extract_output_line_tags("- GLE #77事件的空间粒子谱。") == []
    assert _extract_output_line_tags("   - 标签： #事件/太阳高能粒子") == ["事件/太阳高能粒子"]


def test_public_html_candidate_checks_article_title_outside_body():
    from sciencemonitor.full_text_acquisition import _read_candidate
    from tests.test_full_text_acquisition import DOI, HTTP, TITLE

    url = "https://publisher.test/landing"
    html = (f"<head><meta name='citation_title' content='{TITLE}'></head>"
            "<article><h2>Introduction</h2><p>" + "The measurements include storm-time trajectories. " * 100
            + "</p><h2>Results</h2><p>The contrast was not significant.</p></article>")
    text, _, _ = _read_candidate(HTTP({url: html}), url, DOI, TITLE)
    wrong, _, _ = _read_candidate(HTTP({url: html}), url, DOI, "A catalog of ionospheric observations")
    assert "The contrast was not significant." in text
    assert not wrong


def test_process_section_caps_results_when_many_events_are_available(tmp_path):
    from dataclasses import replace

    from sciencemonitor.reporting import build_recommended_processes_section
    from sciencemonitor.reporting_support import ReportThemeBucket
    from tests.test_reporting import _sample_summary

    base = _sample_summary()
    summaries = [replace(base, row={**base.row, "doi": f"10.1000/event-{i}"},
                         output_path=tmp_path / f"event-{i}.md") for i in range(7)]
    buckets = [ReportThemeBucket(f"事件/Test{i}", f"Test{i}", 1, (), (summary,))
               for i, summary in enumerate(summaries)]
    lines = build_recommended_processes_section(buckets)
    assert len(lines) == 4
    assert all(f"event-{i}|" in line for i, line in enumerate(lines))
