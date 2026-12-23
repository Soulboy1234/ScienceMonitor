import json
from unittest.mock import Mock, patch

import pytest

from sciencemonitor import config_ui, config_ui_diagnostics as diagnostics
from sciencemonitor.config import data_root
from sciencemonitor.config_ui_page import render_page
from sciencemonitor.tag_candidates_store import record_candidates


def test_diagnostics_show_failures_only_on_authenticated_demand(tmp_path):
    doi = "10.1002/example"
    for folder, payload in (
        ("fulltext_attempts", dict(doi=doi, status="unavailable", title="T", reason_code="rate_limited",
                                    requests=[dict(host="api.example", operation="GET", reason_code="rate_limited")],
                                    source_url="https://example.org?token=PRIVATE")),
        ("analysis_manifests", dict(paper_id=doi, analysis_coverage="incomplete",
                                    chunks=[dict(status="failed", chunk_id="chunk:0", error="PRIVATE")],
                                    science_review=dict(status="conflict"))),
    ):
        directory = data_root(tmp_path) / folder
        directory.mkdir(parents=True, exist_ok=True)
        (directory / "good.json").write_text(json.dumps(payload))
        (directory / "broken.json").write_text("broken")
    record_candidates(tmp_path, ["风场/test"], doi=doi, title="T", source="test 1", context="summary")
    page = render_page(tmp_path, {}, {}, {}, {}, {}, ui_token="session")
    assert 'data-view="diagnostics"' in page and '/run-fulltext?token=session' in page
    assert doi not in page
    handler = Mock(path="/paper-diagnostics", headers={})
    config_ui._handle_get_request(handler, tmp_path, "session")
    handler._send_json.assert_not_called()
    handler.path += "?token=session"
    config_ui._handle_get_request(handler, tmp_path, "session")
    rows = handler._send_json.call_args.args[0]
    assert rows["papers"][0]["doi"] == doi
    assert rows["papers"][0]["failed"]
    assert rows["skipped"] == 2
    assert "PRIVATE" not in json.dumps(rows)
    assert all(key in json.dumps(rows) for key in ("rate_limited", "chunk:0", "conflict", "api.example"))
    assert rows["candidates"][0]["tag"] == "风场/test"
    assert "preferences" in rows


def test_ui_fulltext_validation_cancel_only_own_run_and_no_duplicate(tmp_path):
    with patch.object(diagnostics, "Popen") as child:
        child.return_value.poll.return_value = None
        with pytest.raises(ValueError):
            diagnostics.start_fulltext(tmp_path, "--help")
        child.assert_not_called()
        diagnostics.start_fulltext(tmp_path, "https://doi.org/10.1002/Foo")
        args = child.call_args.args[0]
        assert args[-4:] == ["fulltext", "--doi", "10.1002/foo", "--retry"]
        with pytest.raises(ValueError):
            config_ui._guard_no_conflicting_ui_task(tmp_path, "/run-report")
        with pytest.raises(ValueError):
            diagnostics.start_fulltext(tmp_path, "10.1002/foo")
        child.assert_called_once()
        with pytest.raises(ValueError):
            diagnostics.cancel_fulltext(tmp_path, "stale")
        child.return_value.terminate.assert_not_called()
        diagnostics.cancel_fulltext(tmp_path, diagnostics.fulltext_status(tmp_path)["run_id"])
        child.return_value.terminate.assert_called_once()
        child.return_value.poll.return_value = -15
        assert diagnostics.fulltext_status(tmp_path)["status"] == "cancelled"
        config_ui._guard_no_conflicting_ui_task(tmp_path, "/run-report")


def test_latest_successful_summary_cannot_hide_deep_read_failure_or_lost_quotes(tmp_path):
    from sciencemonitor.analysis_capacity import content_hash
    manifests = data_root(tmp_path) / "analysis_manifests"
    manifests.mkdir(exist_ok=True, parents=True)
    doi, quote = "10.1001/example", "The data show a decrease."
    base = dict(paper_id=doi, analysis_coverage="complete", source_hash=content_hash(quote), chunks=[])
    for kind, review in [("deep_read", {}), ("article", {"status":"quotes_located",
            "locations":[dict(index=1, start=0, end=len(quote), quote=quote, chunks=[])]})]:
        (manifests / f"{kind}.json").write_text(json.dumps(dict(base, analysis_kind=kind, science_review=review)))
    row = diagnostics.paper_diagnostics(tmp_path)["papers"][0]
    assert row["deep_read"]["science"] == "unknown" and row["failed"]
    assert row["analysis"]["locations"][0]["quote"] == quote
    assert row["analysis"]["source_hash"] == content_hash(quote)


def test_unauthenticated_post_cannot_start_or_cancel_doi(tmp_path):
    with patch.object(diagnostics, "Popen") as child:
        for path in ("/run-fulltext", "/cancel-fulltext"):
            handler = Mock(path=path, headers={})
            config_ui._handle_post_request(handler, tmp_path, "session")
            assert handler._send_html.call_args.kwargs["status"] == 403
        child.assert_not_called()
