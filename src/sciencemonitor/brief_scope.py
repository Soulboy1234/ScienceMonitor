"""Enforce the scope of a statement even after model approval or reuse."""
import json
import re

from .analysis_capacity import content_hash
from .claim_review import evidence_spans
from .evidence_units import whole_numbers
from .llm_contracts import structured_schema
from .prompt_assets import prompt_requirement_lines

RULES = "\n".join(prompt_requirement_lines("scientific_brief_qualify.md"))
VERSION = content_hash(RULES)


def issue(label, text, quote):
    """Check only a field's own evidence. Other fields may suggest a repair but cannot support it."""
    lower = quote.casefold()
    if re.search(r"\d\s*[×x]\s*10[0-9]{1,2}(?![0-9])", text):
        return "原文上标可能已丢失，省略量值、倍数及缩写，不猜测指数，保留研究对象和条件变化"
    if label == "数据":
        if re.search(r"can be (?:retrieved|detected|recovered)", lower) and re.search("可检索|可探测|可恢复|可识别|能够", text):
            return "不要写任务预期探测能力，只写本文模拟或实测的材料、对象与条件"
        if re.match(r"^\([a-z]\)\s*(?:comparison|distribution|difference|plot|example)", lower):
            return "忽略图注，找正文明确写出的数据集、实测输入与模拟输入，不能只说比较了什么"
        if (site := re.search(r"\bstation at ([A-Z][a-z-]+),", quote)) and re.search(
                r"[一-鿿][（(]" + re.escape(site[1]) + "[）)]", text):
            return f"观测站名只用原文 {site[1]}，不写中文音译或括号，保留测量数据及时间范围"
    if label == "方法" and "motion classes" in lower and "固定" in text and "fixed" not in lower:
        return "用两类运动路径概括分组及如何匹配。不要猜测路径固定"
    if ("on nearly repeated paths" in lower and "on moving paths" in lower and "TECU" in text
            and not re.search("重复|移动", text)):
        return "不同路径的数值不可混用。仅概括原文比较的扰动峰值及各自对应的季节和时段，省略背景与数值"
    if label == "数据" and re.search("观测结束后|任务结束后|后续观测", text) and not re.search("主要|同时|联合|结合", text):
        return "只写主要观测所用仪器及观测对象。寻找研究目的或结果中明确采用的观测，省略任务结束后的辅助资料"
    if label == "方法" and re.search(r"χ[²^2]|chi.square", lower) and re.search("波段.{0,4}提取", text):
        return "仅说明比较对象和计算卡方的区域，不把拟合或检验范围写成数据提取范围，省略原句未提的软件名"
    if label in ("方法", "结果", "结论"):
        for zh, en in zip("一二三", ("one|1", "two|2", "three|3")):
            if re.search(zh + "维(?:非均匀)?(?:全波)?(?:模拟|模型|几何)", text) and not re.search(
                    rf"\b(?:{en})[\s‐‑–-]*(?:dimension\w*|d)\b|{zh}维", lower):
                return "只写原句明确的模拟方法或几何限制和相应影响，省略未明确给出的维数，不把传播方向当作背景维数"
    if label not in ("结果", "结论"):
        return
    if (re.search(r"\bif the existence of .{1,160} is confirmed", lower)
            and not re.search("若|如果|假如|有待|尚需|待确认|有待证实", text)):
        return "保留存在性尚未确认的前提，以‘若确认存在’引出可能解释，不能断言该成分已被观测证实"
    if "errors as low as" in lower and re.search("较低|较小|很低|很小", text):
        return "明确适用条件并写出原文的最低相对误差百分比，省略其他量值，不要将最小误差解释为误差很小"
    limit = re.search(r"\bup to\s*[~∼≈]?\s*(\d+(?:\.\d+)?)\s*%", lower)
    if limit and limit[1] + "%" in text and not re.search("以内|不超过|最高|最大|可达|至多|上限|之内|范围|高达|不大于", text):
        return "保留 up to 的范围或上限含义，区分偏差范围和具体效率，不能把上限写成单一取值"
    if "dayside" in lower and "nightside" in lower and not re.search("日侧|昼侧|夜侧|向阳侧|背阳侧", text):
        return "分别写出昼侧、夜侧的结论，保留各自的工况和差异"
    if (("helicity normalized" in lower and "螺旋度" in text and "归一" not in text)
            or ("maximum decay index" in lower and "衰减指数" in text and "最大" not in text)):
        return "保留指标的归一化方式和极值限定，说明组合的统计判别力，不作因果推断"
    if ("flyby" in lower and "fail" in lower and re.search(
            r"(?:match|fit)\w* (?:to )?both (?:the )?(?!flyby)[^.;]{2,35} and [^.;]{1,35}observations", lower)
            and re.search(r"(?:同时|均|都).{0,8}(?:两次|[A-Z]\d+\s*[及和与、]\s*[A-Z]\d+)|两次飞越.{0,4}(?:都|均)", text)):
        return "区分各次飞越与各项观测量，先只概括原模型在哪次飞越适用、在哪次失效，不推断其他工况"
    if "pitch angle" in lower and re.search("转折|反转|过渡能量", text) and not (
            re.search("transition|revers|turning|crossover", lower) and any(
                en + " pitch angle" in lower and re.search(zh, text)
                for en, zh in (("small", "小俯仰角"), ("medium", "中等?俯仰角"), ("large", "大俯仰角|高俯仰角|大角度")))):
        return "仅按各俯仰角组分别说清通量升降方向，省略能量和所有阈值"
    if re.search(r"(above|below) (?:roughly |about )?\d.{0,15} and \d", lower) and re.search(r"\d.{0,8}或.{0,8}\d", text):
        return "原文是联合条件。省略具体数字，保留两个条件共同适用的范围和结果"
    if ("ensemble" in lower and "100%" in lower and re.search("100%|所有|全部|均(?!匀|值)|都", text)
            and not re.search("样本|集合|算例|该组|这组|模拟中", text)):
        return "只概括 ensemble 所指样本的共同表现，用‘在该组样本中’引出，省略百分比与其他量值"
    if any(re.search(sign + r"\s*" + re.escape(n) + r"(?!\d|\.\d)", quote)
           for sign, word in (("≤", "小于"), ("≥", "大于"))
           for n in re.findall(r"(?<![不非])" + word + r"\s*(\d+(?:\.\d+)?)", text)):
        return "保持原文的含等号边界，不能把不超过写成小于或把不低于写成大于"
    if (label == "结论" and re.search(r"\b(?:we propose that|(?:may|can|could|might) (?:\w+ )?(?:drive|lead|cause|excite|generate))\b", lower)
            and re.search("驱动|导致|引起|产生|激发|引发", text) and not re.search("可能|可(?:以|能|驱动|激发|引)|推测|提出|或许|认为|假说", text)):
        return "把机制写为作者提出的可能解释，用‘作者推测’引出，不能断言已被证实"


def _instruments(fields, catalog):
    quotes = " ".join(catalog[i]["quote"] for i in fields.get("结果", {}).get("refs", []))
    return set(re.findall(r"\b(?:from|and|by|with) ([A-Z]{3,})\b", quotes))


def concerns(fields, catalog):
    problems = {}
    for k, item in fields.items():
        cited = "\n".join(catalog[i]["quote"] for i in item["refs"])
        if reason := issue(k, item["text"], cited):
            problems[k] = reason
        if k == "结果":
            question = fields.get("科学问题", {}).get("text", "")
            seasons = [zh for zh, en in zip("春夏秋冬", ("spring", "summer", "autumn", "winter"))
                       if zh in question and en in cited.lower()]
            if len(seasons) > 1 and not all(s in item["text"] for s in seasons):
                problems[k] = f"只写{'与'.join(seasons)}各季主要变化各自出现的时段，保留比较对象，省略背景与数值"
    data = fields.get("数据", {}).get("text", "")
    names = _instruments(fields, catalog)
    if (len(names) > 1 and any(n in data for n in names)
            and (("探测器" in data and any(n not in data for n in names)) or re.search("一致性|基本一致|吻合|发射度", data))):
        pair = "、".join(sorted(names))
        problems["数据"] = f"仅用名词短语列出{pair}的原始观测数据及原句明确说明的波段。不要写反演温度、拟合参数、比较结果或数值"
    return problems


def _inputs(source, catalog):
    """Retrieve likely descriptions of inputs when the approved data text is only a caption."""
    candidates = []
    for a, b in evidence_spans(source):
        quote = source[a:b]
        if (re.search(r"\bdata ?set\b|\b(?:we|our)\b.{0,50}\b(?:used?|obtain\w*|adopt\w*|select\w*|simulate)\b", quote, re.I)
                and not re.match(r"\([a-z]\)|Fig", quote) and whole_numbers(source, a, b)):
            candidates.append(("data set" not in quote.lower(), a, b))
    return _extend(source, catalog, [(a, b) for _, a, b in sorted(candidates)[:8]])


def _extend(source, catalog, pairs):
    ids = {v["start"]: i for i, v in catalog.items()}
    for a, b in pairs:
        if a not in ids:
            ids[a] = max(catalog, default=0) + 1
            catalog[ids[a]] = dict(start=a, end=b, quote=source[a:b])
        yield ids[a]


def qualify(fields, catalog, request, slot, verify, source=""):
    """Bounded correction for each problem. Only observations may draw on the other fields' sources."""
    targets = []
    # A corrected result can change the instruments that must be checked in the data field.
    initial = concerns(fields, catalog)
    for k in [key for key in initial if key != "数据"] + ["数据"]:
        reason = (concerns(fields, catalog) if k == "数据" else initial).get(k)
        if not reason:
            continue
        targets.append(k)
        names = _instruments(fields, catalog)
        fields_data = fields[k]["text"]
        refs = list(fields.pop(k)["refs"])
        if k == "数据" and any(re.search(r"^\([a-z]\)|can be (?:retrieved|detected|recovered)", catalog[i]["quote"], re.I) for i in refs):
            refs = list(_inputs(source, catalog))
            if not refs:
                continue
        elif k == "数据" and len(names) > 1 and any(n in fields_data for n in names):
            observations = [(a,b) for a,b in evidence_spans(source)
                            if all(n in source[a:b] for n in names) and whole_numbers(source,a,b)
                            and re.search(r"\bdata\b|observations?|measurements?", source[a:b], re.I)]
            refs = list(_extend(source, catalog, observations[:5])) if observations else refs + fields["结果"]["refs"]
        elif k == "数据" and re.search("观测结束后|任务结束后|后续观测", fields_data):
            refs.extend(i for item in fields.values() for i in item["refs"])
        subset = {i: catalog[i] for i in refs}
        schema = structured_schema("brief_qualify", {k: slot})
        quotes = {i: item["quote"] for i, item in subset.items()}
        for instruction in ("", "请只写最有把握的一项事实，省略数字及次要细节。"):
            prompt = RULES + f"\n栏目「{k}」。" + reason + instruction + "\n" + json.dumps(quotes, ensure_ascii=False)
            replacement = verify(request(prompt, schema), [k], subset, request)
            if replacement and k not in concerns({**fields, **replacement}, catalog):
                fields.update(replacement)
                break
    return targets


METRICS = {"效率": r"efficienc(?:y|ies)", "准确率": r"accurac(?:y|ies)", "误差率": r"error rates?"}
LIMIT = r"\b(?:represent|provide|set|constitute|should be regarded as)\w* (?:only )?(?:an? |the )?(upper|lower) (?:bound|limit)s?\b"
LIMIT_VERSION = content_hash("assumptions-v2" + VERSION + str(METRICS) + LIMIT)


def needs_limits(fields, review):
    result = fields.get("结果", {}).get("text", "")
    return ("%" in result and any(name in result for name in METRICS)
            and review.get("limits") != LIMIT_VERSION)


def check_limits(fields, source, catalog, request, slot, verify, review):
    """Look for an explicit bound on the reported metric outside its result sentence."""
    if not needs_limits(fields, review):
        return
    review["limits"] = LIMIT_VERSION
    spans = list(evidence_spans(source))
    metrics = [en for zh, en in METRICS.items() if zh in fields["结果"]["text"]]
    for j, (a, b) in enumerate(spans):
        quote = source[a:b]
        match = re.search(LIMIT, quote, re.I)
        if not match or not any(re.search(en, quote, re.I) for en in metrics):
            continue
        side = "上" if match[1].casefold() == "upper" else "下"
        nearby = [(l, r) for l, r in spans[max(0, j-2):j+1] if whole_numbers(source, l, r)]
        if (a, b) not in nearby:
            continue
        assumptions = [(l,r) for l,r in nearby if l != a and re.search(r"\bassum(?:e|es|ed|ption)",source[l:r],re.I)]
        required = assumptions[-1:] + [(a,b)]
        bank = {i:catalog[i] for i in _extend(source, catalog, required if assumptions else nearby)}
        starts = {l for l,r in required}
        existing = fields.get("结论", {})
        if (re.search(side + "[限界]", existing.get("text", ""))
                and starts <= {catalog[i]["start"] for i in existing.get("refs", [])}):
            return
        schema = structured_schema("brief_qualify", {"结论":slot})
        instruction = f"结论。说明原文报告的{side}限及其适用条件，必须同时引用限制原句与相应的假设或解释。"
        prompt = RULES + "\n" + instruction + "\n" + json.dumps({i:v["quote"] for i,v in bank.items()}, ensure_ascii=False)
        edit = verify(request(prompt, schema), ["结论"], bank, request)
        if (edit and not concerns(edit, bank) and re.search(side + "[限界]", edit["结论"]["text"])
                and starts <= {bank[i]["start"] for i in edit["结论"]["refs"]}):
            fields.update(edit)
            review["limit_revised"] = True
        return


def recover_simulation(fields, source, catalog, request, slot, verify):
    """Use only explicit statements of the authors' simulated inputs as a last resort."""
    if "数据" in fields:
        return
    pairs = [(a,b) for a,b in evidence_spans(source) if whole_numbers(source,a,b) and re.search(
        r"\bwe (?:simulate|model|initialize|impose|vary)\b.*\b(?:range|varying|different|conditions?|from|values?)\b",
        source[a:b],re.I)]
    schema = structured_schema("brief_qualify", {"数据":slot})
    for i in _extend(source, catalog, pairs[:2]):
        quote = catalog[i]["quote"]
        instruction = "数据。只概括模拟对象与改变的物理量，明确模拟的初始情况或起点。略去数值、缩写、单位和目标性能。"
        prompt = RULES + "\n" + instruction + "\n" + json.dumps({i:quote}, ensure_ascii=False)
        edit = verify(request(prompt, schema), ["数据"], {i:catalog[i]}, request)
        if edit and "数据" not in concerns({**fields, **edit}, catalog):
            fields.update(edit)
            return True


PAIR = r"\b([A-Z][A-Z0-9-]{2,}) and (?:[A-Za-z -]{1,28}/)?([A-Z][A-Z0-9-]{2,}) (?:data|observations|measurements)\b"
PAIR_VERSION = content_hash(PAIR + VERSION)


def needs_joint_search(fields, review):
    data = fields.get("数据", {}).get("text", "")
    return (re.search(r"[A-Z]{3,}", data) and "探测器" in data and not re.search("和|与|以及|联合", data)
            and review.get("joint_search") != PAIR_VERSION)


def joint_search(fields, source, catalog, request, slot, verify, review):
    """A narrow detector description may miss a joint data set stated elsewhere in the paper."""
    if not needs_joint_search(fields, review):
        return
    review["joint_search"] = PAIR_VERSION
    data = fields["数据"]["text"]
    attempts = 0
    for a, b in evidence_spans(source):
        quote = source[a:b]
        pair = re.search(PAIR,quote)
        if not pair or not whole_numbers(source,a,b) or sum(n in data for n in pair.groups()) != 1:
            continue
        if attempts >= 2:
            break
        attempts += 1
        i = next(_extend(source,catalog,[(a,b)]))
        instruction = f"数据。仅写{pair[1]}和{pair[2]}的原始观测资料，省略所有结果与拟合参数，只写一个名词短语。"
        prompt = RULES + "\n" + instruction + "\n" + json.dumps({i:quote}, ensure_ascii=False)
        edit = verify(request(prompt,structured_schema("brief_qualify",{"数据":slot})),["数据"],{i:catalog[i]},request)
        if (edit and all(n in edit["数据"]["text"] for n in pair.groups())
                and not concerns({**fields,**edit},catalog)):
            fields.update(edit)
            return
