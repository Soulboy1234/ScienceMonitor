"""Build the first draft from ordered writing slots. Verification comes afterwards."""
import re

from .llm_contracts import text_array

SKIP={"重":"重复","疑":"证据不足","略":"篇幅取舍"}
SENTENCE=re.compile(r"[^。！？；\n\r#<>\[\]`|｜]{4,168}")


def shape(facts):
    return text_array(len(facts),len(facts))


def assemble(facts, values, lead=""):
    """One physical slot per original span, including explicit omissions. Never shift a row."""
    body=lead.strip()
    if body and not body.endswith(("。","！","？")):
        body+="。"
    if not isinstance(values,list) or len(values)!=len(facts):
        values=[None]*len(facts)
    log={}
    for key,value in zip(facts,values):
        sentence=value.strip().removesuffix("。").strip() if isinstance(value,str) else ""
        span=None
        literal=re.sub(r"(?<=[A-Za-z0-9一-鿿 ])([<>])(?==?\s*[+−-]?(?:\d|\.\d))","≤",sentence)
        if sentence in SKIP:
            decision=SKIP[sentence]
        elif not SENTENCE.fullmatch(literal) or "://" in sentence or not re.search("[一-鿿]",sentence):
            decision="格式待核"
        elif sentence in body.split("。"):
            decision="重复"
        else:
            decision="写入"
            span=[len(body),len(body)+len(sentence)]
            body+=sentence+"。"
        log[key]=dict(decision=decision,span=span,source=[facts[key]["start"],facts[key]["end"]])
    return body,log


def compose(payload, facts):
    if not facts or not isinstance(payload,dict) or "fact_rows" not in payload or "writing_slots" in payload:
        return payload
    lead=payload.get("body")
    body,slots=assemble(facts,payload["fact_rows"],lead if isinstance(lead,str) else "")
    return dict(payload,body=body,writing_slots=slots)


def status(slot, located):
    if located is not None:
        return "已定位"
    decision=slot.get("decision")
    return "写后待核" if decision=="写入" else decision or "未定位"
