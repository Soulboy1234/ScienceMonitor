"""A real summary must keep the audited sentence at the recorded source and body offsets."""
import copy

import pytest

from sciencemonitor import article_results as ar
from sciencemonitor.analysis_capacity import IncompleteAnalysis, ScientificConflict

PAPER="Results\nThe zonal wind increased to 29 m/s after midnight.\nThe measured vertical drift reached 32 m/s at sunrise."
LEAD="研究使用雷达观测。"


def sample():
    return {f"F{i}":dict(text=s,start=PAPER.index(s),end=PAPER.index(s)+len(s),
                          source_hash=ar.content_hash(PAPER)) for i,s in enumerate(PAPER.splitlines()[1:],1)}


def dummy(phase,fields,content):
    if phase=="draft":
        return {"P1":["午夜后纬向风增加至29 m/s","日出时垂直漂移为93 m/s"]}
    if phase=="rewrite":
        assert len(content)==1 and "32 m/s" in content["P1F2"]["原句"]
        return {"P1F2":"日出时垂直漂移达到32 m/s"}
    return {q:("错误" if "93" in row["主张"] else "支持")+"|"+next(iter(row["证据"]))+"|量值核对"
            for q,row in content.items()}


def apply(request=dummy):
    coverage={}
    payload=ar.finish(dict(body=LEAD),coverage,"Observations",PAPER,sample(),request)
    return dict(payload,coverage=coverage)


def test_repair_is_local_and_the_final_body_is_bound_to_its_source():
    result=apply()
    review=result["coverage"]["result_review"]
    assert review["protocol"]==ar.EDITION
    assert "32 m/s" in result["body"] and "93" not in result["body"] and LEAD in result["body"]
    assert ar.valid_cache(result,PAPER)
    assert not ar.valid_cache(dict(result,body="修改"+result["body"]),PAPER)
    assert not ar.valid_cache(result,"新"+PAPER)
    rows=review["claims"]
    assert len(rows)==3 and all(r["grade"]=="支持" for r in rows)
    assert [x["key"] for x in rows if x.get("revised")]==["F2"]
    assert result["body"][slice(*rows[-1]["span"])]=="日出时垂直漂移达到32 m/s"
    bad=copy.deepcopy(result)
    bad["coverage"]["result_review"]["claims"][-1]["refs"]=[[0,len(PAPER)+1]]
    assert not ar.valid_cache(bad,PAPER)


def test_wrong_confirmation_never_replaces_a_sentence():
    def reject(phase,fields,content):
        if phase=="confirm":
            return {q:"支持|E64|借错原句" for q in fields}
        return dummy(phase,fields,content)
    with pytest.raises(ScientificConflict):
        apply(reject)


def test_missing_or_incomplete_structure_is_not_an_audited_result():
    with pytest.raises(IncompleteAnalysis):
        apply(lambda *args: {"P1":["不完整"]})
    with pytest.raises(IncompleteAnalysis):
        apply(lambda phase,*args: {} if phase=="audit" else dummy(phase,*args))


def test_literal_source_and_scope_are_both_checked():
    def bad(phase,fields,content):
        if phase=="draft":
            return {"P1":["午夜后纬向风增加至29 m/s","日出时垂直漂移达到32 m/s"]}
        if phase=="audit":
            return {q:"支持|E999|疑似匹配" for q in fields}
        if phase=="rewrite":
            return {q:"" for q in fields}
        return dummy(phase,fields,content)
    review=apply(bad)["coverage"]["result_review"]
    assert review["issues"] and all(x["grade"]=="编号待核" for x in review["claims"])




def test_activation_requires_local_full_text():
    from types import SimpleNamespace
    configs=dict(local_ollama_only=True)
    e=SimpleNamespace(provider="ollama_api",config=configs)
    assert not ar.enabled(e,"")
    assert not ar.enabled(e,"a"*1000)
    assert ar.enabled(e,"a"*1001)
    e.provider="codex_local"
    assert not ar.enabled(e,"a"*1001)



def test_result_wire_matches_the_single_paper_protocol(monkeypatch):
    from sciencemonitor import llm_api_support as api
    def capture(url,payload,timeout,**kwargs):
        assert payload["messages"]==[{"role":"user","content":"original request"}]
        assert payload["format"]==schema["schema"] and payload["options"]["seed"]==31
        assert payload["options"]["temperature"]==0 and payload["think"] is False
        assert timeout==800 and payload["keep_alive"]=="5m"
        return {"model":"local","message":{"content":'{"Q1":"ok"}'},"done":True,"done_reason":"stop"}
    monkeypatch.setattr(api,"local_chat",capture)
    schema=ar.structured_schema("result_audit",{"Q1":ar.TEXT})
    config=dict(model="local",think=False,timeout_seconds=800,keep_alive="5m")
    assert api.run_ollama_structured(config,"original request",schema,request_name="result_audit_test").payload=={"Q1":"ok"}


def test_real_engine_cache_retains_the_review_and_invalidates_old_contract(tmp_path,monkeypatch):
    import json
    from sciencemonitor.llm import AnalysisEngine
    monkeypatch.setattr("sciencemonitor.task_model.installed_digest",lambda *args:"local-model")
    (tmp_path/"config").mkdir()
    settings=dict(provider="ollama_api",local_ollama_only=True,ollama_api=dict(model="local"))
    (tmp_path/"config/analysis.json").write_text(json.dumps(settings))
    engine=AnalysisEngine(tmp_path)
    calls=[]
    source=("Observation details from independent stations. "*26)+"\n"+PAPER
    row=dict(title="Wind analysis",doi="10/verified",abstract="",summary_full_text=source,
             source_name="",topic_labels="",authors="",published_date="")
    def generate(prompt,schema,name,**options):
        stage=schema["name"]
        calls.append(stage)
        if stage=="article_analysis":
            assert ar.RULES["lead"] in prompt
            return dict(body=LEAD,tags=[],supplement="",recommendation="",chinese_title="风速",
                        one_sentence="测量结果",evidence_quotes=[PAPER.splitlines()[1]])
        if stage=="result_draft":
            return {"P1":["午夜后纬向风增加至29 m/s" if "29 m/s" in line else "日出时垂直漂移达到32 m/s"
                          for line in json.loads(prompt.splitlines()[-1])["P1"].splitlines() if line.startswith("[F")]}
        if stage=="result_audit":
            return dummy("audit",None,json.loads(prompt.splitlines()[-1]))
        return {}
    monkeypatch.setattr(engine,"_run_structured",generate)
    monkeypatch.setattr(engine,"_normalize_tags",lambda *args:[])
    result=engine.analyze_article(row,0)
    assert "29 m/s" in result.body and "32 m/s" in result.body
    assert result.coverage["result_review"]["protocol"]==ar.EDITION
    assert "result_draft" in calls and "result_audit" in calls
    key=engine._article_cache_key(row)
    calls.clear()
    assert engine.analyze_article(row,0).body==result.body and not calls
    monkeypatch.setattr(ar,"SIGNATURE","another-version")
    assert key!=engine._article_cache_key(row)
