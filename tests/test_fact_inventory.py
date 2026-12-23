"""Deterministic fixtures only. The independent archive is never used in unit tests."""
import pytest
from sciencemonitor import fact_inventory as fi

SOURCE = ("Results\nThe northward speed reached 85 m/s at the first station.\n"
          "The second test showed a decrease from 33 nT to 15 nT at noon.\n"
          "References\nA third test reported a decrease to 14 nT at noon.")
BODY = "第二次试验中午磁场从33 nT降到15 nT。"


def test_unique_spans_skip_bibliography_and_detect_same_sentence():
    facts = fi.extract(SOURCE)
    assert len(facts)==2
    assert all(SOURCE[f["start"]:f["end"]]==f["text"] for f in facts.values())
    assert sum(fi.trace(BODY,f) is not None for f in facts.values())==1
    assert all(fi.trace("测得33 nT。另有15 nT。",f) is None for f in facts.values())
    assert all(fi.trace("实测从15 nT升至33 nT。",f) is None for f in facts.values())


def plan(body=BODY, text="首站向北速度达85 m/s。"):
    facts=fi.extract(SOURCE)
    key=next(k for k,f in facts.items() if "85" in f["text"])
    return fi.propose(SOURCE,facts,body,key+"|"+text)


@pytest.mark.parametrize("text",["首站向南速度达85 m/s。","首站向北速度达85 km/s。","向北85 m/s，另有4组。","向北85 m/s。另一个结果。",
                                  "向北85 m/s [可疑](URL)", "向北85 m/s\n新结论"])
def test_repair_is_not_free_form(text):
    assert plan(text=text) is None


def test_append_requires_bound_support_and_preserves_draft():
    candidate=plan()
    assert candidate
    x=(candidate["start"],candidate["end"])
    assert fi.merge(BODY,candidate,"支持",[list(x)])==BODY+"首站向北速度达85 m/s。"
    assert fi.merge(BODY,candidate,"支持",[[0,15]])==BODY
    assert fi.merge(BODY,candidate,"材料不足",[list(x)])==BODY
    assert plan(BODY+"首站向北速度85米每秒。") is None
    assert fi.propose(SOURCE+" ",fi.extract(SOURCE),BODY,candidate["id"]+"|首站向北速度85 m/s。") is None
    assert fi.propose(SOURCE,fi.extract(SOURCE),BODY,"F99|首站向北速度85 m/s。") is None



def test_separate_review_and_conflict_veto():
    schema=fi.structured_schema("test",{"body":{"type":"string"}})
    facts,guide=fi.prepare(SOURCE,schema)
    assert "F1" in guide and "fact_patch" in schema["schema"]["required"]
    key=plan()["id"]
    payload=dict(body=BODY,fact_patch=key+"|首站向北速度达85 m/s。")
    def vote(prompt,schema):
        assert schema["name"]=="fact_patch" and facts[key]["text"] in prompt
        return dict(id=key,grade="支持",reason="方向速度吻合")
    for check,verdict in [(lambda p:["冲突"],vote),(lambda p:[],lambda *args:{}),
                          (lambda p:[],lambda *args:dict(id="F7",grade="支持",reason="吻合"))]:
        assert fi.repair(payload,SOURCE,facts,verdict,check)["body"]==BODY
    result=fi.repair(payload,SOURCE,facts,vote,lambda p:[])
    record=fi.report(facts,result)
    assert not record[key]["before"] and record[key]["after"] and payload["body"]==BODY
    assert result["inventory_review"]["original"]==BODY


def test_no_inventory_is_no_schema_change():
    schema=fi.structured_schema("test",{"body":{"type":"string"}})
    assert fi.prepare("Only general discussion.",schema)==({},"")
    assert schema["schema"]["required"]==["body"]



def test_real_engine_routes_patch_through_verifier_and_later_audit(tmp_path,monkeypatch):
    from tests.test_report_quality_regressions import engine_for_batch
    engine=engine_for_batch(tmp_path)
    source=SOURCE.replace("Results\n","Results\n"+("Independent trajectories were evaluated. "*36)+"\n")
    row=dict(title="Wind results",doi="10/test",abstract="",summary_full_text=source,
             source_name="",topic_labels="",authors="",published_date="")
    facts=fi.extract(source)
    key=next(k for k,r in facts.items() if "85" in r["text"])
    calls=[]
    def generate(prompt,schema,name,**options):
        calls.append(schema["name"])
        if schema["name"]=="article_analysis":
            assert "fact_patch" in schema["schema"]["required"] and fi.lines(facts) in prompt
            return dict(body=BODY,tags=[],supplement="",recommendation="",chinese_title="风",one_sentence="测风",
                        fact_patch=key+"|首站向北速度达85 m/s。",evidence_quotes=[facts[key]["text"]])
        if schema["name"]=="fact_patch":
            return dict(id=key,grade="支持",reason="对应同一测站")
        return {}
    monkeypatch.setattr(engine,"_run_structured",generate)
    monkeypatch.setattr(engine,"_normalize_tags",lambda *args:[])
    result=engine.analyze_article(row,0)
    assert result.body==BODY+"首站向北速度达85 m/s。"
    assert calls.index("article_analysis")<calls.index("fact_patch")<calls.index("claim_audit")
    assert all(item["after"] for item in result.coverage["fact_inventory"].values())
    calls.clear()
    assert engine.analyze_article(row,0).body==result.body and not calls


def test_checklist_matches_units_only_within_the_same_sentence_and_tracks_absence():
    text="The trials without altitude normalization yielded an independent control."
    fact=fi.extract(text)["F1"]
    assert fi.trace("实施高度归一化。",fact) is None
    assert fi.trace("另作未归一化对照。",fact)





@pytest.mark.parametrize(("printed","expanded"), [
    ("∼31 and ∼87 nT","31 nT 87 nT"),("0.63 and 1.77 mVm−1","0.63 mV/m 1.77 mV/m"),
    ("−2.5 × 10^4 m","-25 km"),("4.2×10^−3 V","4.2 mV")])
def test_compact_measurements(printed,expanded):
    assert list(fi.quantities(printed))==list(fi.quantities(expanded))


@pytest.mark.parametrize("s",["on 17:41 and 33 nT", "in 2004 and 33 nT",
                              "case 4 and 33 nT","Fig. 3 and 33 nT","3 s and 33 nT"])
def test_time_label_year_and_case_do_not_become_magnetic_measurements(s):
    expected=[("s","",3)] if s=="3 s and 33 nT" else []
    assert list(fi.quantities(s))==expected+list(fi.quantities("33 nT"))


def test_exponent_cannot_be_read_as_independent_length():
    text="The simulation estimated 3.8 × 10^6 m from the centre."
    assert not fi.whole_numbers(text,text.index("6 m"),len(text))
    assert not set(fi.quantities(text)) & set(fi.quantities("6 m"))
    assert not set(fi.quantities("3.8 × 106 m")) & set(fi.quantities("106 m 3800 km"))
    density=set(fi.quantities("B=2×10^5 m^-3"))
    assert density=={("m-3","",200000)}
    assert density.isdisjoint(fi.quantities("5 m 200000 m 3 m"))
