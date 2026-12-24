"""Local attribution checks. Never infer corrections from numbers alone."""
import json
from collections import Counter
from copy import deepcopy
import re

from .evidence_units import quantities, whole_numbers
from .llm_contracts import structured_schema
from .prompt_assets import prompt_requirement_lines
from .source_sections import source_sections
from .verdict import LEVELS, reconcile, relation_issues

RULES = "\n".join(prompt_requirement_lines("claim_audit.md"))
GUIDE = "\n".join(prompt_requirement_lines("fact_binding.md"))
ROLES = ["模型版本","实验对象","数据分辨率","统计口径","方向与显著性","其他"]
PRIORITY = re.compile(r"分辨率|采样|提前量|版本|[A-Za-z]{2,}[-‐‑ ]?\d|算例|案例|对照|[一二三123]维|极性|显著|趋势")
CONTEXT = ((r"分辨率|采样|提前量",r"resolution|cadence|sampling|resampl|lead time|time step"),
           (r"版本|模型|[A-Za-z]{2,}[-‐‑ ]?\d",r"version|updated|upgrade|instead of|previous"),
           (r"算例|实验|案例|[一二三123]维|对照",r"experiment|case \d|test|example|baseline|dimensional"),
           (r"趋势|显著|极性",r"significant|trend|polarit"),
           (r"归一化|折算",r"normali[sz]"), (r"误差|偏差",r"error|RMSE|bias"),
           (r"模拟|仿真",r"simulat"), (r"观测|实测",r"observ|measur"),
           (r"下降|减[少小]|降低",r"decreas|reduc|lower"), (r"增加|升高|增至",r"increas|higher|rise"),
           *((rf"{cn}向|向{cn}",en+"ward") for cn,en in zip("东西南北",("east","west","south","north"))))
RISK = re.compile(r"\d|峰值|均值|误差|异常值|一致性|案例|算例|构型|业务|推广|应用于|可用于|采用|使用|验证了")
NUMBER = re.compile(r"[+−-]?\d+(?:\.\d+)?(?:[eE][+−-]?\d+)?")
TERMS = re.compile(r"[A-Z][A-Za-z0-9-]{1,}|\d+(?:\.\d+)?")
GRADES = ["支持","错误","缺限定","材料不足"]


def unit_mismatch(source, text):
    units = {"分钟":r"min(?:ute)?s?", "小时":r"h(?:(?:ou)?rs?)?", "秒":r"s(?:ec(?:ond)?s?)?"}
    for value, unit in re.findall(r"(?<![\d.])(\d+(?:\.\d+)?)\s*(分钟|小时|秒)",text):
        prefix = rf"(?<![\d.]){re.escape(value)}\s*[-‐‑]?\s*"
        matches = {u for u, p in units.items() if re.search(prefix+rf"(?:{p}\b|{u})",source,re.I)}
        if matches and unit not in matches:
            return True
    return False


def unresolved_dates(source,text):
    """Missing literal dates route to review. Never repair them by arithmetic."""
    missing=[]
    for m,d in sorted(set(re.findall(r"(?<!\d)(1[0-2]|0?[1-9])月(3[01]|[12]\d|0?[1-9])日",text))):
        month="Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()[int(m)-1]+r"[a-z]*\.?"
        day=rf"0?{int(d)}(?:st|nd|rd|th)?"
        if not re.search(rf"(?<!\d)(?:{month}\s+{day}|{day}\s+{month}|0?{int(m)}[-/月]0?{int(d)})(?!\d)",source,re.I):
            missing.append(m+"月"+d+"日")
    return missing


def risk_sentences(payload,source="", *, limit=None):
    groups = []
    for field in ("key_results","body","how","one_sentence_overview","one_sentence","reproducibility",
                  "final_conclusion","contribution","recommendation","relation_to_my_work","supplement","limitations"):
        items = []
        for m in re.finditer(r"(?:[^。！？；\n]|；(?=\s*(?:但|而|不过|然而|仅|未|除|其中)))+", str(payload.get(field) or "")):
            text = re.sub(r"^\s*(?:\d+[.、]\s+)?(?:(?:硬结论|次级结论|合理推论|需进一步研究讨论的结论)[:：]\s*)?", "", m[0]).strip()
            if len(text) >= 5 and (RISK.search(text) or PRIORITY.search(text)) and not re.search(r"^[#>*]|^.{0,8}[:：]$",text):
                items.append(dict(field=field,text=text,start=m.start()+m[0].index(text)))
        groups.append(sorted(items,key=lambda c:-len(RISK.findall(c["text"]))))
    chosen = [g[i] for i in range(max(map(len,groups))) for g in groups if i<len(g)]
    if source:
        chosen.sort(key=lambda c:not PRIORITY.search(c["text"]))
        chosen.sort(key=lambda c:not (unresolved_dates(source,c["text"]) or unit_mismatch(source,c["text"])))
    return {f"C{i}":v for i,v in enumerate(chosen[:limit],1)}


def _signals(text, draft=False):
    words=set(TERMS.findall(text))
    words.update(quantities(text))
    words.update(x.casefold() for x in re.findall(r"[A-Za-z]{2,}[-‐‑ ]?\d+(?:\.\d+)*",text))
    words.update(i for i,(cn,en) in enumerate(CONTEXT) if re.search(cn if draft else en,text,re.I))
    return words


def evidence_spans(source):
    """Offsets on the untouched source. Preserve decimals and keep adjacent results distinct."""
    for part in source_sections(source):
        if part["material_type"]=="references" or part["section"].lower() in {"references","bibliography","参考文献"}:
            continue
        start = part["start"]
        for stop in re.finditer(r"\n+|(?<!\bFig\.)(?<!\bet al\.)(?<=[.?!。])\s+(?=[A-Z(0-9])|(?<=[A-Za-z]\.)(?=[A-Z][a-z]{2})|\Z",part["text"]):
            end = part["start"] + stop.start()
            text = source[start:end]
            a,b = start + len(text)-len(text.lstrip()), start+len(text.rstrip())
            if b-a >= 12:
                if b-a <= 540:
                    yield a,b
                else:
                    for left in range(a,b-100,380):
                        yield left,min(left+540,b)
            start = part["start"] + stop.end()


def _measurements(text):
    # Keep a signed decimal as a unit even when comparing years, times and dimensionless metrics.
    return {s.rstrip("0").rstrip(".") if "." in s else s for s in
            re.findall(r"(?<![a-zA-Z\d.+-])[-+]?\d+(?:\.\d+)?",text.replace("−","-"))}


def _assignment(options, budget, weight):
    """Find a minimum-cost cover for each attainable subset of claim IDs."""
    paths={0:(0,())}
    for mask,(cost,pos) in sorted(options.items()):
        for covered,(used,path) in list(paths.items()):
            both=mask|covered
            if both==covered or cost+used>budget:
                continue
            if both not in paths or used+cost<paths[both][0]:
                paths[both]=(used+cost,path+(pos,))
    def objective(mask):
        return (sum(w for i,w in enumerate(weight) if mask & (1<<i)),mask.bit_count(),-paths[mask][0])
    return paths[max(paths,key=objective)][1]


def scope_evidence(source, claims, budget=12500, *, reserved=()):
    """Allocate whole source spans to different claims before adding secondary context."""
    passages={pos:_signals(source[slice(*pos)]) for pos in evidence_spans(source) if whole_numbers(source,*pos)}
    spans=list(passages)
    for (a,b),(c,d) in zip(spans,spans[1:]):
        if 0<=c-b<=3 and d-a<=350 and 0 in passages[c,d] and re.search(r"[A-Za-z]{2,}[-‐‑ ]?\d",source[a:b]):
            passages[a,d]=passages[a,b]|passages[c,d]
    counts=Counter(t for tokens in passages.values() for t in tokens)
    sizes={pos:len(json.dumps(source[slice(*pos)],ensure_ascii=False).encode())+12 for pos in passages}
    values={pos:_measurements(source[slice(*pos)]) for pos in passages}
    chosen={}
    def add(pos):
        nonlocal budget
        if pos in sizes and pos not in chosen and sizes[pos]<=budget:
            a,b=pos
            chosen[pos]=dict(start=a,end=b,text=source[a:b])
            budget-=sizes[pos]
    for pos in reserved:
        add(pos)
    masks=Counter()
    weight,rankings=[],[]
    for i,claim in enumerate(sorted(set(v["text"] for v in claims.values()))):
        tokens=_signals(claim,True)
        required={t for t in tokens if isinstance(t,tuple)}
        numbers=_measurements(claim)
        def score(pos):
            hits=passages[pos]&tokens
            strength=sum((6 if isinstance(t,tuple) else 2 if isinstance(t,int) else 1)/counts[t]
                         for t in sorted(hits,key=repr))
            return (required<=hits and numbers<=values[pos],required<=hits,
                    len(required&hits),len(numbers&values[pos]),strength,-sizes[pos] if hits else 0)
        ranking=sorted(passages,key=score,reverse=True)
        rankings.append(ranking)
        if i>=10 or not ranking:
            continue
        best=score(ranking[0])
        weight.append((4+min(len(required),3)+3*best[0]) if required else 3 if numbers else 1)
        for pos in ranking[:12]:
            value=score(pos)
            if value[:4]==best[:4] and value[4] and value[4]>=best[4]*0.68:
                masks[pos]|=1<<i
    options={}
    for pos,mask in masks.items():
        pair=(0 if pos in chosen else sizes[pos],pos)
        options[mask]=min(options.get(mask,pair),pair)
    for pos in _assignment(options,budget,weight):
        add(pos)
    for group in zip(*rankings):
        for pos in group:
            add(pos)
        if budget<35:
            break
    return {f"S{i}":chosen[k] for i,k in enumerate(sorted(chosen),1)}


def _batches(claims):
    """Keep the original and proposed edit in the same reverse review."""
    group = {}
    for key, item in claims.items():
        size = 2 if key.startswith("C") and "R"+key[1:] in claims else 1
        if len(group) + size > 7:
            yield group
            group = {}
        group[key] = item
    if group:
        yield group


def _evaluate(claims, passages, request, bind=False, repeat=False):
    string={"type":"string"}
    details=dict(role={**string,"enum":ROLES},span=string,quote=string) if bind else {}
    row=structured_schema("row", dict(**details,refs={"type":"array","maxItems":3,"items":{**string,"enum":list(passages)}},
        reason=string,decision={**string,"enum":GRADES},revision=string))["schema"]
    mode="先还原原文中的实际操作，逐一查找反证。只查证，不提出新的修改。\n" if bind and repeat else ""
    prompt=mode+RULES+"\n原文\n"+json.dumps({k:v["text"] for k,v in passages.items()},ensure_ascii=False)
    prompt+="\n逐项核查\n"+json.dumps({k:v["text"] for k,v in claims.items()},ensure_ascii=False)
    result=request(prompt,structured_schema("claim_audit",dict.fromkeys(claims,row)))
    if bind and not result and len(claims)>1:
        keys=list(claims)
        mid=len(keys)//2
        # Do not split a dependent C/R pair even if the envelope is too small.
        if keys[mid].startswith("R"):
            mid = mid - 1 if mid > 1 else mid + 1
        if mid < len(keys):
            return {k:v for group in (keys[:mid],keys[mid:]) for k,v in
                    _evaluate({i:claims[i] for i in group},passages,request,True,repeat).items()}
    return {k:result[k] for k in claims if isinstance(result, dict) and isinstance(result.get(k), dict)}


def _anchor(row,passages,text):
    span,quote=row.get("span"),row.get("quote")
    if not (row.get("role") in ROLES and isinstance(span,str) and span.strip() and text.count(span)==1
            and isinstance(quote,str) and 12<=len(quote.strip())<=360):
        return False
    if not whole_numbers(text, text.index(span), text.index(span) + len(span)):
        return False
    # Overlapping retrieval windows at the same absolute offset are one occurrence.
    offsets = set()
    for key in row["refs"]:
        p = passages[key]
        for m in re.finditer(re.escape(quote), p["text"]):
            if not whole_numbers(p["text"], *m.span()):
                return False
            offsets.add(p["start"] + m.start() if "start" in p else (key, m.start()))
    return len(offsets) == 1


def _replacement(row, original):
    if not isinstance(row.get("revision"), str):
        return ""
    span,sub=row["span"],row["revision"].strip()
    if not sub or len(sub)>len(span)*2+24 or len(sub)*2<len(span):
        return ""
    if NUMBER.search(span) and not NUMBER.search(sub):
        return ""
    if set(NUMBER.findall(sub))-set(NUMBER.findall(span+" "+row["quote"])):
        return ""
    return original.replace(span,sub,1)


def _role_supported(row):
    span,quote=row["span"],row["quote"]
    if row["role"]=="模型版本":
        for version in re.findall(r"[A-Za-z]{2,}[-‐‑ ]?\d+(?:\.\d+)*",span):
            if not re.search(re.escape(version)+r"(?![\w]|\.\d)",quote,re.I):
                return False
        if re.search(r"\b(?:baseline|older|previous|superseded)\b",quote,re.I) and not re.search("对照|基准|先前|旧版",span):
            return False
    if row["role"]=="数据分辨率":
        intervals={"小时":r"h(?:ours?|rs?)?","分钟":r"min(?:utes?)?","秒":r"s(?:ec(?:onds?)?)?"}
        quote=re.sub(r"(\d+(?:\.\d+)?)\s*[-‐‑]\s+and\s+(\d+(?:\.\d+)?)\s*[-‐‑]\s*([a-z]+)\b",
                     r"\1 \3 / \2 \3",quote,flags=re.I)
        for value,unit in re.findall(r"(?<![\d.])(\d+(?:\.\d+)?)\s*(小时|分钟|秒)",span):
            parts=re.split(r"[,;]|\b(?:and|but|while|with)\b",quote,flags=re.I)
            if not any(re.search(r"resoluti|cadence|sampl|interval|time step",s,re.I) and
                       re.search(rf"(?<![\d.]){re.escape(value)}\s*[-‐‑]?\s*{intervals[unit]}\b",s,re.I) for s in parts):
                return False
    return True


def _verdict(row, passages, text, bind=False):
    if not isinstance(row,dict) or row.get("decision") not in GRADES:
        return "待复核"
    refs=row.get("refs")
    if not isinstance(refs,list) or not 1<=len(refs)<=3 or not all(isinstance(k,str) and k in passages for k in refs) or len(set(refs)) != len(refs):
        return "待复核"
    if bind and not _anchor(row,passages,text):
        return "摘录待核"
    if row["decision"]=="支持":
        if bind and not _role_supported(row):
            return "版本或处理阶段待核"
        source = row["quote"] if bind else " ".join(passages[r]["text"] for r in refs)
        if unit_mismatch(source, text):
            return "时长单位需核对"
        if not set(quantities(text)) <= set(quantities(source)):
            return "数值或单位需核对"
    return reconcile("事实",row.get("decision"),row.get("reason"))["decision"]


def _audit_group(scope, claims, passages, request, bind, edits):
    first = _evaluate(claims, passages, request, bind) if passages else {}
    scope["first"].update(first)
    pending, issues, binding = {}, scope["issues"], scope["binding"]
    for k,c in claims.items():
        row=first.get(k,{})
        grade=_verdict(row,passages,c["text"],bind)
        if bind:
            binding[k]=dict(row,checked=grade)
        if grade=="支持":
            if bind and PRIORITY.search(c["text"]):
                pending[k]=c
            continue
        if edits is None:
            issues.append(k+" "+str(grade))
            continue
        new=str(row.get("revision") or "").strip().rstrip("。") if isinstance(row,dict) else ""
        if bind and grade in ("错误","缺限定"):
            new=_replacement(row,c["text"])
        if any(c["text"].startswith(level)!=new.startswith(level) for level in LEVELS):
            new=""
        if re.search(r"(?:未|没|无|不)(?:能|有|明确|直接|具体)?(?:提及|提到|出现|列出|说明|提|给出|找到|提供|证实|陈述)|证据不足",str(row.get("reason")) if isinstance(row,dict) else ""):
            new=""
        if grade in ("错误","缺限定") and 6<=len(new)<=360 and new!=c["text"] and not re.search(
                r"[\n\r#<>\[\]`。]|^\d+[.、]|https?://",new) and not relation_issues(new):
            proof=" ".join(passages[r]["text"] for r in row["refs"])
            if set(NUMBER.findall(new))<=set(NUMBER.findall(proof+" "+c["text"])):
                pending["R"+k[1:]]=dict(c,text=new)
                pending[k]=c
                continue
        issues.append(k+" "+str(grade))
    second = {}
    for batch in _batches(dict(reversed(list(pending.items())))):
        second.update(_evaluate(batch, passages, request, bind, True))
    scope["second"].update(second)
    for k in (key for key in pending if key.startswith("C")):
        alt="R"+k[1:]
        c=claims[k]
        vote=second.get(k,{})
        again=_verdict(vote,passages,c["text"],bind)
        if bind:
            binding[k]["second"]=dict(vote,checked=again)
        if again!=first[k]["decision"] or (bind and vote["role"]!=first[k]["role"]):
            issues.append(k+" 换序核查不一致")
            continue
        if alt not in pending:
            if bind and first[k]["span"] not in vote["span"] and vote["span"] not in first[k]["span"]:
                issues.append(k+" 两轮核查对象不同")
            continue
        replacement=second.get(alt,{})
        if (_verdict(replacement,passages,pending[alt]["text"],bind)!="支持" or
                bind and not _same_edit(first[k],vote,replacement)):
            issues.append(k+" 修订意见未获复核支持")
            continue
        edits[k] = pending[alt]["text"]


def _audit_batches(payload, source, request, bind, scope, claims, edits):
    slots = payload.get("writing_slots")
    reserve=[tuple(r["source"]) for r in slots.values() if isinstance(r,dict) and r.get("span")
             and isinstance(r.get("source"),list) and len(r["source"])==2
             and all(type(i) is int for i in r["source"])] if isinstance(slots,dict) else []
    ids = {tuple(pos): k for k, pos in scope["offsets"].items()}
    # Never truncate a long claim or silently discard it before admission.
    scope["unselected"].update({k: v for k,v in claims.items() if len(v["text"]) > 360})
    for group in _batches({k: v for k,v in claims.items() if k not in scope["unselected"]}):
        spans = scope_evidence(source, group, reserved=reserve) if reserve else scope_evidence(source, group)
        passages = {}
        for span in spans.values():
            pos = (span["start"], span["end"])
            key = ids.setdefault(pos, f"S{len(ids)+1}")
            scope["offsets"][key] = list(pos)
            passages[key] = span
        # Only the current prompt's passages may support its verdicts.
        _audit_group(scope, group, passages, request, bind, edits)


def _date_issues(payload, source):
    text = "\n".join(v for v in payload.values() if isinstance(v, str))
    return [date+" 未定位日期" for date in unresolved_dates(source, text)]


def audit_claims(payload, source, request, bind=False):
    claims = risk_sentences(payload, source)
    if not claims and not bind:
        return payload
    scope = dict(claims=claims, unselected={}, first={}, second={}, changes=[], issues=[], binding={}, offsets={})
    result = dict(payload, scope_review=scope)
    edits = {}
    _audit_batches(payload, source, request, bind, scope, claims, edits)
    # All groups use offsets in the same untouched draft.
    for key in sorted(edits, key=lambda k: -claims[k]["start"]):
        claim = claims[key]
        field, start = claim["field"], claim["start"]
        text = result[field]
        result[field] = text[:start] + edits[key] + text[start+len(claim["text"]):]
        claim["revised"] = edits[key]
        scope["changes"].append(key)
    scope["issues"].extend(_date_issues(result, source))
    return result


def review_final_claims(payload, source, request, deep):
    """Review new assertions without rewriting the independently checked final text."""
    original = payload.get("scope_review")
    if not original:
        return
    relation = payload["relation_audit"]
    field = "relation_to_my_work" if deep else "recommendation"
    value = payload.get(field, "")
    replaced = relation["accepted"] and relation["previous"] != value
    retired, checked = set(), Counter()
    for key, item in original["claims"].items():
        text = item["revised"] if key in original["changes"] else item["text"]
        if replaced and item["field"] == field and text in relation["previous"] and text not in value:
            retired.add(key)
        else:
            checked[item["field"], text] += 1
    fresh = []
    for item in risk_sentences(payload, source).values():
        identity = item["field"], item["text"]
        if checked[identity]:
            checked[identity] -= 1
        else:
            fresh.append(item)
    if retired and not any(c["field"] == field for c in fresh):
        reason = relation["generation"]["reason"].strip().rstrip("。")
        fresh.append(dict(field=field, text=reason, start=value.index(reason)))
    if not fresh and not replaced:
        return
    scope = deepcopy(original)
    if replaced:
        relation["previous_scope"] = original
    next_id = len(original["claims"]) + 1
    for key in retired:
        for name in ("claims", "binding", "first", "second", "unselected"):
            scope[name].pop(key, None)
        scope["second"].pop("R"+key[1:], None)
    scope["changes"] = [k for k in scope["changes"] if k not in retired]
    scope["issues"] = [s for s in scope["issues"] if s.split(" ", 1)[0] not in retired
                       and not s.endswith(" 未定位日期")]
    claims = {f"C{i}": item for i, item in enumerate(fresh, next_id)}
    scope["claims"].update(claims)
    _audit_batches(payload, source, request, True, scope, claims, edits=None)
    scope["issues"].extend(_date_issues(payload, source))
    payload["scope_review"] = scope


def _same_edit(first,second,alt):
    a,b=first["span"],second["span"]
    c,d=first["revision"].strip(),alt["span"]
    return (first["role"]==alt["role"] and (a in b or b in a) and (c in d or d in c)
            and bool(set(first["refs"]) & set(second["refs"]) & set(alt["refs"])))
