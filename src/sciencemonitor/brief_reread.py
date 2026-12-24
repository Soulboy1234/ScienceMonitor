"""Locate fresh context for an independent editorial pass on all five fields."""
import json
import re

from .analysis_capacity import IncompleteAnalysis, content_hash, envelope_size
from .claim_review import evidence_spans
from .evidence_units import whole_numbers
from .llm_contracts import structured_schema
from .prompt_assets import prompt_requirement_lines

RULES = "\n".join(prompt_requirement_lines("scientific_brief_reread.md"))
FOCUS_RULES = "\n".join(prompt_requirement_lines("scientific_brief_focus.md"))
ACTIONS = ("保留", "补充", "纠错")
EDIT = structured_schema("edit", dict(action={"type": "string", "enum": list(ACTIONS)},
    refs={"type": "array", "items": {"type": "integer"}, "maxItems": 2}, text={"type": "string"}))["schema"]
# Terminology constraints are conditional on the author's language. They supply no measurements.
TERMS = (
    (r"pitch[ -]angle", "pitch angle 指俯仰角，不合并各角度范围的能量阈值", r"磁通角|螺距角|投掷角|抛掷角"),
    (r"\bMFA\b", "磁场对齐坐标系不采集数据，须区分传感器与坐标分量，仪器未明确时只说测量量", r"仪器\s*MFA|MFA\s*(?:仪器|探测器|卫星|磁强计|测量|获取|测得|采集|记录|提供|探测)"),
    (r"\b(?-i:GOLD)\b", "GOLD 是搭载的远紫外成像光谱仪", r"GOLD\s*(?:号|任务)?(?:卫星|航天器)"),
    (r"mesosphere|lower thermosphere", "mesosphere 是中间层，lower thermosphere 是低热层，注意 MLT 的语境", r"中层顶层|中间层顶层|中下层热层|中低热层|中下热层"),
    (r"impulsive (?:peak|phase)", "impulsive 指脉冲相，区别于激波", r"激波(?:峰值|相)"),
    (r"\brefractor\b", "refractor 是折射望远镜", r"折反射"),
    (r"\bprominence[s]?\b", "太阳物理中 prominence 为日珥，filament 为暗条", r"\bprominences?\b"),
    (r"solar radii|heliocentric|R[_ ]*[{]?⊙", "距离保留量纲，太阳半径可写 R⊙", r"\d\s*(?:个|的)?日心距离"),
    (r"\bHough (?:modes?|functions?)\b", "保留 Hough 模态的阶数，antisymmetric 译反对称", r"霍夫变换"),
    (r"anti[ -]?symmetric", "antisymmetric 对应反对称，区别于一般非对称", r"非对称(?:模态|分量)"),
    (r"middle (?:solar )?corona", "middle corona 指日冕中部", r"中太阳日冕"),
    (r"\bL1\)?\s+requirement", "区分任务一级指标 L1 requirement 与拉格朗日点，写出指标含义", r"拉格朗[日治]点|日地\s*L1"),
    (r"kinetic Alfv[eé]n", "kinetic Alfvén wave 是动力学阿尔芬波，solitary 表示孤立波", r"孤立激阿尔"),
    (r"barrier[‐– -]lake", "barrier 与 lake 分别为势垒和湖泊，保留两个组成部分", r"屏障湖"),
    (r"magnetodisc|magnetodisk", "行星 magnetodisc 为磁层盘", r"磁盘"),
    (r"differential emission measure", "DEM 指微分发射量", r"数字高程模型|发射度测量"),
)
# Sentences about instruments, simulation inputs, and qualifiers are often outside the abstract.
FOCUS = (r"\b(?:data(?:set)?|observations?|measurements?|instrument|receiver|detector|analyzer|magnetometer|"
         r"used|acquired|recorded|measured|input|simulation[s]?|model parameters|boundary conditions)\b|数据|样本|仪器",
         r"\b(?:we|our)\b.{0,80}\b(?:compar\w+|fit\w*|comput\w+|deriv\w+|estimat\w+|appl\w+|assum\w+)|方法|分析",
         r"\b(?:results?|show\w*|found|find|suggest\w*|limit\w*|however|only|whereas|compared|increase\w*|decrease\w*)\b|结果|表明")
STATION = r"\bstation at [A-Z][a-z-]+,"
SPELLING = "数据项使用原句中 station at 后的台站英文原名，不猜译地点，不列旧站名"
VERSION = content_hash(json.dumps(["reread-v4", RULES, EDIT, TERMS, FOCUS, FOCUS_RULES, STATION, SPELLING], sort_keys=True))


def hints(source):
    selected = [hint for pattern, hint, _ in TERMS if re.search(pattern, source, re.I)]
    if re.search(STATION, source):
        selected.append(SPELLING)
    return "。".join(selected)


def conflict(text, evidence):
    return any(re.search(wrong, text, re.I) and re.search(pattern, evidence, re.I) for pattern, _, wrong in TERMS)


def missing_names(text, evidence):
    # A named instrument in the data field must be attested by its own citations.
    def fold(value):
        return re.sub(r"[\s‐‑–—−_-]", "", value).casefold()
    abbreviations = re.findall(r"(?<![a-zA-Z])[A-Z][A-Z0-9-]{2,}(?![a-zA-Z])", text)
    cited = fold(evidence)
    return [code for code in abbreviations if fold(code) not in cited]


def _context(source, seed, title):
    """Rank uncited passages by topic and role. Exclude bibliographies and split quantities."""
    spans = [(a, b) for a, b in evidence_spans(source) if whole_numbers(source, a, b)]
    terms = set(re.findall(r"\b[A-Z][A-Z0-9-]{2,}\b|[a-zA-Z]{6,}", title + " " + seed))
    terms -= {"These", "during", "results", "observations", "observed", "using"}

    def rank(pair):
        text = source[slice(*pair)]
        return (not re.search(r"et al\.|previous studies", text, re.I),
                len(terms.intersection(re.findall(r"[a-zA-Z0-9-]+", text))),
                bool(re.search(r"\b(?:we|our|this study)\b|本研究|本文", text, re.I)))

    ranked = sorted(spans, key=rank, reverse=True)
    groups = [[p for p in ranked if re.search(pattern, source[slice(*p)], re.I)] for pattern in FOCUS]
    groups += [spans[:12], spans[-12:][::-1]]
    for i in range(max(map(len, groups))):
        for group in groups:
            if i < len(group):
                yield group[i]


def _dump(data):
    return json.dumps(data, ensure_ascii=False, separators=(",", ":"))


def _passages(source, title, draft, catalog, budget):
    refs = {i for v in draft.values() if isinstance(v, dict) and isinstance(v.get("refs"), list)
            for i in v["refs"] if type(i) is int and i in catalog}
    used = {i: catalog[i]["quote"] for i in sorted(refs)}
    left = budget - len(_dump(used).encode())
    if left < 0:
        raise IncompleteAnalysis("复读请求无法容纳初稿的全部引文。")
    index = {(v["start"], v["end"]): i for i, v in catalog.items()}
    key = max(catalog, default=0)
    for pair in _context(source, " ".join(used.values()), title):
        if left < 20:
            break
        if index.get(pair) in used:
            continue
        text = source[slice(*pair)]
        size = len(_dump(text).encode()) + 14
        if size > left:
            continue
        if pair not in index:
            key += 1
            index[pair] = key
            catalog[key] = dict(start=pair[0], end=pair[1], quote=text)
        used[index[pair]] = text
        left -= size
    return used


def reread(title, source, draft, labels, catalog, settings, request):
    fields = {k: draft.get(k) for k in labels}
    # An ID invented before retrieval must not become valid when the catalog grows.
    for k, item in fields.items():
        refs = item.get("refs") if isinstance(item, dict) else None
        if not isinstance(refs, list) or not all(type(i) is int and i in catalog for i in refs):
            fields[k] = None
    prefix = RULES + "\n" + hints(source) + "\n原题与初稿\n" + _dump([title, fields]) + "\n原文\n"
    schema = structured_schema("brief_reread", dict.fromkeys(labels, EDIT))
    size = envelope_size(settings, prefix, schema)
    free = size["context"] - size["safety_margin"] - size["output_reserve"] - size["input_token_estimate"]
    bank = _passages(source, title, fields, catalog, min(13500, free))
    choices = request(prefix + _dump(bank), schema)
    record = dict(version=VERSION, decisions={}, changed=[])
    for k in labels:
        edit = choices.get(k)
        if not isinstance(edit, dict) or edit.get("action") not in ACTIONS:
            raise IncompleteAnalysis("复读判定不完整。")
        action = record["decisions"][k] = edit["action"]
        if action == "保留":
            continue
        if action == "纠错":
            fields[k] = None
        refs = edit.get("refs")
        if (edit.get("text") and isinstance(refs, list) and refs
                and all(type(i) is int and i in bank for i in refs)):
            fields[k] = edit
    return fields, record


def normalized(value):
    return re.sub(r"[\s。！？?!，,]+", "", value.get("text", "")).lower() if isinstance(value, dict) else ""


def duplicate_fields(fields):
    seen, duplicates = set(), set()
    for label in ("数据", "方法", "结果", "结论", "科学问题"):
        text = normalized(fields.get(label))
        if text and text in seen:
            duplicates.add(label)
        seen.add(text)
    return duplicates


def focus_targets(title, source, fields):
    """Signals for additional context. Never infer a missing fact from a pattern."""
    data = normalized(fields.get("数据"))
    method = normalized(fields.get("方法"))
    result = normalized(fields.get("结果"))
    needs = {}
    if re.search(r"观测结束后|任务结束后|后续观测|有望|将搭载", data):
        needs["数据"] = "寻找主要观测设备及其直接测量量，不能仅描述辅助观测或预期用途"
    if re.search(r"望远镜|口径|焦距|保证|连续性|天气条件|晴天", data) and re.search("counting|records?|database", title, re.I):
        needs["数据"] = "提取数据库中的实际观测量、计数方式或记录时段，省略仪器规格及场址条件"
    if ("雷达" in data and not re.search("卫星|星载", data)
            and re.search(r"satellite.{0,30}(?:observations|measurements|data)", source, re.I)):
        needs["数据"] = "若是联合观测同时写出地面和卫星资料，区分本文与他人研究"
    if re.search(r"(?:数据|资料|记录|样本)$", method) and not re.search(
            "统计|比较|对比|计算|分析|反演|筛选|拟合|处理|重建|估计", method):
        needs["方法"] = "交代作者具体怎样利用数据，不要复述数据来源"
    seasons = [zh for en, zh in (("winter", "冬"), ("summer", "夏"), ("spring", "春"), ("autumn", "秋"))
               if en in title.lower() or zh in title]
    if len(seasons) > 1 and not all(s in result for s in seasons):
        needs["结果"] = "核对各季节的差异，写出各自对应的时段与主要发现"
    if re.search(r"\bL1\)?\s+requirement", source, re.I):
        for key, field in fields.items():
            if "L1" in field["text"] and not re.search("指标|要求|一级", field["text"]):
                needs[key] = "用作者定义的任务指标说明缩写，若无明确定义则省略缩写及倍数，保留模拟条件"
    if "俯仰角" in result and re.search("转折|反转|过渡能量", result):
        needs["结果"] = "分别说明各角度范围的变化方向，省略无法精确对应到角度区间的能量阈值"
    return needs


def focus(title, source, fields, targets, catalog, settings, request, schema, verify):
    prefix = (FOCUS_RULES + "\n" + hints(source) + "\n" + _dump([title, targets, fields]) + "\n原文\n")
    size = envelope_size(settings, prefix, schema)
    free = size["context"] - size["safety_margin"] - size["output_reserve"] - size["input_token_estimate"]
    bank = _passages(source, title, fields, catalog, min(11000, free))
    edits = request(prefix + _dump(bank), schema)
    return verify(edits, targets, {i: catalog[i] for i in bank}, request)
