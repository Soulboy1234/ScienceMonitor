"""Re-select invalid sections from their members, preserving verified evidence."""
from dataclasses import replace
from datetime import date
import json
from unittest.mock import patch

import pytest

from sciencemonitor.report_evidence import evidence_catalog
from sciencemonitor.reporting_support import report_topic_memberships
from tests.test_report_evidence import claim_for, materials
from tests.test_report_quality_regressions import engine_for_batch
from tests.test_weekly_admission import reviewed_notes

DAY = date(2026, 12, 24)


@pytest.mark.parametrize("section", ["journal", "topic"])
@pytest.mark.parametrize("cached", [True, False])
def test_retry_only_failed_group_and_cache_verified_merge(tmp_path, cached, section):
    engine = engine_for_batch(tmp_path)
    first, second, other = materials()[:3]
    notes = reviewed_notes(engine, [first, second, replace(other, row={**other.row, "source_name": "Science"})])
    verified = dict(section="overview", claims=[claim_for(other)])
    bad = dict(topic_insights=[], evidence_sections=[verified])
    if section == "topic":
        label = next(iter(report_topic_memberships(notes)))
        bad["topic_insights"] = [dict(label=label, paper_indices=[1, 3], summary="foreign paper")]
    else:
        bad["evidence_sections"].append(dict(section="journal:JGR.SP", claims=[claim_for(other)]))
    part = dict(claims=[claim_for(first)], work_implication=[])
    read = engine._read_json_cache
    def cache(namespace, key):
        return bad if cached and namespace == "reports" else read(namespace, key)
    with patch.object(engine, "_read_json_cache", side_effect=cache), \
         patch.object(engine, "_run_structured", side_effect=[part] if cached else [bad, part]) as generate:
        answer = engine.analyze_report(DAY, notes)
    assert generate.call_count == (1 if cached else 2)
    prompt, schema, _ = generate.call_args.args
    assert schema["name"] == "report_section_claims"
    assert json.loads(prompt.split("\n", 1)[1])["papers"] == evidence_catalog(notes[:2])["papers"]
    assert answer.evidence_sections["overview"] == verified["claims"] and not answer.batch_diagnostics
    if section == "topic":
        assert answer.topic_insights[0].label == label and answer.topic_insights[0].claims == part["claims"]
    else:
        assert answer.evidence_sections["journal:JGR.SP"] == part["claims"]
    with patch.object(engine, "_run_structured") as extra:
        assert engine.analyze_report(DAY, notes).evidence_sections == answer.evidence_sections
        extra.assert_not_called()


@pytest.mark.parametrize("empty", [True, False])
def test_failed_retry_never_caches_or_loses_other_sections(tmp_path, empty):
    engine = engine_for_batch(tmp_path)
    first, other = materials()[:2]
    notes = reviewed_notes(engine, [first, replace(other, row={**other.row, "source_name": "Science"})])
    bad = dict(topic_insights=[], evidence_sections=[dict(section="overview", claims=[claim_for(other)]),
        dict(section="journal:JGR.SP", claims=[claim_for(other)])])
    failed = dict(claims=[] if empty else [claim_for(other)], work_implication=[])
    with patch.object(engine, "_run_structured", side_effect=[bad, failed]) as generate, \
         patch.object(engine, "_write_json_cache") as save:
        answer = engine.analyze_report(DAY, notes)
    assert generate.call_count == 2 and answer.evidence_sections == {"overview": [claim_for(other)]}
    assert any(issue.get("fallback") for issue in answer.batch_diagnostics)
    save.assert_not_called()


def test_mixed_known_and_unknown_groups_do_not_expand_retry_or_hide_unresolved_failure(tmp_path):
    engine = engine_for_batch(tmp_path)
    first, other = materials()[:2]
    notes = reviewed_notes(engine, [first, replace(other, row={**other.row, "source_name": "Science"})])
    bad = dict(topic_insights=[], evidence_sections=[
        dict(section="journal:JGR.SP", claims=[claim_for(other)]),
        dict(section="journal:unknown", claims=[claim_for(first)])])
    part = dict(claims=[claim_for(first)], work_implication=[])
    with patch.object(engine, "_read_json_cache", return_value=bad), \
         patch.object(engine, "_run_structured", return_value=part) as generate, \
         patch.object(engine, "_write_json_cache") as save:
        answer = engine.analyze_report(DAY, notes)
    generate.assert_called_once()
    assert generate.call_args.args[1]["name"] == "report_section_claims"
    assert answer.evidence_sections == {"journal:JGR.SP": part["claims"]}
    assert [i["section"] for i in answer.batch_diagnostics if i["fallback"]] == ["journal:unknown"]
    save.assert_not_called()


def test_empty_group_has_no_second_request_or_report_cache(tmp_path):
    engine = engine_for_batch(tmp_path)
    note = replace(materials()[0], one_sentence="长句。" * 200, body="长正文。" * 200)
    notes = reviewed_notes(engine, [note])
    bad = dict(topic_insights=[], evidence_sections=[dict(section="journal:JGR.SP", claims=[claim_for(materials()[1])])])
    with patch.object(engine, "_run_structured", return_value=bad) as generate, \
         patch.object(engine, "_write_json_cache") as save:
        answer = engine.analyze_report(DAY, notes)
    generate.assert_called_once()
    assert not answer.evidence_sections and any(i.get("fallback") for i in answer.batch_diagnostics)
    save.assert_not_called()


def test_conflicting_topic_id_does_not_redirect_retry_to_other_members(tmp_path):
    from sciencemonitor.report_evidence import topic_id
    engine = engine_for_batch(tmp_path)
    notes = reviewed_notes(engine, materials()[:4])
    (label, indices), (other, foreign) = report_topic_memberships(notes).items()
    members = [notes[index - 1] for index in indices]
    expected = evidence_catalog(members)["papers"]
    bad = dict(evidence_sections=[], topic_insights=[dict(
        label=label, paper_indices=indices, summary="", topic_id=topic_id(other),
        member_ids=list(expected), claims=[claim_for(notes[foreign[0] - 1])])])
    part = dict(claims=[claim_for(members[0])], work_implication=[])
    with patch.object(engine, "_run_structured", side_effect=[bad, part]) as generate:
        answer = engine.analyze_report(DAY, notes)
    assert json.loads(generate.call_args.args[0].split("\n", 1)[1])["papers"] == expected
    assert [(t.label, t.claims) for t in answer.topic_insights] == [(label, part["claims"])]
