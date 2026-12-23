"""Check both fixture policies using synthetic temporary files only."""
import json
from types import SimpleNamespace

import pytest

from sciencemonitor import golden_eval, real_case_outputs


@pytest.fixture(params=["golden", "real"])
def comparison(request, tmp_path, monkeypatch):
    new = "第一行\n新文本\n"
    if request.param == "golden":
        for name in ("article_summary", "daily_report", "deep_read"):
            monkeypatch.setattr(golden_eval, f"_build_{name}_golden", lambda project: new)
        monkeypatch.setattr(golden_eval, "golden_eval_log_root", lambda project: tmp_path / "logs")
        fixture = tmp_path / "evals/golden/article_summary.md"
        folder = tmp_path / "logs"

        def run(**kwargs):
            items = golden_eval.run_golden_eval(tmp_path, **kwargs)
            assert [item.name for item in items] == ["article_summary", "daily_report", "deep_read"]
            return items[0]
    else:
        source = tmp_path / "synthetic.md"
        source.write_text(new, encoding="utf-8")
        metadata = tmp_path / "metadata.json"
        metadata.write_text(json.dumps(dict(case_id="sample",summary_source_kind="local_pdf_full_text",
                                            abstract_only=False, report_generated=False, deep_read_generated=False,
                                            science_status="quotes_located")))
        case = SimpleNamespace(passed=True, case_id="sample", summary_path=source, science_status="quotes_located",
                               abstract_only=False, source_kind="local_pdf_full_text",
                               report_path=None, deep_read_path=None, metadata_path=metadata)
        fixture = tmp_path / "fixtures/sample/summary.md"
        folder = tmp_path / "logs/sample/fixture_compare"

        def run(**kwargs):
            item, status = real_case_outputs.compare_real_case_fixtures(
                [case],
                fixture_root=tmp_path / "fixtures", log_root=tmp_path / "logs", **kwargs)
            assert status.artifact_name == "status"
            assert (item.case_id, item.artifact_name) == ("sample", "summary")
            return item

    actual = folder / "actual" / fixture.name
    diff = folder / "diffs" / fixture.with_suffix(".diff").name
    fixture.parent.mkdir(parents=True)
    diff.parent.mkdir(parents=True)
    diff.write_text("stale", encoding="utf-8")
    return SimpleNamespace(run=run, fixture=fixture, actual=actual, diff=diff,
                           text=new)


def test_missing_baseline_policy_and_stale_diff_cleanup(comparison):
    case = comparison
    item = case.run()
    assert (item.actual_path, item.fixture_path) == (case.actual, case.fixture)
    assert case.actual.read_text(encoding="utf-8") == case.text
    assert not item.passed and not item.updated
    assert item.message == "missing fixture"
    assert item.diff_path is None and not case.diff.exists()
    assert not case.fixture.exists()


def test_match_does_not_rewrite_existing_fixture(comparison):
    case = comparison
    case.fixture.write_text(case.text, encoding="utf-8")
    before = case.fixture.stat().st_mtime_ns
    item = case.run()
    assert item.passed and not item.updated and item.message == "matched fixture"
    assert case.fixture.stat().st_mtime_ns == before
    assert item.diff_path is None and not case.diff.exists()


def test_drift_preserves_fixture_and_emits_exact_diff_until_explicit_update(comparison):
    case = comparison
    previous = "第一行\n旧文本\n"
    case.fixture.write_text(previous, encoding="utf-8")
    item = case.run()
    assert not item.passed and not item.updated and item.message == "output drift detected"
    assert item.diff_path == case.diff
    assert case.fixture.read_text(encoding="utf-8") == previous
    assert case.actual.read_text(encoding="utf-8") == case.text
    assert case.diff.read_text(encoding="utf-8") == (
        f"--- {case.fixture}\n+++ {case.actual}\n@@ -1,2 +1,2 @@\n 第一行\n-旧文本\n+新文本\n")
    updated = case.run(update=True)
    assert updated.passed and updated.updated and updated.message == "updated fixture"
    assert case.fixture.read_text(encoding="utf-8") == case.text
    assert updated.diff_path is None and not case.diff.exists()
