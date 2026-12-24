import json
from copy import deepcopy

import pytest

from sciencemonitor.llm import AnalysisEngine
from sciencemonitor.summary_coverage import reviewed_article

SOURCE = ("We study the response of thermospheric density to magnetic storms. "
          "We use accelerometer observations from the polar satellite. "
          "We compare disturbed intervals with quiet intervals. "
          "Density increased by 25% during the main phase. "
          "These results suggest that the storm may enhance heating.")
FIELDS = dict(科学问题="磁暴期间热层密度如何变化", 数据="极轨卫星的加速度计观测",
              方法="比较扰动期与平静期", 结果="主相密度增加25%", 结论="磁暴可能增强加热")


@pytest.fixture
def local(tmp_path, monkeypatch):
    monkeypatch.setattr("sciencemonitor.task_model.installed_digest", lambda *a: "test-model")
    (tmp_path / "config").mkdir()
    cfg = dict(provider="ollama_api", local_ollama_only=True, ollama_api=dict(model="local"),
               article_summaries=dict(grounded_brief=True))
    (tmp_path / "config/analysis.json").write_text(json.dumps(cfg))
    engine = AnalysisEngine(tmp_path)
    calls = []
    row = dict(title="Storm response", doi="10.1000/brief", abstract=SOURCE,
               source_name="", topic_labels="", authors="", published_date="")
    def request(prompt, schema, name, **kw):
        stage = schema["name"]
        keys = schema["schema"]["properties"]
        calls.append((stage, list(keys)))
        if stage == "brief_focus":
            return {k: dict(refs=[], text="") for k in keys}
        if stage == "brief_title_review":
            return dict(faithful=True, title="")
        if stage == "brief_reread":
            return {k: dict(action="保留", refs=[], text="") for k in schema["schema"]["properties"]}
        if stage == "brief_check":
            return {k: True for k in keys}
        assert stage in ("brief_extract", "brief_repair", "brief_lookup")
        answer = {k: dict(refs=[i], text=v) for i, (k, v) in enumerate(FIELDS.items(), 1) if k in keys}
        if stage == "brief_extract":
            answer.update(chinese_title="磁暴期间的热层响应", tags=[])
            answer["结果"]["text"] = "主相密度增加85%"
        return answer
    monkeypatch.setattr(engine, "_run_structured", request)
    monkeypatch.setattr(engine, "_normalize_tags", lambda t: t)
    return engine, row, calls


def test_repairs_only_failed_field_rechecks_and_reuses(local):
    engine, row, calls = local
    result = engine.analyze_article(row, 0)
    from sciencemonitor.scientific_brief import read_fields
    assert list(read_fields(result.body)) == list(FIELDS)
    assert "85%" not in result.body and "25%" in result.one_sentence
    assert calls[-2:] == [("brief_repair", ["结果"]), ("brief_check", ["结果"])]
    assert reviewed_article(result.coverage)
    for loc in result.coverage["science_review"]["locations"]:
        assert SOURCE[loc["start"]:loc["end"]] == loc["quote"]
    calls.clear()
    assert engine.analyze_article(row, 0).body == result.body and not calls
    corrupt = deepcopy(result.coverage)
    corrupt["science_review"]["locations"][0]["quote"] = "x" * len(corrupt["science_review"]["locations"][0]["quote"])
    assert not reviewed_article(corrupt)


@pytest.mark.parametrize("key,admitted", [("方法", True), ("结果", False), ("科学问题", False)])
def test_rejected_claims_never_published(local, monkeypatch, key, admitted):
    engine, row, calls = local
    original = engine._run_structured
    def reject(prompt, schema, name, **kw):
        obj = original(prompt, schema, name, **kw)
        if schema["name"] == "brief_check" and key in obj:
            obj[key] = False
        return obj
    monkeypatch.setattr(engine, "_run_structured", reject)
    result = engine.analyze_article(row, 0)
    assert FIELDS[key] not in (result.body + result.one_sentence + result.recommendation)
    assert reviewed_article(result.coverage) == admitted
    assert "人工" not in result.supplement


def test_does_not_cite_reference_list(local):
    engine, row, calls = local
    row["abstract"] += "\nReferences\nSmith, A. (2020). Reversed values. doi:10.1000/test."
    result = engine.analyze_article(row, 0)
    assert reviewed_article(result.coverage)
    assert all(r["end"] <= len(SOURCE) for r in result.coverage["science_review"]["locations"])


def test_written_body_survives_parser_and_backlink(local):
    from sciencemonitor.article_summary_markdown import extract_summary_body, upsert_related_reports_section
    from sciencemonitor.summary_coverage import attach_analysis_metadata, read_summary_fields
    engine, row, calls = local
    result = engine.analyze_article(row, 0)
    text = "- _Citation_\n- " + result.body + "\n- 「补充信息」\n- 「关联报告」\n"
    text, meta = attach_analysis_metadata(text, result, None, ["信息来源/仅摘要"],
                                          result.body, result.one_sentence, result.recommendation)
    updated = upsert_related_reports_section(text, ["[[weekly]]"])
    assert extract_summary_body(updated) == result.body
    assert read_summary_fields(updated, extract_summary_body(updated))["body_hash"] == result.coverage["reviewed_hash"]
    assert meta["science_status"] == "quotes_located"
    assert not extract_summary_body("- _Citation_\n- 「补充信息」\n")


def test_pre_manifest_note_refreshes_with_brief_enabled(local):
    from sciencemonitor.summary_coverage import note_needs_reanalysis
    engine, row, calls = local
    path = engine.root / "old.md"
    path.write_text("- [DOI](https://doi.org/10.1000/brief)\n- 我的手写笔记。\n")
    assert not note_needs_reanalysis(path, engine.root, row=row, engine=engine)
    path.write_text("- _Citation_\n- 仅有旧稿。\n- 「补充信息」\n- 「文中引用」\n- 「好句子」\n----\n记录时间戳: 2024-01-01\n")
    assert note_needs_reanalysis(path, engine.root, row=row, engine=engine)


def test_optional_repair_failure_keeps_supported_fields(local, monkeypatch):
    from sciencemonitor.llm import AnalysisProviderTimeout
    engine, row, calls = local
    original = engine._run_structured
    def generate(prompt, schema, name, **kw):
        if schema["name"] == "brief_repair":
            raise AnalysisProviderTimeout("ollama_api", timeout_seconds=20, request_name=name)
        obj = original(prompt, schema, name, **kw)
        if schema["name"] == "brief_extract":
            obj["结果"]["text"] = FIELDS["结果"]
            obj["数据"]["refs"] = [99]
        return obj
    monkeypatch.setattr(engine, "_run_structured", generate)
    note = engine.analyze_article(row, 0)
    assert reviewed_article(note.coverage)
    assert FIELDS["数据"] not in note.body
    from sciencemonitor.summary_coverage import attach_analysis_metadata, note_needs_reanalysis
    note.coverage["note_contract"] = engine._article_cache_key(row)
    path = engine.root / "retry.md"
    path.write_text(attach_analysis_metadata("- _Citation_\n- " + note.body + "\n", note, None, [], note.body,
                                             note.one_sentence, note.recommendation)[0])
    assert not note_needs_reanalysis(path, engine.root, doi=row["doi"], row=row)
    assert note_needs_reanalysis(path, engine.root, doi=row["doi"], row=row, engine=engine)
    monkeypatch.setattr(engine, "_run_structured", original)
    assert FIELDS["数据"] in engine.analyze_article(row, 0).body


def test_serialized_direct_limit_forces_chunking(local, monkeypatch):
    engine, row, _ = local
    from sciencemonitor.analysis_capacity import IncompleteAnalysis
    row["summary_full_text"] = ("The instrument collected measurements of plasma density. " * 360)
    def chunks(*args):
        raise IncompleteAnalysis("used chunks")
    monkeypatch.setattr("sciencemonitor.analysis_capacity._prepare_chunks", chunks)
    with pytest.raises(IncompleteAnalysis, match="used chunks"):
        engine.analyze_article(row, 0)


def test_catalog_keeps_results_separate_from_brief(local):
    from types import SimpleNamespace
    from sciencemonitor.report_evidence import evidence_catalog
    engine, row, _ = local
    result = engine.analyze_article(row, 0)
    item = SimpleNamespace(row=row, body=result.body, tags=[], one_sentence=result.one_sentence)
    paper = next(iter(evidence_catalog([item])["papers"].values()))
    assert [r["text"] for r in paper["fragments"].values()] == [result.one_sentence]


def test_targeted_search_recovers_input_from_outside_initial_selection(local, monkeypatch):
    from sciencemonitor import scientific_brief as brief
    engine, row, calls = local
    original = engine._run_structured
    def generate(prompt, schema, name, **kw):
        stage = schema["name"]
        if stage == "brief_lookup":
            assert list(schema["schema"]["properties"]) == ["数据"]
            choices = json.loads(prompt.splitlines()[-1])
            ref = next(int(r) for r, s in choices.items() if "accelerometer" in s)
            return {"数据": {"text": FIELDS["数据"], "refs": [ref]}}
        obj = original(prompt, schema, name, **kw)
        if stage in ("brief_extract", "brief_repair"):
            obj["数据"] = {"text": "来自地面雷达网络", "refs": [998]}
        return obj
    monkeypatch.setattr(engine, "_run_structured", generate)
    monkeypatch.setattr(brief, "_catalog", lambda *a: {i: dict(start=l, end=r, quote=SOURCE[l:r])
                        for i, (l, r) in enumerate(brief.evidence_spans(SOURCE), 1) if i != 2})
    result = engine.analyze_article(row, 0)
    assert FIELDS["数据"] in result.body and "地面雷达" not in result.body
    assert calls[-1] == ("brief_check", ["数据"])
    assert reviewed_article(result.coverage)


def test_semantic_recheck_rejects_a_reversed_claim_even_if_digits_match(local, monkeypatch):
    engine, row, calls = local
    row["abstract"] = SOURCE.replace("Density increased", "Speed decreased")
    original = engine._run_structured
    def generate(prompt, schema, name, **kw):
        if schema["name"] == "brief_check":
            return {key:key != "结果" for key in schema["schema"]["properties"]}
        if schema["name"] == "brief_lookup":
            return {"结果": {"text": "主相速度增加25%", "refs": [4]}}
        obj = original(prompt, schema, name, **kw)
        if "结果" in obj and schema["name"] != "brief_reread":
            obj["结果"]["text"] = "主相速度增加25%"
        return obj
    monkeypatch.setattr(engine, "_run_structured", generate)
    result = engine.analyze_article(row, 0)
    assert not reviewed_article(result.coverage)
    assert "增加25%" not in result.body + result.one_sentence


def test_legacy_review_numbers_stay_in_the_record():
    from sciencemonitor.science_review import review_evidence
    payload = dict(body="研究使用极轨卫星观测。", evidence_quotes=[SOURCE.split(". ")[1]],
                   scope_review={"issues": ["C3 摘录待核", "C2 换序核查不一致"]})
    record = {}
    review_evidence(payload, SOURCE, record)
    assert "C3" in str(record["science_review"]["issues"])
    assert "C3" not in payload["supplement"] and "换序" not in payload["supplement"]


def test_long_paper_uses_result_at_end_and_distrusts_broken_top_level_cache(local, monkeypatch):
    from sciencemonitor.analysis_capacity import content_hash
    engine, row, calls = local
    full = SOURCE.split("Density increased")[0] + ("Instrument calibration is discussed in detail. " * 720)
    full += "Density increased by 25% during the main phase. These results suggest that the storm may enhance heating."
    row.update(summary_full_text=full, summary_source_kind="provided_pdf", abstract="We study storms.")
    stages = []
    def model(prompt, schema, name, **kwargs):
        stage = schema["name"]
        stages.append(stage)
        if stage == "brief_title_review":
            return dict(faithful=True, title="")
        if stage == "brief_reread":
            return {k: dict(action="保留", refs=[], text="") for k in schema["schema"]["properties"]}
        if stage == "source_chunk_evidence":
            items = json.loads(prompt.split("SOURCE_FRAGMENTS\n")[1])
            return {"facts": [{"category": "result", "fragment_id": items[-1]["fragment_id"]}]}
        if stage == "brief_check":
            return dict.fromkeys(schema["schema"]["properties"], True)
        assert stage == "brief_extract"
        catalog = json.loads(prompt.splitlines()[-1])
        keywords = ["study", "accelerometer", "quiet", "25%", "heating"]
        return dict(chinese_title="磁暴与大气", tags=[], **{
            key: dict(text=text, refs=[next(int(i) for i, v in catalog.items() if word in v)])
            for (key, text), word in zip(FIELDS.items(), keywords)
        })
    monkeypatch.setattr(engine, "_run_structured", model)
    first = engine.analyze_article(row, 0)
    assert reviewed_article(first.coverage) and stages.count("source_chunk_evidence") >= 2
    assert first.coverage["source_hash"] == content_hash(full)
    assert first.coverage["science_review"]["locations"][-1]["start"] > 30_000
    stages.clear()
    assert engine.analyze_article(row, 0).body == first.body and not stages
    path = next((engine.cache_root / "articles").glob("*.json"))
    cached = json.loads(path.read_text())
    cached["coverage"]["chunks"][0]["status"] = "failed"
    path.write_text(json.dumps(cached))
    assert engine.analyze_article(row, 0).body == first.body
    assert stages == ["brief_extract", "brief_title_review", "brief_reread", "brief_check"]


@pytest.mark.parametrize("change", ["version", "count", "body", "field", "quote", "reference", "route"])
def test_wrong_brief_provenance_is_not_admitted(local, change):
    engine, row, _ = local
    record = engine.analyze_article(row, 0).coverage
    review = record["science_review"]
    if change == "version":
        review["brief"] = "outdated"
    elif change == "count":
        review["checked_claims"] = 4
    elif change == "body":
        record["reviewed_hash"] = "tampered"
    elif change == "field":
        review["fields"]["结果"]["text"] = "密度增加99%。"
    elif change == "quote":
        review["locations"][2]["start"] -= 1
    elif change == "reference":
        review["fields"]["数据"]["refs"] = [0]
    else:
        record["provider"] = "openrouter_api"
    assert not reviewed_article(record)


def test_simulation_inputs_are_looked_up_when_data_only_names_software(local, monkeypatch):
    engine, row, calls = local
    row["abstract"] = SOURCE.replace("We use accelerometer observations from the polar satellite.",
                                      "We use the hybrid simulation code for varying solar wind pressures.")
    original = engine._run_structured
    def generate(prompt, schema, name, **kw):
        if schema["name"] == "brief_lookup":
            assert list(schema["schema"]["properties"]) == ["数据"]
            choices = json.loads(prompt.splitlines()[-1])
            ref = next(int(r) for r, s in choices.items() if "pressures" in s)
            return {"数据": {"text": "模拟中改变太阳风压力", "refs": [ref]}}
        obj = original(prompt, schema, name, **kw)
        if schema["name"] in ("brief_extract", "brief_repair"):
            obj["数据"] = {"text": "采用三维混合模拟代码", "refs": [2]}
        return obj
    monkeypatch.setattr(engine, "_run_structured", generate)
    result = engine.analyze_article(row, 0)
    assert "模拟中改变太阳风压力" in result.body and "采用三维混合模拟代码" not in result.body
    assert reviewed_article(result.coverage)


@pytest.mark.parametrize("quote,wrong,correct", [
    ("The reconstructed series undersamples the original readings.",
     "重建采样频率与原始记录匹配", "重建序列相对于原始记录欠采样"),
    ("Data from the station at Woodhill, in a coastal valley, were analysed.",
     "使用木山站观测记录", "使用Woodhill站观测记录"),
])
def test_data_must_preserve_sampling_relation_and_station_identity(quote, wrong, correct):
    from sciencemonitor.scientific_brief import _candidate
    catalog = {1: dict(quote=quote)}
    assert not _candidate(dict(text=wrong, refs=[1]), "数据", catalog)
    assert _candidate(dict(text=correct, refs=[1]), "数据", catalog)


def test_lookup_prioritizes_inputs_used_in_simulation_over_instrument_capability():
    from sciencemonitor.scientific_brief import _candidate, _lookup
    prospect = "The orbital geometry will allow the spacecraft receiver to operate at high latitudes."
    actual = "We run cases with different solar wind conditions."
    assert not _candidate(dict(refs=[1], text="使用航天器接收机的观测数据"), "数据", {1: dict(quote=prospect)})
    def ask(prompt, schema):
        if schema["name"] == "brief_check":
            return {"数据": True}
        sentences = list(json.loads(prompt.splitlines()[-1]).values())
        assert sentences == [actual]
        return {"数据": {"refs": [1], "text": "模拟了不同太阳风条件"}}
    source = prospect + " " + actual
    found = _lookup("Wind conditions", source, ["数据"], {}, ask, 6300)
    assert found["数据"]["text"] == "模拟了不同太阳风条件。"


def test_station_original_spelling_is_checked_again_after_replacing_guessed_translation():
    from sciencemonitor.scientific_brief import _verify
    catalog = {1: dict(quote="We used the magnetic observations from the station at Woodhill, formerly Pinnacle.")}
    def ask(prompt, schema):
        assert schema["name"] == "brief_check"
        assert "Woodhill站的磁场观测" in prompt and "木山" not in prompt and "峰顶" not in prompt
        return {"数据": True}
    data = _verify({"数据": dict(refs=[1], text="木山站（原峰顶站）的磁场观测")}, ["数据"], catalog, ask)
    assert data["数据"]["text"] == "Woodhill站的磁场观测。"


def test_parameter_variation_requires_evidence_for_the_comparison():
    from sciencemonitor.scientific_brief import _candidate
    item = dict(refs=[1], text="模拟不同压力下的等离子体响应")
    assert _candidate(item, "数据", {1: dict(quote="We simulated plasma response for varying pressures.")})
    assert not _candidate(item, "数据", {1: dict(quote="We simulated plasma response for fixed pressure.")})


def test_data_lookup_includes_changed_simulation_inputs_and_needs_a_source_id():
    from sciencemonitor.scientific_brief import _lookup
    fixed = "We assume steady boundary conditions throughout a calculation."
    varied = "Our simulations use different magnetic field configurations."
    def ask(prompt, schema):
        if schema["name"] == "brief_check":
            return {"数据": True}
        refs = schema["schema"]["properties"]["数据"]["properties"]["refs"]
        assert refs["minItems"] == refs["maxItems"] == 1
        choices = json.loads(prompt.splitlines()[-1])
        ref = next(int(k) for k, text in choices.items() if text == varied)
        return {"数据": {"refs": [ref], "text": "模拟采用不同磁场构型"}}
    result = _lookup("Field modeling", fixed + " " + varied, ["数据"], {}, ask, 6300)
    assert result["数据"]["text"] == "模拟采用不同磁场构型。"
