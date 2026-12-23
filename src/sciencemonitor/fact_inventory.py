"""Extract citable findings before generation. Numeric traces alone never authorize a repair."""
import hashlib
import json
import re
from decimal import Decimal

from . import fact_writing as writing
from .claim_review import GRADES, evidence_spans, unit_mismatch, unresolved_dates
from .evidence_units import quantities, whole_numbers
from .llm_contracts import structured_schema
from .prompt_assets import prompt_requirement_lines

GUIDE = "\n".join(prompt_requirement_lines("fact_inventory.md"))
REVIEW = "\n".join(prompt_requirement_lines("fact_patch_review.md"))
RESULT = re.compile(r"\b(?:observ|measur|find|found|reduc|increas|decreas|compar|achiev|estimat|result|show|reveal|obtain|demonstrat|bias|agreement|exceed|accur|error|improv|reach|enhanc|signific|produc|efficien|deviat|validat)\w*", re.I)
CONTRAST = re.compile(r"without (?:altitude |any )?normali[sz]|normali[sz]\w*.{0,65}\bto \d+|(?:maximum|peak) \w+ward|RMSE|mean absolute error", re.I)
INTERVAL = re.compile(r"\b((?:19|20)\d\d) (?:through|to|and) ((?:19|20)\d\d)\b")
VALUE = re.compile(r"(?<![A-Za-z\d.+-])[+-]?\d+(?:\.\d+)?(?!\d|[.]\d)")
NEGATIVE = r"without (?:altitude |any )?normali[sz]"


def _sections(source):
    """A heading is evidence of prominence. The last pages may just be appendices."""
    pattern=r"(?im)^(?:\s*\d+[. ]*\s*)?(abstract|introduction|key points|plain language summary|results|(?:summary and |discussion and )?conclusions?|summary|appendix|acknowledg\w*|references)\b"
    return [(m.start(),m[1].lower()) for m in re.finditer(pattern,source)]


def _rank(s, section, amounts):
    norm=bool(re.search(r"normali[sz]e the .{0,35}\bto \d+|"+NEGATIVE,s,re.I))
    interval=bool(INTERVAL.search(s) and re.search(r"simulat|configur|experiment|model",s,re.I))
    metric=bool(re.search(r"\bRMSE\b|mean absolute error",s,re.I) and re.search(r"\d+\.\d+",s))
    if not (amounts or norm or interval or metric):
        return 0
    def has(pattern):
        return bool(re.search(pattern,s,re.I))
    finding=has(r"we (?:find|found|observ|show|obtain|estimat|conclude)|our (?:results|measurements)|across the whole|simulated results")
    change=has(r"maximum|minimum|decrease|increase|whereas|while|better than|below|closer|shifted|reduction|bias|baseline|peak|delay|not exceed")
    contrast=has(r"respectiv\w*|from .{1,35} to |(?:maximum|peak) \w+ward|does not|sharply |sharp (?:increase|decrease)|(?:increase|decrease)\w* (?:approximately )?to")
    time=has(r"\d{1,2}:\d\d\s*UT")
    noise=has(r"^(?:fig(?:ure)?[. ]|table |panel |\([a-z]\) )|(?:lower|upper) panel|colour-coded|shown in blue|\bquiet[- ]|[=].*[=].*[=]")
    method=has(r"\b(?:integrated|mapped|projected|calibrated|averaged).{0,72}\b(?:altitude|height|distance|field lines)|from an altitude")
    paired=has(r"whereas|compared with|(?:peak|maximum) \w+ward|while .{0,60}(?:only|minor|contrast)|sharply (?:increased|decreased)")
    shift=has(r"\b(?:increas|decreas)\w* (?:approximately )?to\b|approximat\w* .{0,12}closer")
    return (6 + 6*bool(RESULT.search(s)) + 7*change + 6*contrast + 4*time + 5*finding
            + 12*(section in ("abstract","key points")) + 6*("conclusion" in section or section=="summary")
            + 24*norm + 15*interval + 14*metric + 11*method + min(3,len(amounts))
            + 4*has(r"not exceed|better than|below|decrease to|maximum value|approximately to|delay is")
            + 3*has(r"(?<![A-Za-z])(?:observed|measured|reached|reaching|found)\b")
            + 9*paired + 6*shift + 9*has(r"\b(?:FoV|field of view|turn\w* \w+ward)\b")
            + 4*has(r"test[s]? |minimum.{1,65}minimum|contrast to|in contrast|whereas") + 6*has(r"\b(?:we (?:conducted|performed|speci[fﬁ]+i?ed)|to evaluate|test[s]? that we)\b")
            - 12*(noise and not (norm or paired)) - 6*has(r"\bquiet[- ]|\bpanels?\s+[a-z]\b") - 4*(len(s)>330 or s[0].isdigit()) - 8*has(r"\b(?:in previous|previously|published analysis)"))


def extract(source, budget=1750, limit=6):
    fingerprint = hashlib.sha256(source.encode()).hexdigest()
    if limit<=0 or budget<=0:
        return {}
    choices = []
    headings = _sections(source)
    for a,b in evidence_spans(source):
        s = source[a:b]
        if not 30<=len(s)<=500 or not whole_numbers(source,a,b) or not re.search(r"\d|without",s,re.I):
            continue
        if re.search(r"can be explored|future work|previous studies|https?://",s,re.I):
            continue
        if "et al." in s and not re.search(r"\b(?:we|our)\b",s,re.I):
            continue
        amounts = set(quantities(s))
        section=next((name for pos,name in reversed(headings) if pos<=a and a-pos<5000),"")
        score=_rank(s,section,amounts)
        if score>0 and source.count(s)==1:
            choices.append((-score,a,b,amounts))
    facts, seen, dimensions = {}, set(), {}
    while choices:
        def priority(row):
            score, start, _, values = row
            repeats = min((dimensions.get(v[:2],0) for v in values), default=0)
            return score+min(6,repeats*2), start
        choice = min(choices,key=priority)
        choices.remove(choice)
        _,a,b,amounts=choice
        s=source[a:b]
        key=f"F{len(facts)+1}"
        cost=len(json.dumps(f"[{key}] {s}",ensure_ascii=False).encode())+2
        if cost>budget or (amounts and amounts<=seen and not re.search(NEGATIVE,s,re.I)):
            continue
        facts[key]=dict(start=a,end=b,text=s,source_hash=fingerprint)
        budget-=cost
        seen.update(amounts)
        for dim in {v[:2] for v in amounts}:
            dimensions[dim]=dimensions.get(dim,0)+1
        if len(facts)>=limit:
            break
    return facts


def lines(facts):
    return "\n".join(f"[{k}] {v['text']}" for k,v in facts.items())


def _numbers(text):
    return {Decimal(m[0]) for m in VALUE.finditer(text.replace("−","-"))}


def _conditions(s, clause):
    if re.search(NEGATIVE,s,re.I) and not re.search(r"(?:未|不|没有|无).{0,8}(?:归一|折算|正规化)",clause):
        return False
    for en,zh in zip(("east","west","south","north"),"东西南北"):
        if re.search(en+r"ward(?!\s+(?:FoV|field of view))[^.;]{0,60}?\d+\s*m/s",s,re.I):
            if not re.search(rf"(?:向{zh}|{zh}向)(?!视场|观测方向)",clause):
                return False
    if re.search(r"normali[sz]\w*.{0,65}\bto \d+",s,re.I) and not re.search("归一|折算|正规化",clause):
        return False
    if re.search(r"\bRMSE\b",s) and not re.search(r"RMSE|均方根",clause,re.I):
        return False
    for left,right in re.findall(r"(?:从|由)\s*([−+-]?\d+(?:\.\d+)?).{0,9}?(?:到|至)\s*([−+-]?\d+(?:\.\d+)?)",clause):
        if left!=right and re.search(rf"(?<![\d.]){re.escape(right)}\s*\S{{0,5}}\s+to\s+{re.escape(left)}(?![\d.])",s,re.I):
            return False
    return True


def trace(body,fact):
    """A conservative single-sentence trace, separate from model entailment."""
    s=fact["text"]
    required=set(quantities(s))
    interval=INTERVAL.search(s)
    numbers=set(interval.groups()) if interval else set()
    if not required:
        numbers.update(re.findall(r"(?<![\d.])\d+\.\d+",s))
        numbers.update(re.findall(r"normali[sz]\w*.{0,65}?\bto (\d+(?:\.\d+)?)",s,re.I))
        if not numbers and not re.search(NEGATIVE,s,re.I):
            return None
    for m in re.finditer(r"[^。！？；\n]+",body):
        if required<=set(quantities(m[0])) and all(_numbers(n)<=_numbers(m[0]) for n in numbers) and _conditions(s,m[0]):
            return list(m.span())
    return None


def propose(source,facts,body,response):
    if not isinstance(response,str) or not body.strip():
        return None
    key,_,sentence=response.strip().partition("|")
    sentence=sentence.strip().removesuffix("。")
    f=facts.get(key.strip())
    if not f or "://" in sentence or not re.fullmatch(r"[^。！？；\n\r#<>\[\]`|｜]{6,124}",sentence) or not re.search("[一-鿿]",sentence):
        return None
    a,b,s=f["start"],f["end"],f["text"]
    if not (0<=a<b<=len(source) and source[a:b]==s and f["source_hash"]==hashlib.sha256(source.encode()).hexdigest()):
        return None
    if trace(body,f) is not None or trace(sentence,f) is None or sentence in body:
        return None
    if (_numbers(sentence)-_numbers(s) or set(quantities(sentence))-set(quantities(s))
            or unit_mismatch(s,sentence) or unresolved_dates(s,sentence)):
        return None
    return dict(id=key.strip(),start=a,end=b,text=sentence)


def merge(body,addition,grade,refs):
    if addition and grade=="支持" and refs==[[addition["start"],addition["end"]]]:
        return body+("" if body.rstrip().endswith(("。","！","？")) else "。")+addition["text"]+"。"
    return body



def prepare(source, schema):
    facts = extract(source)
    if not facts:
        return {}, ""
    schema["schema"]["properties"]["fact_rows"]=writing.shape(facts)
    schema["schema"]["required"].append("fact_rows")
    schema["schema"]["properties"]["fact_patch"]={"type":"string"}
    schema["schema"]["required"].append("fact_patch")
    return facts, "\n"+GUIDE+"\nbody 只写研究对象和方法的简短导语，fact_rows 逐项写出结果，程序将两者连接为一段正文。补句字段为 fact_patch。\n"+lines(facts)


def repair(payload, source, facts, request, conflicts):
    body=str(payload.get("body") or "")
    candidate=propose(source,facts,body,payload.get("fact_patch"))
    log=dict(original=body,proposed=candidate,applied=False)
    result=dict(payload,inventory_review=log)
    if not candidate or not request:
        return result
    key=candidate["id"]
    prompt=REVIEW+"\n"+json.dumps({key:facts[key]["text"],"补句":candidate["text"]},ensure_ascii=False)
    schema=structured_schema("fact_patch",{"id":{"type":"string"},"grade":{"type":"string","enum":GRADES},
                                           "reason":{"type":"string"}})
    reply=request(prompt,schema)
    if not isinstance(reply,dict) or reply.get("id")!=key or not isinstance(reply.get("reason"),str) or not reply["reason"].strip():
        return result
    log["verdict"]=reply
    revised=merge(body,candidate,reply.get("grade"),[[facts[key]["start"],facts[key]["end"]]])
    if revised!=body and not conflicts(dict(result,body=revised)):
        log["applied"]=True
        result["body"]=revised
    return result


def attributed(body,fact,slot,value):
    """An identical number elsewhere in the draft cannot rescue a misattributed row."""
    found=trace(body,fact)
    if not slot.get("span") or not found:
        return found,writing.status(slot,found)
    sentence=value.strip().removesuffix("。").strip() if isinstance(value,str) else ""
    if not sentence or body.count(sentence)!=1:
        return None,"改写待核"
    if trace(sentence,fact) is None:
        return None,"错位待核"
    start=body.index(sentence)
    return [start,start+len(sentence)],"已定位"


def report(facts, payload):
    audit=payload.get("inventory_review") or {}
    body=str(payload.get("body") or "")
    result,rows={},payload.get("fact_rows")
    for i,(k,f) in enumerate(facts.items()):
        slot=payload.get("writing_slots",{}).get(k,{})
        value=rows[i] if isinstance(rows,list) and i<len(rows) else None
        after,state=attributed(body,f,slot,value)
        result[k]=dict(start=f["start"],end=f["end"],source_hash=f["source_hash"],
                       before=trace(audit.get("original",body),f),after=after,slot=slot,
                       status=state)
    return result
