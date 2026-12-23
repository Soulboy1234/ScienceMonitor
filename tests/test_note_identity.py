"""Note identity is declared in resource and citation headers, not in quoted papers."""
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from sciencemonitor import deep_reads
from sciencemonitor.article_summaries import generate_article_summaries, load_existing_summary_result
from sciencemonitor.article_summary_markdown import extract_summary_doi, index_existing_summary_files, normalize_doi
from sciencemonitor.config import article_summaries_root
from tests.test_deep_reads import _write_minimal_project
from tests.test_reporting import _sample_summary


@pytest.fixture
def project(tmp_path, monkeypatch):
    for name in ("OUTPUT", "DATA", "STATE", "LOG"):
        monkeypatch.delenv(f"SCIENCEMONITOR_{name}_ROOT", raising=False)
    _write_minimal_project(tmp_path)
    article_summaries_root(tmp_path).mkdir(parents=True, exist_ok=True)
    return tmp_path


@pytest.mark.parametrize("raw", ["10.1000/Paper_A(1)", "doi: 10.1000/Paper_A(1)",
                                 "https://doi.org/10.1000/Paper_A(1)", "http://dx.doi.org/10.1000/Paper_A(1)"])
def test_doi_normalization_preserves_legal_suffix(raw):
    assert normalize_doi(raw) == "10.1000/paper_a(1)"


def test_note_identity_accepts_resource_and_pdf_apa_and_rejects_contradictions():
    resource = "----\n- [DOI](https://doi.org/10.1000/Paper_A(1)) #对象/热层\n"
    citation = "- _Smith (2026). Title. Example. https://doi.org/10.1000/Paper_A(1)_\n"
    assert extract_summary_doi(resource + citation) == "10.1000/paper_a(1)"
    assert extract_summary_doi("# 论文深度阅读报告\r\n----\r\n- [PDF](<../paper.pdf>)\r\n" + citation) == "10.1000/paper_a(1)"
    assert not extract_summary_doi(resource + citation.replace("_A", "_B"))
    assert not extract_summary_doi("- 正文见 https://doi.org/10.1000/Paper_A(1)\n")
    assert not extract_summary_doi("- 「文中引用」\n- [DOI](https://doi.org/10.1000/reference)\n")


def test_summary_index_and_lookup_require_exact_matching_header(project):
    folder = article_summaries_root(project)
    notes = {}
    for suffix in ("paper12", "paper_a", "paper_b"):
        note = folder / f"{suffix}.md"
        note.write_text(f"- [DOI](https://doi.org/10.1000/{suffix}) #对象/热层\n"
                        "- 「文中引用」\n\t1. https://doi.org/10.1000/other\n")
        notes["10.1000/" + suffix] = note
    assert index_existing_summary_files(folder, root=project) == notes
    assert deep_reads._find_related_summary(project, "10.1000/paper1") is None
    assert deep_reads._find_related_summary(project, "10.1000/other") is None
    assert deep_reads._find_related_summary(project, "doi: 10.1000/PAPER_A") == notes["10.1000/paper_a"]


@pytest.mark.parametrize("requested", ["10.1000/paper1", "10.1000/other", ""])
def test_deep_read_conflicting_or_unknown_identity_preserves_existing_note(project, monkeypatch, requested):
    note = project / "out/auto/deep_reads/A.md"
    note.parent.mkdir(parents=True, exist_ok=True)
    old = "- [DOI](https://doi.org/10.1000/paper12)\n- 「文中引用」\n\t1. https://doi.org/10.1000/other\n"
    note.write_text(old)
    engine = Mock(provider="ollama_api")
    engine.provider_status.return_value = {"provider_supported": True}
    monkeypatch.setattr(deep_reads, "AnalysisEngine", lambda *_: engine)
    monkeypatch.setattr(deep_reads, "_resolve_metadata", lambda *a, **kw: {"title": "A", "doi": requested})
    monkeypatch.setattr(deep_reads, "_resolve_full_text", lambda *a, **kw: deep_reads.FullTextResolution(True, "provided_pdf", "A"))
    monkeypatch.setattr(deep_reads, "_normalize_deep_read_analysis", lambda *a, **kw: SimpleNamespace(tags=[]))
    monkeypatch.setattr(deep_reads, "_build_deep_read_output_path", lambda *args: note)
    monkeypatch.setattr(deep_reads, "_render_deep_read_markdown", lambda **kw: pytest.fail("conflict was not detected"))
    result = deep_reads.run_deep_read(project, None, doi=requested, sync_library=False)
    assert not result.success and "同名" in result.message
    assert note.read_text() == old


TEMPLATE = Path(__file__).resolve().parents[1] / "config/templates/article_summary_template.md"


def _generate(project, *rows, reuse=False):
    return generate_article_summaries(list(rows), TEMPLATE, article_summaries_root(project), root=project,
                                     require_analysis=False, reuse_existing_summaries=reuse)


def test_no_doi_summary_reuses_exact_note_and_preserves_manual_sections(project):
    row = {**_sample_summary().row, "doi": ""}
    path, = _generate(project, row)
    text = path.read_text().replace("- 「好句子」\n", "- 「好句子」\n\t- 我的摘录\n")
    path.write_text(text)
    stamp = path.stat().st_mtime_ns
    for reuse in (True, False):
        assert _generate(project, row, reuse=reuse) == [path]
        assert path.read_text() == text
        assert path.stat().st_mtime_ns == stamp
    index = index_existing_summary_files(path.parent, root=project)
    result = load_existing_summary_result(index, row, TEMPLATE.read_text(), root=project)
    assert result.output_path == path and path.read_text().count("我的摘录") == 1
    assert _generate(project, row, reuse=True) == [path]


def test_no_doi_summary_distinguishes_same_name_and_unmarked_legacy_notes(project):
    row = {**_sample_summary().row, "doi": ""}
    different = {**row, "fingerprint": "paper-two", "url": "https://example.org/2"}
    manual, = _generate(project, row)
    manual.write_text("无 DOI 的手工旧笔记\n")
    first, second = _generate(project, row, different)
    assert len({manual, first, second}) == 3
    assert _generate(project, different, row, reuse=True) == [second, first]
    assert manual.read_text() == "无 DOI 的手工旧笔记\n"
    assert len(list(manual.parent.glob("*.md"))) == 3


def test_doi_summary_keeps_template_and_duplicate_row_reuses_one_path(project):
    row = _sample_summary().row
    first, second = _generate(project, row, row)
    assert first == second and first.read_text().startswith("----\n- [DOI]")
    assert index_existing_summary_files(first.parent, root=project) == {row["doi"]: first}


def test_doi_discovered_during_fetch_keeps_original_lookup(project, monkeypatch):
    enriched = _sample_summary().row
    original = {**enriched, "doi": ""}
    with monkeypatch.context() as patch:
        patch.setattr("sciencemonitor.article_summaries._resolve_effective_summary_row",
                      lambda *args, **kwargs: (enriched, None))
        path, = _generate(project, original)
    old = path.read_bytes()
    assert _generate(project, original, reuse=True) == [path]
    assert _generate(project, enriched, reuse=True) == [path]
    assert _generate(project, original) == [path]
    assert old == path.read_bytes()
    assert list(path.parent.glob("*.md")) == [path]
