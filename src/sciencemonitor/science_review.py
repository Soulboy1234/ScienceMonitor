"""Conservative contradiction checks. Quote locations prove provenance, not entailment."""
from __future__ import annotations

import json
import re


from .claim_review import review_final_claims
from .verdict import LEVELS, duration_context, relation_issues, time_issues
from .llm_contracts import structured_schema
from .prompt_assets import prompt_requirement_lines
from .source_sections import source_sections
from .evidence_units import quantities, whole_numbers
from .tag_evidence import supports_signal, tag_evidence_text

REVIEW_VERSION = "evidence-v16-final-claims"
ALIGNMENT_RULES = tuple("\n".join(prompt_requirement_lines(name)) for name in
                        ("relation_alignment.md", "relation_reading.md"))
_DENSITY_CHANGE = re.compile(
    r"\bdensity\s+(?P<neg>(?:did|does)\s+not\s+)?(?P<trend>increas|decreas)\w*"
    r"\s+(?:by\s+)?(?P<value>\d+(?:\.\d+)?)\s*%", re.I)
_CHINESE_CHANGE = re.compile(
    r"密度(?:显著)?(?P<neg>并未|未|没有|不)?(?P<trend>增加|升高|上升|降低|减小|下降|减少)"
    r"(?:了|约|近|达)?\s*(?P<value>\d+(?:\.\d+)?)\s*%")


def _direction_conflict(original, result):
    changes = {}
    for m in _DENSITY_CHANGE.finditer(original):
        changes.setdefault(m["value"], set()).add((m["trend"].lower() == "increas", bool(m["neg"])))
    for m in _CHINESE_CHANGE.finditer(result):
        source = changes.get(m["value"], set())
        trend = m["trend"] in ("增加", "升高", "上升")
        if len(source) == 1 and not m["neg"] and (trend, False) not in source:
            return True
    return False


def scientific_conflicts(title: str, source: str, payload: dict) -> list[str]:
    """Check only explicit, asymmetric contrasts. Leave ambiguous claims for review."""
    original = (str(title or "") + "\n" + str(source or "")).lower()
    headings = str(payload.get("chinese_title", ""))
    result = "\n".join(str(payload.get(key, "")) for key in (
        "chinese_title", "body", "tags", "one_sentence", "one_sentence_overview", "how",
        "key_results", "final_conclusion", "supplement", "recommendation", "why", "contribution",
        "limitations", "relation", "relation_to_my_work", "knowledge_position","reproducibility"))
    result = re.sub(r"(?:并非|不是|排除|而非|非)(?:月[全偏]?[食蚀]|日[环全偏]?[食蚀])", "", result)
    issues = time_issues(source or "",result)
    issues.extend(relation_issues(str(payload.get("relation_to_my_work") or "")))
    if ("annular solar eclipse" in original and "total solar eclipse" not in original
            and re.search("日全食|日全蚀",result)):
        issues.append("日食类型与原文不一致，核对 annular 与 total。")
    if ("小波" in result and re.search(r"wavelets?\b",original) and _asserts_method(result,"小波")
            and not supports_signal("方法/小波分析",tag_evidence_text(source))):
        issues.append("小波方法仅见于引述或否定语境。核查本文实际使用的方法。")
    solar = bool(re.search(r"\bsolar eclips|日[环全偏]?[食蚀]", original))
    lunar = bool(re.search(r"\blunar eclips|月[全偏]?[食蚀]", original))
    if solar and not lunar and re.search(r"月[全偏]?[食蚀]", result):
        issues.append("原文为日食（annular solar eclipse 为日环食），输出出现月食")
    if lunar and not solar and re.search(r"日[环全偏]?[食蚀]", result):
        issues.append("原文为月食，输出出现日食")
    if (_asserts_method(result, _METHOD) or _joined_method(result)) and _future_only(source or ""):
        issues.append("原文只将该解释方法列为可探索方向。删除有关 PDP（部分依赖图）、ICE"
                      "（个体条件期望）的实施和验证表述，不可把 can be explored 写成已完成。")
    if _fixed_height_conflict(original, result):
        issues.append("原文同时评估了归一化与未归一化高度。请将高度只写在对应的对照试验中，"
                      "不要给模型指定统一输出高度，区分归一化与轨道高度的表现。")
    if _direction_conflict(original, result):
        issues.append("密度变化方向或否定条件与原文同一百分比冲突")
    if (re.search(r"\b(?:do(?:es)? not|cannot) (?:establish|imply|prove) caus", original)
            and re.search(r"(?<![不未无法])(?:证明|证实)了?(?:二者的?)?因果关系", result)):
        issues.append("原文明确限制因果解释")
    if "simulation-only" in original and "no observations" in original and "观测证实" in result:
        issues.append("纯模拟被表述为观测证实")
    if (re.search(r"\b(?:mars|martian)\b", str(title or ""), re.I)
            and not re.search(r"\b(?:earth|terrestrial)\b|地球", original)
            and "地球" in headings and "火星" not in headings):
        issues.append("题名研究火星，输出变成地球")
    return issues


def _fixed_height_conflict(original, result):
    if not re.search(r"without (?:altitude normaliz|(?:any )?normaliz\w* (?:the )?altitude)", original):
        return False
    heights = set(re.findall(r"\bnormaliz\w*[^.。!?\n]{0,65}?\b(\d+(?:\.\d+)?)\s*km\b", original))
    for sentence in re.split(r"[。！？；\n]", result):
        if re.search(r"评估|对照|比较|验证|测试|模拟|并非|不是|不能|不代表|仅在|而非|并不", sentence):
            continue
        output = re.search(r"(?:固定)?输出(?:为|是|至|在|高度为)?\s*(?:归一化[至到为])?\s*(\d+(?:\.\d+)?)\s*(?:km|千米|公里)", sentence, re.I)
        if output and output[1] in heights:
            return True
    return False


def _quote_offset(source, quote):
    if re.match(r"(?:[Tt]he|[Aa]n?)\s", quote):
        # Only the initial of the first article can vary. Preserve case in all chemical symbols,
        # variable names and units, and reject a match if both readings occur in the source.
        pattern = r"(?<!\w)[" + quote[0].lower() + quote[0].upper() + "]" + re.escape(quote[1:])
        hits = re.finditer(pattern, source)
        first = next(hits, None)
        return first.start() if first and not next(hits, None) else -1
    start = source.find(quote)
    return start if start >= 0 and source.find(quote, start + 1) == -1 else -1


def _layout_span(source, quote):
    """Build a narrowly scoped matcher. Never fold scientific characters, units or signs."""
    ligatures = {"ff":"ﬀ","fi":"ﬁ","fl":"ﬂ","ffi":"ﬃ","ffl":"ﬄ"}
    leading = bool(re.match(r"(?:[Tt]he|[Aa]n?)\s",quote))
    parts = []
    for m in re.finditer(r"ffi|ffl|ff|fi|fl|\s+|.",quote):
        i, token = m.start(), m[0]
        if i==0 and leading:
            parts.append(r"(?<!\w)["+token.upper()+token.lower()+"]")
        elif token.isspace():
            parts.append(r"\s+")
        else:
            if i>=3 and re.fullmatch("[a-z]{3}",quote[i-3:i]) and re.match("[a-z]{3}",quote[i:]):
                parts.append(r"(?:-\s+|\u00ad)?")
            parts.append("(?:"+token+"|"+ligatures[token]+")" if token in ligatures else re.escape(token))
    matches = re.finditer("".join(parts),source)
    first = next(matches,None)
    if first and not next(matches, None) and whole_numbers(source, *first.span()):
        return first.span()
    return -1, -1


def _align_relation(payload, source, locations, deep, title, focus, request):
    """Generate from uniquely located quotes, then check the rationale without its grade."""
    key = "relation_to_my_work" if deep else "recommendation"
    audit = payload["relation_audit"] = dict(previous=payload.get(key,""), accepted=False)
    options = {}
    for section in source_sections(source):
        if section["material_type"]=="references" or section["section"].lower() in {"references","bibliography","参考文献"}:
            continue
        for item in locations:
            a,b = item["start"],item["end"]
            if section["start"] <= a and b <= section["end"]:
                excerpt = source[max(section["start"],a-120):min(section["end"],b+120)]
                options[str(item["index"])] = dict(quote=item["quote"], context=excerpt)
    if not options or not focus:
        return "研究关联缺少可定位引文或研究重点"
    levels = {"type":"string", "enum":[*LEVELS, "无法判定"]}
    schema = structured_schema("relation_alignment", dict(reference={"type":"string","enum":[*options,""]},
                                                          reason={"type":"string"}, level=levels))
    prompt = ALIGNMENT_RULES[0] + "\n" + json.dumps(
        {"研究重点":focus, "题名":title, "原文引句":options}, ensure_ascii=False)
    proposed = audit["generation"] = request(prompt, schema)
    reason, level, ref = (proposed.get(k) for k in ("reason","level","reference"))
    if not isinstance(ref,str) or ref not in options or level not in LEVELS or not isinstance(reason,str):
        return "研究关联缺少有效的证据编号、等级或理由"
    reason = reason.strip()
    if (not 18 <= len(reason) <= 360 or any(word in reason for word in LEVELS)
            or re.search(r"[\x00-\x1f<>#\[\]\x60]|://|^\d+[.、]",reason)):
        return "研究关联理由未独立成段或泄露了等级"
    numbers = r"[+−-]?\d+(?:\.\d+)?(?:%|％)?"
    if set(re.findall(numbers,reason)) - set(re.findall(numbers,options[ref]["quote"])):
        return "研究关联中新出现的数值缺少原文依据"
    if re.search(r"(?<![不未])(?:可(?:以)?|能|适合)直接(?:用于|应用|指导|推广|迁移|部署)|已(?:经)?(?:投入业务|部署|推广至)",reason):
        return "研究关联中有未经独立核实的应用主张"
    scopes = ["仅述本研究", "有条件待验", "缺少限定", "无法判定"]
    schema = structured_schema("relation_reading", dict(level=levels, scope={"type":"string","enum":scopes}))
    prompt = ALIGNMENT_RULES[1] + "\n" + json.dumps({"研究重点":focus,"理由":reason}, ensure_ascii=False)
    read = audit["blind"] = request(prompt,schema)
    if read.get("level") != level or read.get("scope") not in scopes[:2]:
        return "研究关联等级或应用边界未通过隐去等级后的独立复核"
    value = level+"。"+reason if deep else reason
    if scientific_conflicts(title,source,{key:value}) or (not deep and synthesis_issues(source,{key:value})):
        return "推荐或关联理由与原文冲突"
    audit["accepted"] = True
    payload[key] = value
    return ""


def review_evidence(payload, source, coverage, *, deep=False, alignment=None):
    """Resolve literal quotes against the original, never against a generated synopsis."""
    quotes = payload.get("evidence_quotes")
    if not isinstance(quotes, list):
        quotes = []
    locations = []
    references = [s for s in source_sections(source) if s["material_type"] == "references"
                  or s["section"].lower() in {"references", "bibliography", "参考文献"}]
    for index, quote in enumerate(quotes[:6]):
        if not isinstance(quote, str) or not 12 <= len(quote.strip()) <= 500:
            continue
        quote = quote.strip()
        start,end = _layout_span(source,quote)
        if start < 0 or any(location["start"] == start for location in locations):
            continue
        if any(start < s["end"] and end > s["start"] for s in references):
            continue
        chunks = [c for c in coverage.get("chunks", []) if c["end"] > start and c["start"] < end]
        if any(c.get("evidence_status") == "references_only" for c in chunks):
            continue
        locations.append(dict(index=index + 1, start=start, end=end, quote=source[start:end],
                              article_case_adjusted=source[start]!=quote[0],
                              layout_adjusted=source[start+1:end]!=quote[1:],
                              chunks=[c["chunk_id"] for c in chunks]))
    issues = []
    if alignment:
        problem = _align_relation(payload,source,locations,deep,*alignment)
        if problem:
            issues.append(problem)
        review_final_claims(payload, source, alignment[-1], deep)
    scope=payload.get("scope_review") or {}
    unselected = len(scope.get("unselected", {}))
    gaps = [] if deep else fact_gaps(source, str(payload.get("body") or ""))
    if gaps:
        issues.append("正文请复核" + "、".join(dict.fromkeys(g["reason"] for g in gaps)))
    pending = [k for k,v in coverage.get("fact_inventory",{}).items() if v["after"] is None]
    if pending and not deep:
        issues.append("候选事实未在单句完整定位，复核其必要性及条件（"+"、".join(pending)+"）")
    if unselected:
        issues.append(f"仍有 {unselected} 条候选主张未入选核查")
    result_issues = coverage.get("result_review", {}).get("issues")
    if result_issues:
        issues.append("正文逐项核查待复核（" + "、".join(result_issues) + "）")
    if scope.get("issues"):
        issues.append("对象、口径或应用边界待核（"+"、".join(scope["issues"])+"）")
    if not locations or len(locations) != len(quotes):
        issues.append("关键结论的部分原文引证缺失或无法唯一定位")
    if not str(payload.get("key_results" if deep else "body") or "").strip():
        issues.append("关键结果为空")
    if deep:
        issues.extend(relation_issues(str(payload.get("relation_to_my_work") or ""), completeness=True))
    if deep and re.search(r"直接相关|高度相关|密切相关", str(payload.get("relation_to_my_work", ""))):
        if not any(source[item["start"]:item["end"]].strip() for item in locations):
            issues.append("研究关联程度需对照原文确认")
    coverage["science_review"] = dict(version=REVIEW_VERSION, locations=locations,
                                      status="needs_review" if issues else "quotes_located", issues=issues,
                                      fact_gaps=gaps, selected_claims=len(scope.get("claims", {}))-unselected, unselected_claims=unselected,
                                      checked_claims=sum(b.get("checked") in ("支持","错误","缺限定","材料不足")
                                                         for b in scope.get("binding", {}).values()),
                                      revised_claims=scope.get("changes",[]))
    if alignment:
        coverage["science_review"]["relation_status"] = "needs_review" if problem else "matched"
    if issues:
        key = "needs_manual_review" if deep else "supplement"
        if not deep:
            from .report_review_notes import issue_labels
            issues = issue_labels(issues)[:2] or ["部分结论缺少原文支持"]
        payload[key] = (str(payload.get(key) or "") + "\n需人工复核：" + "。".join(issues) + "。").strip()


_MODAL = re.compile(r"\b(?:could|may|might|can|should)\s+(?:further |also )?(?:be )?(?:explor|analy|investigat|evaluat|stud|test|us)\w*|future (?:work|studies|research)",re.I)
_INTERPRET = re.compile(r"partial dependence (?:plots?|analysis)|individual conditional expectation|\bPDPs?\b",re.I)
_METHOD = r"(?<![a-z])PDPs?(?![a-z])|部分依赖|个体条件期望"
_COMPLETED = re.compile(r"(?:作者|文章|研究|本文|论文|模型|工作|文中)?(?:通过|采用|应用|使用|利用|实施|结合|引入|开展|基于|体现了|进行了)")
_HEDGED = re.compile(r"建议|未来|尚未|后续|并未|可尝试|有待|或可|未(?:直接|实际)?(?:实施|开展|使用|涉及|采用)|待验证|拟采用|可以|不涉及")


def _future_only(source):
    hits=[s for s in re.split(r"(?<=[.?!。])\s+|\n+",source) if _INTERPRET.search(s)]
    return bool(hits and all(_MODAL.search(s) for s in hits))


def _joined_method(text):
    return next((s for s in re.split(r"(?<=[。！？；\n])", text) if re.search(_METHOD,s,re.I)
                 and re.search(r"(?:可(?:以|用于)?|建议|可能性).{0,100}(?:并|从而|进而|由此)(?:发现|证实|揭示|证明|得出)",s)), "")


def clarify_relation(payload,source,focus,request):
    """Reconsider the disputed field without feeding the rejected grade or tags back to Ollama."""
    old=str(payload.get("relation_to_my_work") or "")
    if not relation_issues(old):
        return payload
    options={}
    for q in (payload.get("evidence_quotes") or [])[:6]:
        if isinstance(q,str) and 12<=len(q.strip())<=500:
            a,b=_layout_span(source,q.strip())
            if a>=0:
                options[str(len(options)+1)]=dict(quote=source[a:b],start=a,end=b)
    if not options:
        return payload
    prompt=("核对论文与用户工作的联系。reference 选最能说明本文实际研究对象或方法的引文编号。"
            "即使与用户相关性有限，也可用该编号确认文章本身的主题。reason 用150字以内先说明实际研究对象、"
            "与研究重点的对应和局限。区分问题一致与仅方法可迁移。不要在理由里复述等级。"
            "再选 level。直接研究该问题为直接相关，仅方法可迁移为方法借鉴，需额外假设才有应用联系为间接相关，"
            "没有实质联系为相关性有限。只有所有片段都无法确认本文研究内容才留空编号。研究重点和原文如下。\n"+
            json.dumps([focus,{k:v["quote"] for k,v in options.items()}],ensure_ascii=False))
    answer=request(prompt,list(options))
    reason,level=str(answer.get("reason") or "").strip(),answer.get("level")
    anchor=options.get(answer.get("reference"))
    if not anchor or level not in LEVELS or not 12<=len(reason)<=600 or relation_issues(level+"。"+reason):
        return payload
    return {**payload,"relation_to_my_work":level+"。"+reason,"relation_revision":dict(anchor,previous=old)}


def clarify_duration(payload, source, request):
    """Let Ollama narrow just the disputed clause. Reject untraceable wording or new values."""
    for key in ("how","reproducibility","key_results"):
        for part in re.split(r"[。！？；，\n]",str(payload.get(key) or "")):
            if "个月" not in part or "天" not in part:
                continue
            context=duration_context(source,time_issues("",part),numbered=True)
            if not context:
                continue
            prompt=(json.dumps(context,ensure_ascii=False)+"\n只修正下列中文短语的时间冲突。quote 只填直接证明方法的原文编号，例如 D1。"
                    "revision 只写不带时长数值的替代短语，保留原有方法和编号，不添加新信息或句末标点。"
                    "不同时间口径不得混用。证据不足则留空。\n原短语\n"+part)
            response=request(prompt)
            replacement=str(response.get("revision") or "").strip().rstrip("。，；")
            key_or_quote=str(response.get("quote") or "").strip()
            quote=context.get(key_or_quote,key_or_quote)
            a,b=_layout_span(source,quote) if 12<=len(quote)<=500 else (-1,-1)
            if (a<0 or not any(source[a:b] in excerpt for excerpt in context.values()) or not 4<=len(replacement)<=250
                    or re.search(r"[。；\n]|[\d一二三四五六七八九十两]\s*(?:个月|天|日)",replacement)
                    or set(re.findall(r"\d+",replacement))-set(re.findall(r"\d+",part))):
                return payload
            return {**payload,key:payload[key].replace(part,replacement,1),
                    "duration_revision":dict(field=key,previous=part,revision=replacement,quote=source[a:b],start=a,end=b)}
    return payload


def clarify_method(payload, source, request):
    """Ask the local model to separate a proposed method and a result. No fixed scientific rewrite."""
    sentence = _joined_method(str(payload.get("body") or ""))
    if not sentence or not _future_only(source):
        return payload
    symbols = set(re.findall(r"[A-Z][A-Z0-9-]{1,12}",sentence))
    sentences = re.split(r"(?<=[.?!])\s+|\n+", source)
    methods = [s for s in sentences if _INTERPRET.search(s) and _MODAL.search(s)
               and 12 <= len(s) <= 500 and _quote_offset(source,s) >= 0][:4]
    if not methods:
        return payload
    trials = [s for s in sentences if re.search(r"\b(?:run\s*[1-9]|control(?:led)? (?:experiment|variable))\b",s,re.I)]
    results = [s for s in sentences if symbols.intersection(re.findall(r"[A-Z][A-Z0-9-]{1,12}",s))]
    candidates = {f"M{i}":s for i,s in enumerate(methods,1)}
    snippets = trials + sorted(results, key=lambda s: -sum(token in s for token in symbols))
    prompt = ("这句话将未来可探索的方法与已得出的发现串在一起。依据原文只重写这一句。"
              "先说明实际实验及其发现，另起一句说明作者建议的方法，明确该方法并非得出上述发现的步骤。"
              "原文未直接支持的部分删去，不补新数据或研究建议。revision 仅给出替代句，"
              "method_id 填包含可选方法限定词的原文编号，例如 M1。\n待核句\n"
              + sentence + "\n待选原文\n" + json.dumps(candidates,ensure_ascii=False)
              + "\n实验与结果上下文\n" + "\n".join(dict.fromkeys(snippets))[:6000])
    response = request(prompt)
    quote = candidates.get(response.get("method_id"), "")
    revision = str(response.get("revision") or "").strip()
    if (not quote or not revision.endswith("。") or len(revision)>500 or "\n" in revision
            or not re.search(r"未来|建议|可供|可进一步|可探索|并非|未实施|并未|未实际|可考虑",revision)):
        return payload
    return {**payload, "body":payload["body"].replace(sentence,revision,1),
            "method_revision":dict(quote=quote, start=_quote_offset(source,quote), previous=sentence)}


def _asserts_method(text, name):
    for sentence in re.split(r"[。！？；\n]|，(?=未来|后续|并(?:使用|利用|通过|采用)|但|而)", text):
        sentence = re.sub(r"(?:讨论|探讨|提出|考虑)了?[^，。；]{1,90}?的(?:可行性|可能性)", "", sentence)
        if _HEDGED.search(sentence):
            continue
        for verb in _COMPLETED.finditer(sentence):
            if re.search(name,sentence[verb.end():verb.end()+55],re.I):
                return True
    return False


def synthesis_issues(source, payload):
    """Check full-paper declarations only. A missing detail is grounds for review, not a reversal."""
    result="\n".join(str(payload.get(key) or "") for key in ("body","supplement","recommendation","one_sentence"))
    if ("数据同化" in result and not re.search(r"assimilati|数据同化",source,re.I)
            and _asserts_method(result,"数据同化")):
        return ["对比数据或模型不能证明实施了数据同化，删除未获原文支持的方法推断。"]
    if (re.search(r"(?:north magnetic pole|magnetic north pole|geomagnetic (?:north )?pole).{0,100}toward[s]? (?:the )?Siberia",source,re.I)
            and not re.search(r"toward[s]? Mohe",source,re.I)
            and re.search(r"(?:地磁北极|北磁极|地磁极).{0,16}(?:向|朝)漠河.{0,10}(?:移|漂)",result)):
        return ["核对原文漂移主体、地理方向和相对距离，勿将观测站与运动方向混用。"]
    return []


def revision_prompt(prompt, previous, issues, settings, schema):
    """Revise the rejected statements in context without displacing any source evidence."""
    from .analysis_capacity import envelope_size, IncompleteAnalysis
    review = ("\n校验发现以下事实冲突，必须修订后再输出完整 JSON。\n- " + "\n- ".join(issues)
              + "\n保留原文明确支持的定量结果。删除无法确认的输出高度、方法和应用推断，"
                "有争议的细节宁可省略。逐一检查正文、补充、一句话总结及推荐，不能用追加免责声明代替改正。"
                "不要引入新的解释技术，尤其避免把可选或未来的工具写成实际方法。")
    draft = {k: previous.get(k) for k in ("body", "supplement", "one_sentence", "recommendation")}
    annotated = "\n待修正的旧回答（不是原文证据）\n" + json.dumps(draft, ensure_ascii=False)
    for text in (prompt + annotated + review, prompt + review, prompt + "\n请改正：" + "；".join(issues)):
        if envelope_size(settings, text, schema)["fits"]:
            return text
    raise IncompleteAnalysis("科学复核的纠错请求超出上下文容量")


def synthesis_context(source):
    """Carry complete high-risk sentences through evidence reduction within a fixed byte reserve."""
    groups=[[] for _ in range(7)]
    conditions = {}
    extra = []
    for section in source_sections(source):
        if section["material_type"]=="references" or section["section"].lower() in {"references","bibliography","参考文献"}:
            continue
        sentences = re.split(r"(?<=[.?!])\s+(?=[A-Z])|\n+", section["text"])
        for index, sentence in enumerate(sentences):
            if not 20 <= len(sentence) <= 650:
                continue
            previous = sentences[index-1] if index else ""
            values = set(quantities(sentence)) if re.search(r"\d",sentence) else set()
            if values:
                result = re.search(r"\b(?:compar|show|result|observ|measur|signific|report|accuracy|error|reduc|decreas|increas)\w*",sentence,re.I)
                extra.append((bool(result),values,sentence))
            if (0 < len(previous) <= 560 and re.search(r"\b(?:19|20)\d{2}\s+(?:to|through|and)\s+(?:19|20)\d{2}", previous)
                    and re.search(r"simulat|experiment|configuration|model", previous + sentence[:80], re.I)):
                conditions[sentence] = previous
            if re.search(r"\b(?:versions?|updated|upgraded|replac\w*|instead of|previous(?:ly)?)\b.*\d|\b[A-Z][A-Za-z]{2,}[-‐‑ ]\d+\.\d",sentence,re.I):
                groups[4].append(sentence)
            if re.search(r"\b(?:resolutions?|cadence|resampl\w*|sampling|lead time|time step)\b",sentence,re.I):
                groups[5].append(sentence)
            if re.search(r"\b(?:(?:experiment|case|test|example)\s*\d+|control group|baseline|not (?:found|included)|no significant)\b",sentence,re.I):
                groups[6].append(sentence)
            if re.search(r"without (?:altitude normaliz|(?:any )?normaliz\w* (?:the )?altitude)",sentence,re.I):
                groups[3].insert(0, sentence)
            elif _MODAL.search(sentence) and (_INTERPRET.search(sentence) or "future work" in sentence.lower()):
                groups[0].append(sentence)
            elif re.search(r"\d\s*(?:m/s|m s[−-]1)\b",sentence) and re.search(r"\b\w+ward\b",sentence,re.I):
                groups[1].append(sentence)
            elif len(re.findall(r"\d\s*%",sentence)) >= 2 or re.search(r"\b(?:RMSE|MAE|peak|outlier\w*|anomalous|mean absolute error|root mean square error|case\s+\d)\b.*\d",sentence,re.I):
                groups[2].append(sentence)
            elif re.search(r"\b(?:normaliz\w*|scaled?|drift\w*)\b.{0,100}\b(?:km|towards?)\b",sentence,re.I):
                groups[3].append(sentence)
            elif re.search(r"\b(?:increas|decreas|enhanc|reduc|observ|measur|reach)\w*\b", sentence, re.I) and values:
                groups[2].insert(0, sentence)
    selected=[]
    for i,(group,limit) in enumerate(zip(groups,[520,1040,920,720,580,580,580])):
        for snippet in (reversed(group) if i<3 else group):
            cost=len(snippet.encode())+1
            if cost<=limit and snippet not in selected:
                selected.append(snippet)
                limit-=cost
    anchors = "\n".join(sorted(selected, key=source.index))
    # Preserve the study window for simulated contrasts and label modal methods before drafting.
    if _future_only(source):
        anchors = "展望核对：原文以可能性描述的解释方法只可列入展望，不能列为已实施方法或实证结果。\n" + anchors
    for finding, condition in conditions.items():
        if finding in selected and condition not in anchors:
            anchors = "模拟或实验条件（与事件观测分开）：\n" + condition + "\n" + anchors
            break
    if re.search(r"drift\w*.{0,80}toward", anchors, re.I) and re.search(r"closer to", anchors, re.I):
        anchors = ("分开叙述两个主语。漂移方向只取 drift toward 后的地理目标。"
                   "closer to 只说明模拟边界与参考点之间的距离变化，不能把参考点写成漂移目的地。"
                   "注明模拟对比的年份，勿当作事件期间实测的位移。\n" + anchors)
    # Only use space remaining after the condition and method evidence.
    remaining = min(1400, 3750 - len(anchors.encode()))
    seen = set(quantities(anchors))
    for _,values,sentence in sorted(extra,key=lambda item: -int(item[0])):
        if remaining < 20:
            break
        cost = len(sentence.encode()) + 1
        if cost <= remaining and values - seen:
            anchors = (anchors + "\n" + sentence).strip()
            seen.update(values)
            remaining -= cost
    return anchors

def fact_gaps(source, body):
    """Flag missing comparison conditions. A match never signs off the claim."""
    gaps = []
    anchors = synthesis_context(source)
    for quote in anchors.splitlines():
        if source.count(quote) != 1:
            continue
        reason = ""
        years = re.search(r"\b((?:19|20)\d\d)\s+(?:to|through|and)\s+((?:19|20)\d\d)\b", quote)
        wind = re.search(r"(?:maximum|peak)\s+(east|west|north|south)ward\b.{0,42}?(\d+(?:\.\d+)?\s*m/s)\b", quote, re.I)
        if years and re.search(r"simulat|experiment|configuration", quote, re.I) and not all(y in body for y in years.groups()):
            reason = "对照年份"
        if wind:
            direction = dict(east="东",west="西",north="北",south="南")[wind[1].lower()]
            if not any(re.search(rf"(?:向{direction}|{direction}向)(?!视场|观测方向)",line) and set(quantities(wind[2])) <= set(quantities(line))
                       for line in re.split(r"[。；\n]",body)):
                reason = "分量极值"
        if re.search(r"without (?:altitude normaliz|(?:any )?normaliz\w* (?:the )?altitude)",quote,re.I):
            if not re.search(r"(?:未|没有|无|不)[^，。；]{0,10}(?:归一化|正规化|折算)", body):
                reason = "未归一化对照"
        normalized = re.search(r"normaliz\w*.{0,65}?\bto (\d+(?:\.\d+)?\s*km)\b",quote,re.I)
        if normalized and "without altitude normaliz" in anchors.lower():
            levels = re.findall(r"(?<![未不无])(?:归一化|折算)(?:到|至|为)?\s*\d+(?:\.\d+)?\s*(?:km|千米|公里)",body)
            if not any(set(quantities(normalized[1])) == set(quantities(level)) for level in levels):
                reason = "归一化条件"
        if reason and not (reason == "归一化条件" and any(g["reason"] == reason for g in gaps)):
            start = source.index(quote)
            gaps.append(dict(start=start,end=start+len(quote),quote=quote,reason=reason))
    return gaps


def check_summary_facts(effective_row, chinese_title, tags, body, supplement, one_sentence, recommendation):
    from .analysis_capacity import ScientificConflict
    full = effective_row.get("summary_full_text")
    payload = dict(chinese_title=chinese_title, body=body, tags=tags, supplement=supplement,
                   one_sentence=one_sentence, recommendation=recommendation)
    issues = scientific_conflicts(effective_row["title"], full or effective_row["abstract"], payload)
    if full:
        issues.extend(synthesis_issues(full, payload))
    if issues:
        raise ScientificConflict("输出存在科学事实冲突：" + "；".join(issues))
