"""Generated associations must survive an independent reading. All inputs are synthetic."""
import pytest

from sciencemonitor import llm
from sciencemonitor.analysis_capacity import IncompleteAnalysis, content_hash
from sciencemonitor.research_preferences import UserPreferenceProfile


SOURCE_QUOTE = "We compared two synthetic sensors for estimating a liquid level."
SOURCE = "Sample calibration data. " * 50 + SOURCE_QUOTE
REASON = "文中比较了两种液位传感器的估计方法。可参考其对照设计，迁移至温度测量仍需另行验证。"
PRIOR = "间接相关。此前的建议可以直接用于温度测量。"
LEVEL = "方法借鉴"
FOCUS = "温度测量方法"


def engine():
    instance = object.__new__(llm.AnalysisEngine)
    instance.provider = "ollama_api"
    instance.config = {"ollama_api": {"num_ctx": 32768}}
    instance.user_preferences = UserPreferenceProfile(research_focus=[FOCUS])
    return instance


def audit(monkeypatch, *, deep=True, source=SOURCE, proposal=None, reading=None, provider="ollama_api",
          refs=None, interval="evidence", context=32768):
    service = engine()
    service.provider = provider
    service.config["ollama_api"]["num_ctx"] = context
    seen = []
    key = "relation_to_my_work" if deep else "recommendation"
    data = {key: PRIOR, "key_results" if deep else "body": "其他字段需保持原样。",
            "tags": ["隐藏的标签"], "evidence_quotes": refs if refs is not None else [SOURCE_QUOTE]}
    coverage = dict(source_hash=content_hash(source), chunks=[
        dict(start=0, end=len(source), evidence_status=interval, chunk_id="C0")])

    def ask(prompt, schema, name):
        seen.append(schema["name"])
        assert PRIOR not in prompt and "隐藏的标签" not in prompt
        assert FOCUS in prompt and name.startswith(schema["name"])
        if seen == ["relation_alignment"]:
            assert data["evidence_quotes"][0] in prompt and REASON not in prompt
            return dict(dict(reference="1", reason=REASON, level=LEVEL), **(proposal or {}))
        assert seen == ["relation_alignment", "relation_reading"]
        assert data["evidence_quotes"][0] not in prompt and "This title is hidden" not in prompt
        assert (proposal or {}).get("reason", REASON) in prompt
        if isinstance(reading, Exception):
            raise reading
        return dict(dict(level=LEVEL, scope="有条件待验"), **(reading or {}))

    monkeypatch.setattr(llm, "audit_claims", lambda payload, *_: payload)
    monkeypatch.setattr(service, "_run_structured", ask)
    out = service._review_payload(data, source, coverage, [], deep=deep, title="This title is hidden")
    assert data[key] == PRIOR
    for k in data.keys() - {key}:
        assert data[k] == out[k]
    return out, coverage["science_review"], seen


@pytest.mark.parametrize("deep", [True, False])
def test_alignment_is_grounded_and_blind_for_both_formats(monkeypatch, deep):
    out, review, calls = audit(monkeypatch, deep=deep)
    assert calls == ["relation_alignment", "relation_reading"]
    assert review["relation_status"] == "matched" and review["status"] == "quotes_located"
    evidence = out["relation_audit"]
    assert evidence["previous"] == PRIOR and evidence["accepted"]
    assert evidence["generation"]["reference"] == str(review["locations"][0]["index"])
    assert evidence["blind"]["level"] == LEVEL
    if deep:
        from sciencemonitor.deep_read_markdown import _normalize_relation_to_my_work_text
        relation = out["relation_to_my_work"]
        assert relation == LEVEL + "。" + REASON
        assert _normalize_relation_to_my_work_text(relation, tags=[]) == relation
    else:
        from sciencemonitor.article_summary_text import is_generic_sentence
        assert out["recommendation"] == REASON
        assert not is_generic_sentence(out["recommendation"])


@pytest.mark.parametrize("reading", [
    {"level": "间接相关"}, {"scope":"缺少限定"}, {"level":"无法判定"}, {"scope":"无法判定"},
    IncompleteAnalysis("truncated"), llm.AnalysisProviderInvalidOutput("ollama_api"),
    llm.AnalysisProviderTimeout("ollama_api", timeout_seconds=2),
])
def test_rejected_alignment_does_not_promote_or_overwrite(monkeypatch, reading):
    out, review, calls = audit(monkeypatch, reading=reading)
    assert len(calls) == 2 and review["status"] == review["relation_status"] == "needs_review"
    assert out["relation_to_my_work"] == PRIOR and not out["relation_audit"]["accepted"]
    assert "复核" in out["needs_manual_review"]


@pytest.mark.parametrize("proposal", [
    {"level":"外推"}, {"reference":"0"}, {"reference":"2"}, {"reason":""},
    {"reason": REASON+"错误地新增了99.2%这个数值。"},
    {"reason": REASON+"\n## 无关章节"}, {"reason": LEVEL+"。"+REASON},
    {"reason":"该模型估计的液位结果可直接用于所有温度传感器的实时校准。"},
])
def test_bad_candidate_or_application_is_flagged_without_replacement(monkeypatch, proposal):
    out, review, _ = audit(monkeypatch, deep=False, proposal=proposal)
    assert out["recommendation"] == PRIOR
    assert review["status"] == "needs_review" and not out["relation_audit"]["accepted"]
    assert "复核" in out["supplement"]


@pytest.mark.parametrize("settings", [
    {"interval":"references_only"}, {"refs":["Unknown synthetic sentence."]},
    {"source":SOURCE + SOURCE_QUOTE}, {"context":2048},
    {"source":"Synthetic data. " * 100 + "\nReferences\nDoe (2002). " + SOURCE_QUOTE},
])
def test_no_model_call_without_anchors_or_capacity(monkeypatch, settings):
    out, review, calls = audit(monkeypatch, **settings)
    assert not calls and review["status"] == "needs_review"
    assert out["relation_to_my_work"] == PRIOR


@pytest.mark.parametrize("settings", [
    {"provider":"openai_api"}, {"source":SOURCE_QUOTE}, {"refs":[]},
])
def test_short_or_unquoted_inputs_and_other_providers_keep_existing_path(monkeypatch, settings):
    out, _, calls = audit(monkeypatch, **settings)
    assert not calls and "relation_audit" not in out and out["relation_to_my_work"] == PRIOR


def test_alignment_prompts_change_generation_cache_identity(monkeypatch):
    service = engine()
    original = [service._task_key(task, SOURCE) for task in ("article_summaries","deep_reads")]
    monkeypatch.setattr(llm, "ALIGNMENT_RULES", ("Updated proposal rule", "Updated review rule"))
    assert all(service._task_key(task, SOURCE) != key
               for task, key in zip(("article_summaries","deep_reads"), original))


def test_direct_relevance_does_not_require_a_deployed_service(monkeypatch):
    rationale = "本文实际评估了两种传感器的测温误差，研究对象与测温方法这一问题一致。结果仅适用于本次测试条件。"
    quote = "We measured errors of two temperature sensors in the lab."
    source = "Sample calibration data. " * 50 + quote
    out, review, _ = audit(monkeypatch, source=source, refs=[quote],
                           proposal=dict(level="直接相关", reason=rationale),
                           reading=dict(level="直接相关", scope="仅述本研究"))
    assert out["relation_to_my_work"] == "直接相关。" + rationale
    assert review["relation_status"] == "matched"


@pytest.mark.parametrize("reading,expected", [({}, "quotes_located"), ({"scope":"缺少限定"}, "needs_review")])
def test_short_article_gets_independent_alignment(monkeypatch, reading, expected):
    out, review, calls = audit(monkeypatch, deep=False, source=SOURCE_QUOTE, reading=reading)
    assert calls == ["relation_alignment", "relation_reading"]
    assert review["status"] == expected
    assert out["recommendation"] == (REASON if not reading else PRIOR)
