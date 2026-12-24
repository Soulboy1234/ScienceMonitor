"""An evidence-bound reading brief. Only supported sentences survive publication."""
from __future__ import annotations

import json
import re

from . import brief_reread, brief_scope, brief_title
from .analysis_capacity import (IncompleteAnalysis, ScientificConflict, complete_manifest, content_hash,
                                envelope_size, generation_guard, prepare_source, reusable_analysis)
from .claim_review import evidence_spans
from .evidence_units import whole_numbers
from .llm_contracts import structured_schema, text_array
from .prompt_assets import prompt_requirement_lines
from .result_numbers import problem
from .run_events import active_run
from .science_review import REVIEW_VERSION, scientific_conflicts, synthesis_issues
from .task_model import route_key
from .utils import clean_title_text

LABELS = ("科学问题", "数据", "方法", "结果", "结论")
RULES = "\n".join(prompt_requirement_lines("scientific_brief.md"))
CHECK = "\n".join(prompt_requirement_lines("scientific_brief_check.md"))
REPAIR = "重新查找有直接证据的一项核心事实。只写一句话，去掉数字和复杂限定，保留关键条件与趋势。数据项写材料来源、设备或模拟场景即可。只写以下栏目。"
TEXT = {"type": "string"}
SLOT = structured_schema("field", dict(refs={"type": "array", "items": {"type": "integer"}, "maxItems": 2},
                                       text=TEXT))["schema"]
EXTRACT = structured_schema("brief_extract", dict(chinese_title=TEXT, tags=text_array(0, 8), **dict.fromkeys(LABELS, SLOT)))
BODY = re.compile("".join(f"「{label}」([^「」]+)" for label in LABELS))
UNSAFE = re.compile(r"[/]{2}|[\x00-\x1f<>#\[\]`{}「」]|人工复核|待核|^\d+[、.]\s|\b[CFQ]\d+\s")


class BriefUnavailable(IncompleteAnalysis):
    """The material does not support even a partial reading brief."""


def enabled(engine):
    return (getattr(engine, "provider", None) == "ollama_api" and getattr(engine, "config", {}).get("local_ollama_only")
            and engine.config.get("article_summaries", {}).get("grounded_brief") is True)


def read_fields(body):
    match = BODY.fullmatch(body or "")
    return dict(zip(LABELS, match.groups())) if match else {}


def _render(fields):
    sentences = {k: fields[k]["text"] if k in fields else "现有材料未能明确这一项。" for k in LABELS}
    body = "".join(f"「{k}」{v}" for k, v in sentences.items())
    summary = next((sentences[k] for k in ("结果", "结论", "科学问题", "方法", "数据") if k in fields), "")
    return body, summary, sentences["结论"] if "结论" in fields else summary


def _dump(data):
    return json.dumps(data, ensure_ascii=False, separators=(",", ":"))


def _selected(source, prepared):
    """Map chunk selections back to the original, never cite reduction prose."""
    for node in json.loads(prepared.split("\n", 1)[1]):
        for fact in node["facts"]:
            quote = fact["quote"]
            pos = source.find(quote, node.get("start", 0), node.get("end", len(source)))
            if pos >= 0:
                yield pos, pos + len(quote)


def _catalog(source, prepared, budget):
    priority = spans = list(evidence_spans(source))
    if prepared != source:
        selected = list(_selected(source, prepared))
        # Supplement the block selections with original purpose, methods and discussion sentences.
        signal = re.compile(r"\b(?:we|our|observations?|measurements?|data|results?|conclude|suggest|found|show|find)\b"
                            r"|本文|本研究|结果表明|观测数据", re.I)
        relevant = [p for p in spans if signal.search(source[slice(*p)])]
        budget = min(budget, 14500)
        priority = spans[:12] + relevant[-10:] + [p for p in spans if any(
            a < p[1] and p[0] < b for a, b in selected)] + spans[-10:] + relevant + spans
    chosen = {}
    for a, b in priority:
        if (a, b) in chosen or not whole_numbers(source, a, b):
            continue
        size = len(_dump(source[a:b]).encode()) + 12
        if size <= budget:
            chosen[a, b] = dict(start=a, end=b, quote=source[a:b])
            budget -= size
    return {i: chosen[p] for i, p in enumerate(sorted(chosen), 1)}


def _candidate(raw, label, catalog):
    if not isinstance(raw, dict) or not isinstance(raw.get("text"), str):
        return None
    text = clean_title_text(raw["text"]).rstrip("。！？?！")
    refs = raw.get("refs")
    if (not 4 <= len(text) <= 160 or UNSAFE.search(text) or not re.search("[一-鿿]", text)
            or not isinstance(refs, list) or not 1 <= len(refs) <= 2
            or not all(type(i) is int and i in catalog for i in refs) or len(set(refs)) != len(refs)):
        return None
    evidence = [catalog[i]["quote"] for i in refs]
    cited = "\n".join(evidence)
    if label == "数据":
        if brief_reread.missing_names(text, cited):
            return None
        station = re.search(r"\bstation at ([A-Z][a-z-]+),", cited)
        if station and re.search("站|位于|地处|坐落", text) and station[1].casefold() not in text.casefold():
            text = re.sub(r"^[^，。；、（）()站]{1,34}站(?:[（(][^）)]*[）)])?的", station[1] + "站的", text)
            if station[1] not in text:
                return None
        if "不同" in text and not re.search("differ|var[iy]|cases|chang|multiple|several|range|compar|不同|变化", cited, re.I):
            return None
        if re.search("观测|测量|实测", text) and not re.search(r"observ|measur|data|record|campaign|images|spectr|readings|采集|观测|测量", cited, re.I):
            return None
        if re.search(r"(?:代码|程序|软件|模拟工具)$", text) and not re.search("输入|参数|条件|观测|工况|数据", text):
            return None
    if re.search(r"\b(?:under|over)[ -]?sampl", cited, re.I) and re.search(r"(?<![不未])(?:匹配|相同|一致)", text):
        return None
    if brief_reread.conflict(text, cited):
        return None
    if problem(text, evidence) or scientific_conflicts("", cited, {"body": text}) or synthesis_issues(cited, {"body": text}):
        return None
    return dict(text=text + ("？" if label == "科学问题" else "。"), refs=refs)


def _verify(draft, labels, catalog, request):
    candidates = {k: item for k in labels if (item := _candidate(draft.get(k), k, catalog))}
    if not candidates:
        return {}
    pairs = {k: [v["text"], [catalog[i]["quote"] for i in v["refs"]]] for k, v in candidates.items()}
    schema = structured_schema("brief_check", dict.fromkeys(pairs, {"type": "boolean"}))
    decisions = request(CHECK + "\n" + _dump(pairs), schema)
    return {k: v for k, v in candidates.items() if decisions.get(k) is True}


def _proof(record):
    review = record["science_review"]
    values = [record["source_hash"], record["reviewed_hash"], review["locations"], review["fields"],
              review["title_review"], review["reread"], review["retries"]]
    return content_hash(json.dumps(values, sort_keys=True))


def valid_brief(record, source=None):
    """Bind each surviving field to its evidence and to the exact published summary."""
    from .summary_coverage import body_hash
    review = record["science_review"]
    try:
        fields, locations = review["fields"], review["locations"]
        title, revision = review["title_review"], review["reread"]
        if (title["version"] != brief_title.VERSION or not title["title"].strip()
                or title["status"] not in ("accepted", "revised", "original")
                or (revision.get("qualified") and revision.get("scope_version") != brief_scope.VERSION)
                or revision["version"] != brief_reread.VERSION or set(revision["decisions"]) != set(LABELS)
                or any(v not in brief_reread.ACTIONS for v in revision["decisions"].values())
                or not set(revision["changed"]) <= fields.keys() or brief_reread.duplicate_fields(fields)):
            return False
        if (review["brief"] != SIGNATURE or review["relation_status"] != "not_requested"
                or not {"科学问题", "结果"} <= fields.keys() <= set(LABELS) or len(fields) < 3
                or (len(fields) < len(LABELS) and review.get("lookup_version") != LOOKUP_VERSION)
                or len(fields) != review["checked_claims"] or review["proof"] != _proof(record)
                or record["reviewed_hash"] != body_hash(*_render(fields))):
            return False
        catalog = {i: v for i, v in enumerate(locations, 1)}
        if source is not None and any(source[r["start"]:r["end"]] != r["quote"] for r in locations):
            return False
        return (all(_candidate(v, k, catalog) == v for k, v in fields.items())
                and not brief_scope.concerns(fields, catalog) and not brief_scope.needs_limits(fields, revision)
                and not brief_scope.needs_joint_search(fields, revision))
    except (AttributeError, KeyError, IndexError, TypeError, ValueError):
        return False


LOOKUP = "\n".join(prompt_requirement_lines("scientific_brief_lookup.md"))
HINTS = {
    "科学问题": r"investigat|examin|study|unclear|purpose|objective|aim|研究|目的",
    "数据": r"simulat.{0,110}(?:differ|vary|several|range)|we (?:model|simulate|initialize|impose)\b|(?:initial|boundary) conditions|"
            r"\bwe (?:use|utiliz|run|assume|set|analy|investigat).*?(?:observ|data|conditions|cases|measurements)|"
            r"cases differ|observations (?:from|came)|input parameters|采用.{0,20}(?:数据|工况)|观测资料",
    "方法": r"analy|model|comput|develop|technique|method|calculat|compar|correlat|simulat|方法|计算|分析",
    "结果": r"find|found|result|show|reveal|increas|decreas|发现|结果|表明",
    "结论": r"conclu|suggest|imply|indicati|indicate|because|may |support|结论|可能|认为",
}
LOOKUP_VERSION = content_hash(LOOKUP + str(HINTS))
SIGNATURE = content_hash(json.dumps(["brief-v2", RULES, CHECK, REPAIR, EXTRACT, LOOKUP_VERSION,
                                    brief_title.VERSION, brief_reread.VERSION], sort_keys=True))


def _lookup(title, source, missing, catalog, request, budget):
    """Search the original again by field, including sentences absent from the first selection."""
    spans = [(a, b) for a, b in evidence_spans(source) if whole_numbers(source, a, b)]
    selected = {}
    for label in missing:
        def score(pair):
            text = source[slice(*pair)]
            direct = bool(re.search(r"\b(?:we|our|here|this study)\b|本文|本研究", text, re.I))
            return (bool(re.search(HINTS[label], text, re.I)), direct, not re.search(r"et al\.", text, re.I))
        remaining = min(6300, budget) // len(missing)
        inputs = [p for p in spans if score(p)[0]] if label == "数据" else []
        for a, b in sorted(inputs or spans, key=score, reverse=True):
            cost = len(_dump(source[a:b]).encode()) + 12
            if (a, b) not in selected and cost <= remaining:
                selected[a, b] = dict(start=a, end=b, quote=source[a:b])
                remaining -= cost
    if not selected:
        return {}
    by_start = {v["start"]: i for i, v in catalog.items()}
    choices = {by_start.get(v["start"], i): v for i, v in enumerate(selected.values(), max(catalog, default=0) + 1)}
    refs = {"type": "array", "minItems": 1, "maxItems": 1, "items": {"type": "integer"}}
    slot = structured_schema("item", dict(refs=refs, text=TEXT))["schema"]
    prompt = "\n".join((LOOKUP, brief_reread.hints(source), title, "、".join(missing),
                        _dump({i: v["quote"] for i, v in choices.items()})))
    draft = request(prompt, structured_schema("brief_lookup", dict.fromkeys(missing, slot)))
    catalog.update(choices)
    return _verify(draft, missing, choices, request)


def _finish_fields(title, source, draft, verified, reread, catalog, settings, request):
    """Review the assembled brief after independent repairs, including newly introduced collisions."""
    denied = {k: brief_reread.normalized(draft.get(k)) for k in LABELS if reread["decisions"][k] == "纠错"}

    def remove_rejected():
        for k, original in denied.items():
            if original and brief_reread.normalized(verified.get(k)) == original:
                verified.pop(k)

    remove_rejected()
    repeated = brief_reread.duplicate_fields(verified)
    targets = brief_reread.focus_targets(title, source, verified)
    targets.update({k: "和其他栏目重复，请另找对应证据" for k in LABELS if k in repeated})
    for k in LABELS:
        if k not in verified:
            targets[k] = "初稿有误，请另选原句纠正" if k in denied else "重新检索对应的原文信息，找不到依据留空"
    reread["focused"] = list(targets)
    if targets:
        schema = structured_schema("brief_focus", dict.fromkeys(targets, SLOT))
        verified.update(brief_reread.focus(title, source, verified, targets, catalog, settings, request, schema, _verify))
    reread["qualified"] = brief_scope.qualify(verified, catalog, request, SLOT, _verify, source)
    if brief_scope.recover_simulation(verified, source, catalog, request, SLOT, _verify):
        reread["simulation_inputs"] = True
    brief_scope.joint_search(verified, source, catalog, request, SLOT, _verify, reread)
    brief_scope.check_limits(verified, source, catalog, request, SLOT, _verify, reread)
    if reread["qualified"]:
        reread["scope_version"] = brief_scope.VERSION
    remove_rejected()
    for k in brief_reread.duplicate_fields(verified):
        verified.pop(k)
    reread["changed"] = [k for k in verified if verified[k] != _candidate(draft.get(k), k, catalog)]


def _write(title, source, prepared, settings, request):
    prefix = RULES + "\n" + brief_reread.hints(source) + "\n题名 " + title + "\n原文行号与内容\n"
    estimate = envelope_size(settings, prefix + REPAIR, EXTRACT)
    budget = estimate["context"] - estimate["safety_margin"] - estimate["output_reserve"] - estimate["input_token_estimate"]
    catalog = _catalog(source, prepared, budget - 256)
    if not catalog:
        raise BriefUnavailable("没有可定位的科学原句。")
    prompt = prefix + _dump({i: r["quote"] for i, r in catalog.items()})
    draft = request(prompt, EXTRACT)
    chinese, title_review = brief_title.revise_title(title, draft.get("chinese_title"), request)
    initial = catalog.copy()
    revised, reread = brief_reread.reread(title, source, draft, LABELS, catalog, settings, request)
    verified = _verify(revised, LABELS, catalog, request)
    # Only optional enhancements can fall back to an independently checked draft.
    fallback = [k for k in LABELS if k not in verified and reread["decisions"][k] == "补充" and revised[k] != draft.get(k)]
    if fallback:
        verified.update(_verify(draft, fallback, initial, request))
    missing = [k for k in LABELS if k not in verified]
    repair_error = ""
    if missing:
        from .llm import AnalysisProviderInvalidOutput, AnalysisProviderTimeout
        repair = structured_schema("brief_repair", dict.fromkeys(missing, SLOT))
        try:
            edits = request(prompt + "\n" + REPAIR + "、".join(missing), repair)
            verified.update(_verify(edits, missing, initial, request))
            if remaining := [label for label in missing if label not in verified]:
                verified.update(_lookup(title, source, remaining, catalog, request, budget))
        except (AnalysisProviderInvalidOutput, AnalysisProviderTimeout) as exc:
            if not verified:
                raise
            repair_error = type(exc).__name__
    _finish_fields(title, source, draft, verified, reread, catalog, settings, request)
    if not verified:
        raise BriefUnavailable("现有材料中未能提取有原文支持的研究内容。")
    refs = sorted({r for value in verified.values() for r in value["refs"]})
    locations = [catalog[i] for i in refs]
    fields = {k: dict(text=v["text"], refs=[refs.index(i) + 1 for i in v["refs"]]) for k, v in verified.items()}
    body, one_sentence, recommendation = _render(fields)
    payload = dict(chinese_title=chinese, tags=draft.get("tags", []), body=body, one_sentence=one_sentence,
                   recommendation=recommendation, supplement="", evidence_quotes=[r["quote"] for r in locations])
    conflicts = scientific_conflicts(title, source, payload) + synthesis_issues(source, payload)
    if conflicts:
        raise ScientificConflict("。".join(conflicts))
    issues = [] if {"科学问题", "结果"} <= fields.keys() and len(fields) >= 3 else ["现有原文不足以概括研究问题与主要结果"]
    review = dict(version=REVIEW_VERSION, brief=SIGNATURE, relation_status="not_requested", fields=fields,
                  title_review=dict(title_review, title=chinese), reread=reread,
                  locations=locations, selected_claims=len(fields), checked_claims=len(fields), unselected_claims=0,
                  repair_attempted=missing, repair_error=repair_error, lookup_version=LOOKUP_VERSION,
                  issues=issues, status="needs_review" if issues else "quotes_located")
    return payload, review


def analyze(engine, row, source, key):
    from .summary_coverage import article_fields_hash, body_hash, reviewed_article
    cached = engine._read_json_cache("articles", key)
    if cached and reusable_analysis(cached, source=source, root=engine.root):
        record = cached["coverage"]
        if (record.get("model_route") == route_key(engine) and record.get("article_fields_hash") == article_fields_hash(cached)
                and reviewed_article(record, brief_source=source) and not record["science_review"].get("repair_error")
                and set(record["science_review"]["fields"]) == set(LABELS)
                and record["science_review"]["title_review"]["title"] == cached.get("chinese_title")):
            if run := active_run():
                run.set_work("model_analysis", 0)
                run.actions["article_cache_hits"] += 1
                run.emit(operation="article_cache", status="completed", science_status="quotes_located")
            return engine._article_from_payload(cached)
    title = row["title"]
    def estimate(text):
        if text != source:
            return RULES + title + text
        numbered = "".join(_dump(source[a:b]) + " " * 12 for a, b in evidence_spans(source))
        return RULES + brief_reread.hints(source) + title + REPAIR + " " * 320 + max((text, numbered), key=lambda s: len(s.encode()))
    prepared, coverage = prepare_source(engine, source, str(row["doi"] or row["fingerprint"]), "article", estimate, EXTRACT)
    retries = []

    def request(prompt, schema):
        name = schema["name"] + "_" + key
        try:
            return engine._run_structured(prompt, schema, name)
        except IncompleteAnalysis as exc:
            if getattr(exc.__cause__, "detail", "") != "output_length_limit_or_incomplete":
                raise
        retries.append(schema["name"])
        compact = "上次输出过长。直接输出简短 JSON，每项至多一句，不得重复空白。\n" + prompt
        return engine._run_structured(compact, schema, name + "_retry")
    with generation_guard(engine, coverage):
        payload, review = _write(title, source, prepared, engine.config["ollama_api"], request)
        review["retries"] = retries
        coverage.update(science_review=review, model_route=route_key(engine), article_fields_hash=article_fields_hash(payload),
                        reviewed_hash=body_hash(payload["body"], payload["one_sentence"], payload["recommendation"]))
        review["proof"] = _proof(coverage)
        result = engine._article_from_payload({**payload, "coverage": coverage})
    result.coverage.update(complete_manifest(engine, coverage))
    engine._write_json_cache("articles", key, {**payload, "coverage": result.coverage})
    return result
