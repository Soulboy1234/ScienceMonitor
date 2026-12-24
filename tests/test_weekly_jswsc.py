"""Synthetic SWSC manuscripts. No user downloads or publisher connection."""
import pymupdf
import pytest

from sciencemonitor import source_quality, weekly_downloads
from sciencemonitor.article_fetch import SummarySourceMaterial
from sciencemonitor.full_text_acquisition import cached_material
from sciencemonitor.http import HTTPClient
from sciencemonitor.weekly_chrome import WeeklyChrome
from sciencemonitor.weekly_pdf_inbox import WeeklyPDFInbox

DOI = "10.1051/swsc/2030123"
TITLE = "Synthetic auroral measurements during solar activity"
PAPER = dict(doi=DOI, title=TITLE, journal="JSWSC")


def manuscript(doi=DOI, title=TITLE, margin="numbered"):
    with pymupdf.open() as doc:
        for i in range(2):
            page = doc.new_page()
            heading = f"{title}\n{doi}\n1. Introduction" if not i else "2.1. Methodology"
            page.insert_text((85, 55), heading, fontsize=10)
            for j in range(32):
                n = i * 32 + j + 1
                y = 140 + 16 * j
                sample = f"Measured {n} plasma samples at 123.4 nT with a separate instrument."
                page.insert_text((85, y), "23   13    42" if margin == "margin_table" else sample, fontsize=10)
                value = str(n + int(margin == "gap" and n == 48))
                if margin == "reversed":
                    value = str(65 - n)
                x = (100 if margin == "table" else 60) - pymupdf.get_text_length(value, fontsize=6)
                page.insert_text((x, y), value, fontsize=6)
            page.insert_text((85, 690), "x = a + 3\n777\nTable 1. Observations", fontsize=10)
            page.insert_text((60, 820), str(i + 1), fontsize=6)
        return doc.tobytes()


@pytest.fixture
def downloads(tmp_path, monkeypatch):
    folder = tmp_path / "downloads"
    folder.mkdir()
    monkeypatch.setenv("SCIENCEMONITOR_CHROME_DOWNLOADS", str(folder))
    return folder


def test_old_submission_name_imports_only_matching_paper_once(tmp_path, downloads, monkeypatch):
    raw = manuscript()
    target = downloads / "swsc290456 (1).PDF"
    target.write_bytes(raw)
    (downloads / "private.pdf").write_bytes(raw)
    (downloads / "swsc290456-copy.pdf").write_bytes(raw)
    (downloads / "swsc290459.pdf").symlink_to(target)
    seen = []
    original = weekly_downloads._cover

    def check(path):
        seen.append(path)
        return original(path)

    monkeypatch.setattr(weekly_downloads, "_cover", check)
    job = dict(run_id="a" * 32, status="partial", run_stats=dict(manual_pdfs=[PAPER]))
    assert not WeeklyPDFInbox().match(tmp_path, job)["pending"]
    found = cached_material(tmp_path, DOI, TITLE)
    assert found["identity_verified"] and found["pages_read"] == found["page_count"] == 2
    assert found["acquired_via"] == "inbox" and target.read_bytes() == raw
    assert not WeeklyPDFInbox().match(tmp_path, job)["pending"]
    assert seen == [target]


@pytest.mark.parametrize("doi,title", [
    ("10.1051/swsc/2030124", TITLE), ("", TITLE),
    (DOI, "An unrelated article on synthetic data"), (DOI, "Supporting information\n" + TITLE),
])
def test_submission_name_alone_never_identifies_a_paper(downloads, doi, title):
    (downloads / "swsc290456.pdf").write_bytes(manuscript(doi, title))
    assert weekly_downloads.WeeklyDownloads().find(PAPER) is None


def test_other_journals_skip_swsc_manuscripts(downloads, monkeypatch):
    (downloads / "swsc290456.pdf").write_bytes(manuscript())
    monkeypatch.setattr(weekly_downloads, "_cover", lambda path: pytest.fail("unrelated file"))
    assert weekly_downloads.WeeklyDownloads().find(dict(PAPER, doi="10.1029/other")) is None


@pytest.mark.parametrize("alias,canonical", [("Methodology", "Methods"), ("Concluding remarks", "Conclusions")])
def test_numbered_heading_synonyms_still_need_two_different_sections(alias, canonical):
    body = "\n" + "Sampled the plasma density during the storm. " * 100
    issues = source_quality.quality_issues
    assert not issues("1 Introduction\n2.1. " + alias + body)
    assert issues("1 " + canonical + "\n2.1. " + alias + body) == "insufficient_body"
    assert issues("1 Introduction\n2 " + alias + " are cited here." + body) == "insufficient_body"
    assert issues("1 Introduction\n2 " + alias) == "insufficient_body"


@pytest.mark.parametrize("mode", ["numbered", "gap", "table", "margin_table", "reversed"])
def test_only_a_complete_separate_margin_sequence_is_removed(mode):
    with pymupdf.open(stream=manuscript(margin=mode), filetype="pdf") as doc:
        pages = [page.get_text() for page in doc]
        cleaned = source_quality._swsc_pages(doc, pages)
        if mode == "numbered":
            for i, (page, expected) in enumerate(zip(pages, cleaned)):
                lines = page.splitlines(keepends=True)
                assert expected == "".join(line for j, line in enumerate(lines)
                                           if not (j and lines[j - 1].startswith("Measured ") and line.strip().isdigit()))
                assert expected.endswith(f"777\nTable 1. Observations\n{i + 1}\n")
        else:
            assert pages == cleaned


def test_truncated_upload_and_pending_publisher(tmp_path, downloads, monkeypatch):
    row = dict(PAPER, source_id="jswsc")
    material = SummarySourceMaterial(**PAPER)
    session = WeeklyChrome(tmp_path)
    monkeypatch.setattr(session, "_download", lambda *args: manuscript().split(b"%%EOF")[0])
    assert session.upgrade(row, material, HTTPClient()) is material
    result = session.results[DOI]
    assert result["reason"] == "invalid_pdf" and result["action"]["source_id"] == "jswsc"
    assert not cached_material(tmp_path, DOI, TITLE)


def test_old_swsc_extraction_is_checked_again_without_overwriting_the_pdf(tmp_path, downloads):
    from sciencemonitor.article_source_cache import _verify_pdf
    raw = manuscript()
    (downloads / "swsc290456.pdf").write_bytes(raw)
    job = dict(run_id="a"*32, status="partial", run_stats=dict(manual_pdfs=[PAPER]))
    assert not WeeklyPDFInbox().match(tmp_path, job)["pending"]
    record = cached_material(tmp_path, DOI, TITLE)
    expected = record["scientific_text"]
    assert record.pop("swsc_layout") == 1
    record["scientific_text"] += "\n22\n"
    assert not _verify_pdf(dict(record, pdf_sha256="0" * 64))
    assert _verify_pdf(record) and record["scientific_text"] == expected
    assert (downloads / "swsc290456.pdf").read_bytes() == raw
