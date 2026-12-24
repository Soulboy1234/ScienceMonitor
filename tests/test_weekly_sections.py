"""Only full citation structures prove a reference-only interval."""
import json
import pytest
from sciencemonitor.analysis_capacity import IncompleteAnalysis, prepare_source, split_source, valid_chunk_coverage
from sciencemonitor.run_events import RunEvents
from sciencemonitor.source_sections import source_sections
from tests.test_analysis_capacity import fake_engine
from tests.test_scope_coverage_round2 import long_results

JOINED = ("Smith, J. (2020). Synthetic test. Test Journal, 4(1), e2020AA000001. https://doi.org/10.1234/a "
          "Brown, B. (2021). Another test. Test Journal, 1(2), 5–6. https://doi.org/10.1234/b")
WEB = ("Lee, X. and Brown, B.: Synthetic test, Test J., 3, 21–25, https://doi.org/10.1234/a, 2021. a, b\n"
       "Smith, J.: Synthetic test, Test J., 2, 21–25, 2020. a\n"
       "Synthetic Agency: Sensor data, Synthetic Agency [data set], https://doi.org/10.1234/b, 2021a. a\n"
       "Li, C.: Synthetic catalogue, https://example.test/item (last access: 25 August 2020), 2020. a")


@pytest.mark.parametrize("entries", [JOINED, WEB])
def test_original_offsets_and_proof_survive_child_splits(entries):
    block = "References\n" + entries
    chunks = split_source(block, 128)
    assert len(chunks)>1 and ''.join(c["text"] for c in chunks) == block
    assert all(c["material_type"] == "references" and c["section_end"] == len(block) for c in chunks)
    assert source_sections(block+"\nAppendix\nNew measurements.")[1]["material_type"] == "scientific_or_unknown"


@pytest.mark.parametrize("entries", [JOINED.replace("Brown,", "We find a decrease. Brown,"),
    JOINED.replace("Another test.", "Another test. Density doubled."),
    JOINED.replace("Another test.", "Another test. Density doubled.").split(" https://doi.org/10.1234/a ")[-1],
    WEB.replace("Test J.,", "Density doubled. Test J.,"),
    JOINED + " We observed a change.", WEB.replace("Lee,", "Our results show a trend. Lee,"),
    WEB.replace("21–25, 2020", "volume unknown, 2020"), WEB.replace("a, b", "a, z"),
    WEB.replace("21–25, 2020", "21–25, 2020. a\nnew results, 2020"), WEB.replace("catalogue", "catalogue. Density doubled"),
    WEB + "\nUnknown text", WEB.replace("Brown,", "Brown showed a trend,")])
def test_reject_mixed_or_incomplete_blocks(entries):
    assert source_sections("References\n" + entries)[0]["material_type"] == "scientific_or_unknown"


def test_empty_selection_emits_a_sanitized_coverage_failure(tmp_path):
    engine,calls=fake_engine(tmp_path)
    engine._run_structured=lambda *args: calls.append(args) or {"facts":[]}
    events=[]
    with RunEvents(tmp_path, callback=events.append), pytest.raises(IncompleteAnalysis):
        prepare_source(engine,long_results(),"example","article",lambda x:x,{"schema":{}})
    [failure]=[e for e in events if e["operation"]=="analysis_coverage"]
    assert failure["status"]=="failed" and failure["failed_chunk"].startswith("chunk:0:")
    assert failure["reason_code"]=="empty_evidence" and failure["selection_attempts"]==len(calls)==2
    assert str(tmp_path) not in json.dumps(failure)


def test_current_metadata_cannot_reuse_a_stale_section_rule(tmp_path):
    engine,_=fake_engine(tmp_path)
    _,record=prepare_source(engine,long_results(),"example","article",lambda x:x,{"schema":{}})
    assert valid_chunk_coverage(record)
    record["chunks"][0]["section_rule"]="retired"
    assert not valid_chunk_coverage(record)
