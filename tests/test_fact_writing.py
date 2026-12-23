"""Constraint rows are a first draft. The model cannot approve its own coverage."""
from hashlib import sha256

import pytest

from sciencemonitor import fact_inventory as fi, fact_writing as fw

SOURCE=("The measured response at the first site was delayed by 35 s.\n"
        "At the second site the recorded magnetic variation was −20 nT.\n"
        "At both sites winds reached 15 m/s in the westward direction.")
ROWS=["首站响应延迟35 s。","次站磁场变化为−20 nT","疑"]


def book():
    return {f"F{i}":dict(text=line,start=SOURCE.index(line),end=SOURCE.index(line)+len(line),
                          source_hash=sha256(SOURCE.encode()).hexdigest())
            for i,line in enumerate(SOURCE.splitlines(),1)}


def test_one_slot_per_row_and_no_control_words_in_text():
    facts=book()
    body,rows=fw.assemble(facts,ROWS)
    assert body=="首站响应延迟35 s。次站磁场变化为−20 nT。"
    assert rows["F3"]["decision"]=="证据不足" and rows["F3"]["span"] is None
    assert body[slice(*rows["F2"]["span"])]==ROWS[1]
    schema=fi.structured_schema("test",{"body":{"type":"string"}})
    inventory,prompt=fi.prepare(SOURCE,schema)
    shape=schema["schema"]["properties"]["fact_rows"]
    assert shape["minItems"]==shape["maxItems"]==len(inventory)
    assert "fact_rows" in prompt and "fact_rows" in schema["schema"]["required"]


@pytest.mark.parametrize("values",[None,ROWS[:2],ROWS+["略"],"支持",{"F1":ROWS[1]}])
def test_wrong_row_count_never_shifts_an_anchor(values):
    body,states=fw.assemble(book(),values,"比较两站数据。")
    assert body=="比较两站数据。" and all(r["decision"]=="格式待核" for r in states.values())


def test_invalid_mixed_rows_and_unwritten_slots_remain_visible():
    body,rows=fw.assemble(book(),["# 标题\n新结论","一。二。","略"])
    assert body=="" and [r["decision"] for r in rows.values()]==["格式待核","格式待核","篇幅取舍"]
    body,rows=fw.assemble(book(),[ROWS[0],ROWS[0],"重"])
    assert body==ROWS[0] and rows["F2"]["decision"]=="重复" and not rows["F2"]["span"]


def test_production_records_post_review_changes_and_checks_wrong_sign():
    facts=book()
    result=fw.compose(dict(body="比较两站记录。",fact_rows=ROWS),facts)
    assert result["body"].startswith("比较两站记录。首站响应")
    log=fi.report(facts,result)
    assert log["F1"]["status"]=="已定位" and log["F3"]["status"]=="证据不足"
    assert log["F2"]["after"] and not log["F3"]["after"]
    edited=fi.report(facts,dict(result,body="比较两站记录。次站磁场变化为20 nT。"))
    assert edited["F1"]["status"]=="写后待核" and not edited["F2"]["after"]
    assert fw.compose(result,facts)==result
    legacy={"body":"沿用旧格式。"}
    assert fw.compose(legacy,facts)==legacy
    assert fw.compose(legacy,{})==legacy


def test_no_empty_signature_or_claimed_coverage_without_a_trace():
    assert fw.status({},None)=="未定位"
    assert fw.status({"decision":"写入"},None)=="写后待核"
    assert fw.status({"decision":"重"},[0,8])=="已定位"
    assert fi.trace("任意一句话。",{"text":"We normalize the output to 210 km."}) is None
    assert fi.trace("已经归一化。",{"text":"We normalize the output to 210."}) is None
    assert fi.trace("已归一化至210。",{"text":"We normalize the output to 210."})






def test_full_article_materialization_before_audit_and_cache(tmp_path,monkeypatch):
    from tests.test_report_quality_regressions import engine_for_batch
    engine=engine_for_batch(tmp_path)
    source="Results\n"+("Sample fields were evaluated across sites. "*35)+"\n"+SOURCE
    row=dict(title="Site results",doi="10/site",abstract="",summary_full_text=source,
             source_name="",topic_labels="",authors="",published_date="")
    facts=fi.extract(source)
    calls=[]
    def generate(prompt,schema,name,**options):
        calls.append(schema["name"])
        if schema["name"]=="article_analysis":
            assert "fact_rows" in schema["schema"]["required"] and fi.lines(facts) in prompt
            return dict(body="比较两站记录。",tags=[],supplement="",recommendation="",chinese_title="观测",
                        one_sentence="测量结果",fact_patch="",evidence_quotes=[SOURCE.splitlines()[0]],
                        fact_rows=[ROWS[SOURCE.splitlines().index(f["text"])] for f in facts.values()])
        return {}
    monkeypatch.setattr(engine,"_run_structured",generate)
    monkeypatch.setattr(engine,"_normalize_tags",lambda *args:[])
    result=engine.analyze_article(row,0)
    assert "35 s" in result.body and "−20 nT" in result.body and "疑" not in result.body
    assert any(r["status"]=="证据不足" for r in result.coverage["fact_inventory"].values())
    assert "claim_audit" in calls
    calls.clear()
    assert engine.analyze_article(row,0).body==result.body and not calls




def test_row_with_a_swapped_measurement_cannot_claim_another_rows_coverage():
    facts=book()
    result=fw.compose(dict(body="",fact_rows=[ROWS[1],ROWS[0],"疑"]),facts)
    report=fi.report(facts,result)
    assert all(report[k]["status"]=="错位待核" for k in ("F1","F2"))
    assert all(report[k]["after"] is None for k in ("F1","F2"))
    assert report["F3"]["status"]=="证据不足"


def test_audit_rewrite_is_relocated_by_sentence_not_by_stale_offset():
    facts=book()
    result=fw.compose(dict(body="",fact_rows=ROWS),facts)
    result["body"]="对比分析表明，"+result["body"]
    row=fi.report(facts,result)["F2"]
    assert row["status"]=="已定位"
    assert result["body"][slice(*row["after"])]==ROWS[1]
    assert row["after"]!=row["slot"]["span"]
