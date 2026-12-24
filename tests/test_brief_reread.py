from copy import deepcopy
import json
import pytest

from sciencemonitor import scientific_brief as brief
from sciencemonitor.analysis_capacity import IncompleteAnalysis
from sciencemonitor.llm_api_support import StructuredOutputParseError
from sciencemonitor.summary_coverage import reviewed_article
from tests.test_scientific_brief import FIELDS, SOURCE, local


def test_complete_draft_gets_contextual_reread_and_new_evidence(local, monkeypatch):
    engine, row, calls = local
    extra = "We used density profiles from a low-altitude probe in addition to accelerometer readings."
    row["abstract"] += " " + extra
    ask = engine._run_structured
    original = brief._catalog
    def model(prompt, schema, name, **kw):
        obj = ask(prompt, schema, name, **kw)
        if schema["name"] == "brief_extract":
            obj["结果"]["text"] = FIELDS["结果"]
            assert extra not in prompt
        if schema["name"] == "brief_reread":
            lines = json.loads(prompt.splitlines()[-1])
            key = next(int(i) for i, s in lines.items() if s == extra)
            obj["数据"] = dict(action="补充", refs=[key], text="低轨探测器密度廓线和加速度计读数")
        if schema["name"] == "brief_check":
            assert "低轨探测器密度廓线" in prompt and extra in prompt
        return obj
    monkeypatch.setattr(brief, "_catalog", lambda *args: {i:v for i,v in original(*args).items() if i<=5})
    monkeypatch.setattr(engine, "_run_structured", model)
    first = engine.analyze_article(row, 0)
    assert "低轨探测器" in first.body
    review = first.coverage["science_review"]
    assert review["reread"]["changed"] == ["数据"]
    assert reviewed_article(first.coverage, brief_source=row["abstract"])
    for key in ("title_review", "reread"):
        record = deepcopy(first.coverage)
        del record["science_review"][key]
        assert not reviewed_article(record)
    calls.clear()
    assert engine.analyze_article(row, 0).body == first.body and not calls


@pytest.mark.parametrize("label,quote,wrong", [
    ("数据", "Fluxes were rotated into mean field aligned (MFA) coordinates.", "使用MFA仪器观测电子通量"),
    ("结果", "The anisotropy declined at a distance of 45 solar radii.", "各向异性在45日心距离处降低"),
    ("结论", "The spectra at the impulsive peak suggest rapid heating.", "激波峰值期可能发生快速加热"),
    ("方法", "We computed the pitch angle of each electron.", "计算各电子的磁通角"),
    ("数据", "We employed a refractor for this survey.", "采用折反射望远镜进行巡查"),
])
def test_mistranslated_terms_cannot_pass_even_on_model_agreement(label, quote, wrong):
    assert not brief._candidate(dict(refs=[1], text=wrong), label, {1:dict(quote=quote)})


def test_rejected_rewrite_cannot_leak_or_revert_to_disputed_claim(local,monkeypatch):
    engine,row,_=local
    ask=engine._run_structured
    def model(prompt,schema,name,**kw):
        obj=ask(prompt,schema,name,**kw)
        if schema["name"]=="brief_extract":
            obj["结果"]["text"]=FIELDS["结果"]
        if schema["name"]=="brief_reread":
            obj["结果"]=dict(action="纠错",text="气温增加25%",refs=[4])
        if schema["name"]=="brief_check" and "结果" in obj:
            obj["结果"]=False
        return obj
    monkeypatch.setattr(engine,"_run_structured",model)
    note=engine.analyze_article(row,0)
    assert "气温" not in note.body and "25%" not in note.body and not reviewed_article(note.coverage)


def test_length_truncation_retries_in_task_without_swallowing_policy(local,monkeypatch):
    engine,row,_=local
    seen=[]
    ask=engine._run_structured
    def model(prompt,schema,name,**kw):
        if schema["name"]=="brief_reread":
            seen.append(prompt)
            if len(seen)==1:
                raise IncompleteAnalysis("cut") from StructuredOutputParseError("ollama_api","output_length_limit_or_incomplete","{")
        return ask(prompt,schema,name,**kw)
    monkeypatch.setattr(engine,"_run_structured",model)
    note=engine.analyze_article(row,0)
    assert reviewed_article(note.coverage) and len(seen)==2 and seen[0]!=seen[1]
    assert note.coverage["science_review"]["retries"]==["brief_reread"]
    def fail(*args,**kwargs):
        raise IncompleteAnalysis("endpoint changed") from ValueError("model changed")
    monkeypatch.setattr(engine,"_run_structured",fail)
    with pytest.raises(IncompleteAnalysis,match="endpoint changed"):
        engine.analyze_article(dict(row,doi="10.1000/other"),0)


def test_reread_cannot_reinstate_a_disputed_sentence_through_repairs(local, monkeypatch):
    engine,row,_=local
    ask=engine._run_structured
    def model(prompt,schema,name,**kw):
        if schema["name"]=="brief_focus":
            return {"数据":dict(text=FIELDS["数据"],refs=[2])}
        obj=ask(prompt,schema,name,**kw)
        if schema["name"]=="brief_reread":
            obj["数据"]=dict(action="纠错",text=FIELDS["数据"]+"。",refs=[2])
        return obj
    monkeypatch.setattr(engine,"_run_structured",model)
    note=engine.analyze_article(row,0)
    assert "数据" not in note.coverage["science_review"]["fields"]


def test_reread_new_ids_cannot_make_guessed_references_valid(local,monkeypatch):
    engine,row,_=local
    ask=engine._run_structured
    row["abstract"]+=" We also measured a different wind component."
    real=brief._catalog
    monkeypatch.setattr(brief,"_catalog",lambda *a:{i:v for i,v in real(*a).items() if i<=5})
    def model(prompt,schema,name,**kw):
        stage=schema["name"]
        if stage in ("brief_lookup","brief_focus"):
            return {"数据":dict(refs=[],text="")}
        obj=ask(prompt,schema,name,**kw)
        if stage in ("brief_extract","brief_repair") and "数据" in obj:
            obj["数据"]=dict(refs=[6],text="原文没有提供的加速度计读数")
        return obj
    monkeypatch.setattr(engine,"_run_structured",model)
    assert "原文没有提供" not in engine.analyze_article(row,0).body


@pytest.mark.parametrize("supported",[True,False])
def test_final_method_must_not_repeat_data_even_after_late_lookup(local,monkeypatch,supported):
    engine,row,calls=local
    ask=engine._run_structured
    def model(prompt,schema,name,**kw):
        stage=schema["name"]
        if stage=="brief_focus":
            assert "方法" in prompt and "compare disturbed intervals" in prompt
            return {"方法":dict(refs=[3],text=FIELDS["方法"])}
        if stage=="brief_check" and FIELDS["方法"] in prompt:
            assert list(schema["schema"]["properties"])==["方法"]
            return {"方法":supported}
        obj=ask(prompt,schema,name,**kw)
        if stage in ("brief_extract","brief_repair"):
            obj["方法"]=dict(text="",refs=[])
        if stage=="brief_lookup":
            obj["方法"]=dict(text=FIELDS["数据"],refs=[2])
        return obj
    monkeypatch.setattr(engine,"_run_structured",model)
    note=engine.analyze_article(row,0)
    assert note.body.count(FIELDS["数据"])==1
    assert (FIELDS["方法"] in note.body)==supported


def test_partial_cache_cannot_permanently_block_upgrade(local, monkeypatch):
    engine, row, calls = local
    ask = engine._run_structured
    def reject(prompt, schema, name, **kw):
        obj = ask(prompt, schema, name, **kw)
        if schema["name"] == "brief_check" and "数据" in obj:
            obj["数据"] = False
        return obj
    with monkeypatch.context() as patch:
        patch.setattr(engine, "_run_structured", reject)
        assert FIELDS["数据"] not in engine.analyze_article(row,0).body
    calls.clear()
    assert FIELDS["数据"] in engine.analyze_article(row,0).body
    assert any(s=="brief_reread" for s,_ in calls)


def test_targeted_context_looks_for_primary_inputs_and_conditions():
    from sciencemonitor.brief_reread import focus_targets
    fields = dict(数据=dict(text="用后续观测跟踪主任务结束后的变化"),
                  结果=dict(text="冬季白天扰动更强。"))
    reasons = focus_targets("Observations in summer and winter", SOURCE, fields)
    assert {"数据","结果"} <= reasons.keys()
    fields["数据"]["text"] = "使用主任务的粒子探测器及地基雷达同步观测。"
    fields["结果"]["text"] = "冬季白天和夏季夜间出现扰动。"
    assert not focus_targets("Observations in summer and winter", SOURCE, fields)


def test_retrieval_hints_must_distinguish_instrument_and_common_word():
    from sciencemonitor.brief_reread import hints
    assert "光谱仪" not in hints("We studied a gold coating on the detector.")
    assert "光谱仪" in hints("We used GOLD measurements.")


def test_coordinate_components_do_not_imply_instrument_and_unquoted_name_is_rejected():
    quote = "We transformed the measured components of the magnetic field into MFA coordinates."
    catalog = {1:dict(quote=quote)}
    assert not brief._candidate(dict(text="MFA获取磁场分量",refs=[1]), "数据", catalog)
    assert not brief._candidate(dict(text="依据XYZ探测器的磁场测量",refs=[1]), "数据", catalog)
    assert brief._candidate(dict(text="使用转换至MFA坐标系的磁场测量分量",refs=[1]), "数据", catalog)


def test_instrument_name_accepts_publication_typography():
    quote = "The AS‐ABC observatory collected the wind measurements."
    assert brief._candidate(dict(text="AS-ABC提供的风场测量记录", refs=[1]),"数据",{1:dict(quote=quote)})


def test_station_spelling_guard_also_covers_locations_without_station_suffix():
    source = "We used GPS data from a station at Riverton, near the coast."
    candidate = dict(text="使用位于河港的GPS接收机观测数据", refs=[1])
    assert not brief._candidate(candidate, "数据", {1:dict(quote=source)})
    assert brief._candidate(dict(text="Riverton站的GPS观测数据",refs=[1]),"数据",{1:dict(quote=source)})


def test_archive_site_description_is_not_a_measurement():
    from sciencemonitor.brief_reread import focus_targets
    fields = dict(数据=dict(text="良好的天气条件保证了观测的连续性。"))
    assert "数据" in focus_targets("Daily rainfall records", SOURCE, fields)
