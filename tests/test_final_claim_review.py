"""Synthetic claim audit contracts, without provider calls or article data."""
import json

import pytest

from sciencemonitor import claim_review as claims
from sciencemonitor.science_review import review_evidence


QUOTE = "We compared two synthetic sensors in a laboratory test."
PROPOSAL = "文中采用两种液位传感器作对照，其他场景仍需另行验证。"
PRIOR = "原有建议可用于所有传感器"
LEVEL = "方法借鉴"


def vote(text, ref="S1", decision="支持", revision="", quote=QUOTE):
    return dict(role="其他", span=text, quote=quote, refs=[ref], reason="本次试验的范围",
                decision=decision, revision=revision)


def parse(prompt, schema):
    assert schema["name"] == "claim_audit"
    head, values = prompt.rsplit("\n逐项核查\n", 1)
    items = json.loads(values)
    assert list(items) == schema["schema"]["required"]
    return items, json.loads(head.rsplit("\n原文\n", 1)[1])


def draft(n):
    return {"body": "".join(f"对照试验的传感器编号为{i}。" for i in range(n)),
            "evidence_quotes": [QUOTE]}


def test_all_groups_checked_in_reverse_with_late_disagreement():
    calls = []

    def ask(prompt, schema):
        items, _ = parse(prompt, schema)
        second = prompt.startswith("先还原")
        calls.append((second, list(items)))
        return {k: vote(t, decision="材料不足" if second and k == "C15" else "支持")
                for k, t in items.items()}

    scope = claims.audit_claims(draft(15), QUOTE, ask, True)["scope_review"]
    ids = [f"C{i}" for i in range(1, 16)]
    assert list(scope["claims"]) == ids and not scope["unselected"]
    assert calls == [(flag, part) for i in range(0, 15, 7) for flag, part in
                     [(False, ids[i:i+7]), (True, ids[i:i+7][::-1])]]
    assert scope["issues"] == ["C15 换序核查不一致"]


def test_edit_offsets_follow_original_across_batches_and_pairs_do_not_overflow():
    data = draft(9)

    def ask(prompt, schema):
        items, _ = parse(prompt, schema)
        assert len(items) <= 7
        if prompt.startswith("先还原"):
            assert all("R" + key[1:] in items for key in items)
            assert all("C" + key[1:] in items for key in items)
        return {k: vote(t) if k.startswith("R") else vote(t, decision="缺限定", revision="本次"+t)
                for k, t in items.items()}

    out = claims.audit_claims(data, QUOTE, ask, True)
    assert out["body"] == data["body"].replace("对照", "本次对照")
    assert not out["scope_review"]["issues"]
    assert len(out["scope_review"]["changes"]) == 9


def test_disjoint_source_groups_cannot_borrow_a_prior_reference(monkeypatch):
    other = "A separate comparison used different sensors."
    source = QUOTE + "\n" + other

    def choose(source, items):
        text = QUOTE if "C1" in items else other
        start = source.index(text)
        return {"S1": dict(start=start, end=start+len(text), text=text)}

    def ask(prompt, schema):
        items, refs = parse(prompt, schema)
        return {k: vote(t, quote=next(iter(refs.values()))) for k, t in items.items()}

    monkeypatch.setattr(claims, "scope_evidence", choose)
    scope = claims.audit_claims(draft(8), source, ask, True)["scope_review"]
    assert scope["issues"] == ["C8 待复核"]
    assert [source[a:b] for a,b in scope["offsets"].values()] == [QUOTE, other]


@pytest.mark.parametrize("source", [QUOTE, ""])
def test_no_response_or_missing_evidence_cannot_clear_remaining_claims(source):
    out = claims.audit_claims(draft(9), source, lambda *_: {}, True)
    coverage = {}
    review_evidence(out, source, coverage)
    review = coverage["science_review"]
    assert review["status"] == "needs_review"
    assert (review["selected_claims"], review["unselected_claims"], review["checked_claims"]) == (9, 0, 0)
    assert all(f"C{i} 待复核" in " ".join(review["issues"]) for i in range(1, 10))


def align(*, deep=False, prior=PRIOR, proposal=PROPOSAL, reject=False, body="试验记录。", bad_final=False,
          append=""):
    key = "relation_to_my_work" if deep else "recommendation"
    main = "key_results" if deep else "body"
    seen = []

    def ask(prompt, schema):
        if schema["name"] == "relation_alignment":
            return dict(reference="1", reason=proposal, level=LEVEL)
        if schema["name"] == "relation_reading":
            return dict(level=LEVEL, scope="无法判定" if reject else "有条件待验")
        items, refs = parse(prompt, schema)
        seen.extend(items.values())
        return {k: vote(t, next(iter(refs)), decision="材料不足" if
                        (t in prior or t in body or t in append or bad_final) else "支持") for k,t in items.items()}

    data = {key: prior, main: body, "evidence_quotes": [QUOTE]}
    out = claims.audit_claims(data, QUOTE, ask, True)
    out[main] += append
    coverage = {}
    review_evidence(out, QUOTE, coverage, deep=deep, alignment=("Test", ["测量方法"], ask))
    return out, coverage["science_review"], seen


@pytest.mark.parametrize("deep", [False, True])
def test_replaced_claim_is_archived_and_new_one_checked_twice(deep):
    out, review, seen = align(deep=deep)
    assert seen == [PRIOR, PROPOSAL[:-1], PROPOSAL[:-1]]
    assert review["status"] == "quotes_located"
    assert review["selected_claims"] == review["checked_claims"] == 1
    assert not out["scope_review"]["issues"]
    previous = out["relation_audit"]["previous_scope"]
    assert previous["issues"] == ["C1 材料不足"]
    assert previous["claims"]["C1"]["text"] == PRIOR


def test_alignment_cannot_clear_other_issues_or_new_unverified_claims():
    out, review, seen = align(body="正文采用原始传感器。", bad_final=True, append="新增采用其他传感器。")
    assert review["status"] == "needs_review" and review["relation_status"] == "matched"
    assert len(out["scope_review"]["issues"]) == 3
    assert seen.count("正文采用原始传感器") == 1
    assert "新增采用其他传感器" in seen and PROPOSAL[:-1] in seen


def test_no_initial_risks_still_checks_a_new_risky_recommendation():
    out, review, seen = align(prior="先前的测量建议。", bad_final=True)
    assert seen == [PROPOSAL[:-1]]
    assert review["status"] == "needs_review" and out["scope_review"]["issues"]


def test_replacement_without_risk_keywords_still_rechecked_after_retiring_an_issue():
    rationale = "文中比较两种液位传感器的估计方法，其他场景仍需另行验证。"
    out, review, seen = align(proposal=rationale, bad_final=True)
    assert len(seen) == 2 and seen[-1].rstrip("。") == rationale[:-1]
    assert review["status"] == "needs_review" and out["recommendation"] == rationale


def test_rejected_alignment_keeps_previous_issue():
    out, review, seen = align(reject=True)
    assert seen == [PRIOR] and out["recommendation"] == PRIOR
    assert review["status"] == "needs_review" and out["scope_review"]["issues"] == ["C1 材料不足"]


def test_mixed_capacity_fallback_preserves_late_missing_response():
    def ask(prompt, schema):
        items, _ = parse(prompt, schema)
        if len(items) > 1 or "C9" in items:
            return {}
        return {k: vote(t) for k,t in items.items()}

    out = claims.audit_claims(draft(9), QUOTE, ask, True)
    assert out["scope_review"]["issues"] == ["C9 待复核"]
    assert len(out["scope_review"]["second"]) == 8


@pytest.mark.parametrize("value, quote", [
    ("2小时", "We used a 2-minute interval in this test."),
    ("12公里", "The tested tracks had a length of 13 km."),
    ("25米", "The signal peak was measured at 125 m."),
])
def test_invalid_intervals_and_measurements_are_flagged_in_every_group(value, quote):
    def ask(prompt, schema):
        items, _ = parse(prompt, schema)
        return {k: vote(t, quote=quote) for k,t in items.items()}

    data = {"body": f"本文测量的间隔为{value}。" * 9}
    scope = claims.audit_claims(data, quote, ask, True)["scope_review"]
    assert len(scope["issues"]) == 9
    assert scope["binding"]["C9"]["checked"] != "支持"


def test_retired_dates_rechecked_across_the_entire_final_text():
    prior = "原有建议可用于3月12日的试验"
    out, review, _ = align(prior=prior)
    assert "3月12日 未定位日期" in out["relation_audit"]["previous_scope"]["issues"]
    assert review["status"] == "quotes_located"
    out, review, _ = align(prior=prior, body="3月12日测量。")
    assert "3月12日 未定位日期" in out["scope_review"]["issues"]
    assert review["status"] == "needs_review"


def test_retained_recommendation_claim_keeps_its_issue():
    out, review, _ = align(proposal=PRIOR+"。迁移至其他场景仍需另行验证。")
    assert review["status"] == "needs_review"
    assert "C1 材料不足" in out["scope_review"]["issues"]


def test_terminal_claim_edit_is_flagged_without_mutating_alignment():
    def ask(prompt, schema):
        if schema["name"] == "relation_alignment":
            return dict(reference="1", reason=PROPOSAL, level=LEVEL)
        if schema["name"] == "relation_reading":
            return dict(level=LEVEL, scope="有条件待验")
        items, _ = parse(prompt, schema)
        return {k: vote(t, decision="缺限定", revision="仅本次"+t) for k,t in items.items()}

    data = {"body": "试验记录。", "recommendation": "先前的测量建议。", "evidence_quotes": [QUOTE]}
    out = claims.audit_claims(data, QUOTE, ask, True)
    coverage = {}
    review_evidence(out, QUOTE, coverage, alignment=("Test", ["测量方法"], ask))
    assert out["recommendation"] == PROPOSAL
    assert out["scope_review"]["issues"] == ["C1 缺限定"]
    assert coverage["science_review"]["status"] == "needs_review"


def test_oversized_quantitative_sentence_cannot_silently_disappear():
    long = "采用卫星观测" + "在测试条件下" * 80 + "增加300%"
    out = claims.audit_claims(dict(body=long, evidence_quotes=[QUOTE]), QUOTE,
                              lambda *_: pytest.fail("oversized claim was truncated or dispatched"), True)
    coverage = {}
    review_evidence(out, QUOTE, coverage)
    review=coverage["science_review"]
    assert review["status"] == "needs_review"
    assert review["unselected_claims"] == 1
    assert review["selected_claims"] == review["checked_claims"] == 0
