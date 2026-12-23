"""Single-paper result writing and evidence checks for local full-text summaries."""
import json
import re

from . import fact_inventory, fact_writing, result_evidence, result_numbers
from .analysis_capacity import IncompleteAnalysis, ScientificConflict, content_hash
from .claim_review import GRADES
from .evidence_units import whole_numbers
from .llm_contracts import structured_schema
from .prompt_assets import prompt_requirement_lines


EDITION = "V10"
_ASSETS = {"draft": "numeric_draft", "audit": "evidence_check", "rewrite": "numeric_rewrite",
           "confirm": "evidence_check", "lead": "article_result_lead"}
RULES = {key: "\n".join(prompt_requirement_lines(name + ".md")) + "\n" for key, name in _ASSETS.items()}
SIGNATURE = content_hash(json.dumps([EDITION, RULES], sort_keys=True))
TEXT = {"type": "string"}


def enabled(engine, full_text):
    return (engine.provider == "ollama_api" and engine.config.get("local_ollama_only") is True
            and len(full_text or "") > 1000)


def pack(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def base_inventory(title, source):
    # V10 selected with the original unit boundaries and reviewed with the corrected ones.
    seed = fact_inventory.extract(source, 1650 - len(pack(title[:190]).encode()) - 3)
    with result_evidence.frozen_units():
        return result_evidence.select(source, seed)


def prepare(title, source):
    book = base_inventory(title, source)
    return book, "\n" + RULES["lead"] if book else ""


def requester(engine, source_hash):
    def request(phase, fields, content):
        name = "result_" + phase
        schema = structured_schema(name, fields)
        return engine._run_structured(RULES[phase] + pack(content), schema, name + "_" + source_hash[:16])
    return request


def _request(request, phase, content, fields=None):
    if not content:
        return {}
    result = request(phase, fields or dict.fromkeys(content, TEXT), content)
    if not isinstance(result, dict) or result.keys() != content.keys():
        raise IncompleteAnalysis("逐项写作或核查未返回全部字段 " + phase)
    return result


def _grade(sentence, source, refs, answer):
    fields = [s.strip() for s in re.split(r"[|｜]", answer)] if isinstance(answer, str) else []
    if len(fields) != 3 or fields[0] not in GRADES or not fields[2]:
        return dict(grade="格式待核", refs=[])
    choice, keys, reason = fields
    codes = [s.strip() for s in re.split("[,，、]", keys)]
    if not 1 <= len(codes) <= 3 or len(codes) != len(set(codes)) or any(k not in refs for k in codes):
        return dict(grade="编号待核", refs=[])
    spans, evidence = [], []
    for key in codes:
        row = refs[key]
        a, b = row["start"], row["end"]
        if not (0 <= a < b <= len(source) and source[a:b] == row["text"] and whole_numbers(source, a, b)):
            return dict(grade="原文边界待核", refs=[])
        spans.append([a, b])
        evidence.append(row["text"])
    issue = result_numbers.problem(sentence, evidence) if choice == "支持" else ""
    return dict(grade=issue or choice, raw=choice, reason=reason, refs=spans)


def _sentences(body, slots):
    by_span = {tuple(v["span"]): k for k, v in slots.items() if v["span"]}
    for i, m in enumerate(re.finditer(r"[^。！？；\n]+", body), 1):
        text = m[0].strip()
        if text:
            a = m.start() + m[0].index(text)
            span = [a, a + len(text)]
            yield by_span.get(tuple(span), "L" + str(i)), span, text


def _audit(body, slots, source, facts, request):
    refs, content, pending = {}, {}, {}
    serial = 0
    for key, span, text in _sentences(body, slots):
        code = f"Q{len(content)+1}"
        refs[code] = {}
        for row in result_evidence.retrieve(source, text, facts.get(key)):
            serial += 1
            refs[code]["E" + str(serial)] = row
        if not refs[code]:
            raise IncompleteAnalysis("主张缺少可独立核查的证据 " + key)
        content[code] = {"主张": text, "证据": {k: r["text"] for k, r in refs[code].items()}}
        pending[code] = key, span, text
    grades = _request(request, "audit", content)
    return {key: dict(_grade(text, source, refs[q], grades[q]), text=text, span=span)
            for q, (key, span, text) in pending.items()}


def _rewrite(source, facts, values, checked, request):
    todo = {}
    for (key, item), text in zip(facts.items(), values, strict=True):
        if text == "重" and any(not result_numbers.concern(item, s) for s in values):
            continue
        issue = result_numbers.concern(item, text)
        grade = checked.get(key, {}).get("grade", "缺项")
        if issue or grade != "支持":
            todo["P1" + key] = {"原句": item["text"], "原稿": text, "待查": issue or grade}
    proposals = _request(request, "rewrite", todo)
    review, pending = {}, {}
    for n, (code, proposal) in enumerate(proposals.items(), 1):
        key = code[2:]
        row = facts[key]
        if not result_numbers.preserves(row, todo[code]["原稿"], proposal):
            continue
        text = proposal.strip().removesuffix("。").strip()
        if any(s.strip().removesuffix("。").strip() == text for s in values):
            continue
        name, ref = f"Z{n}", f"E{5000+n}"
        review[name] = {"主张": text, "证据": {ref: row["text"]}}
        pending[name] = key, text, {ref: row}
    decisions = _request(request, "confirm", review)
    edits = {}
    for q, (key, text, refs) in pending.items():
        verdict = _grade(text, source, refs, decisions[q])
        if verdict["grade"] == "支持" and not any(r["text"] == text for r in edits.values()):
            edits[key] = dict(verdict, text=text, revised=True, before=checked.get(key))
    return edits


def finish(payload, coverage, title, source, facts, request):
    """Keep the already reviewed introduction. Every result is bound to its own final span."""
    rows = _request(request, "draft", {"P1": title[:190] + "\n" + fact_inventory.lines(facts)},
                    {"P1": fact_writing.shape(facts)})["P1"]
    if not isinstance(rows, list) or len(rows) != len(facts) or not all(isinstance(s, str) for s in rows):
        raise IncompleteAnalysis("本机逐项写作行数不完整")
    lead = str(payload.get("body") or "").strip()
    original, slots = fact_writing.assemble(facts, rows, lead)
    checked = _audit(original, slots, source, facts, request)
    edits = _rewrite(source, facts, rows, checked, request)
    revised = [edits[k]["text"] if k in edits else value for k, value in zip(facts, rows, strict=True)]
    body, slots = fact_writing.assemble(facts, revised, lead)
    if not any(r["span"] for r in slots.values()):
        raise IncompleteAnalysis("逐项写作缺少可用结果")
    claims, issues = [], []
    for key, span, text in _sentences(body, slots):
        row = edits.get(key) or checked.get(key)
        if not row or row["text"] != text:
            raise IncompleteAnalysis("终稿主张和核查记录不一致 " + key)
        if row["grade"] == "错误":
            raise ScientificConflict("正文存在经改写仍未解决的科学冲突 " + key)
        if row["grade"] != "支持":
            issues.append(key + " " + row["grade"])
        claims.append(dict(row, span=span, key=key))
    coverage["result_review"] = dict(protocol=EDITION, signature=SIGNATURE, body_hash=content_hash(body),
                                     source_hash=content_hash(source), claims=claims, issues=issues,
                                     review_hash=content_hash(json.dumps([slots, claims, issues], sort_keys=True)))
    return dict(payload, body=body, fact_rows=revised, writing_slots=slots,
                inventory_review=dict(original=original, applied=bool(edits)))


def valid_cache(payload, source):
    """A matching task key alone cannot establish the alignment of a saved result."""
    try:
        record = payload["coverage"]["result_review"]
        body = payload["body"]
        if (record["signature"] != SIGNATURE or record["protocol"] != EDITION
                or record["body_hash"] != content_hash(body) or record["source_hash"] != content_hash(source)):
            return False
        snapshot = [payload["writing_slots"], record["claims"], record["issues"]]
        if record["review_hash"] != content_hash(json.dumps(snapshot, sort_keys=True)):
            return False
        expected = list(_sentences(body, payload["writing_slots"]))
        if not any(k.startswith("F") for k, _, _ in expected) or len(record["claims"]) != len(expected):
            return False
        for row, (key, span, text) in zip(record["claims"], expected, strict=True):
            if (row["key"], row["span"], row["text"]) != (key, span, text):
                return False
            if row["grade"] == "支持" and not row["refs"]:
                return False
            if any(not 0 <= a < b <= len(source) or not whole_numbers(source, a, b) for a,b in row["refs"]):
                return False
        return True
    except (KeyError, TypeError, ValueError, AttributeError):
        return False
