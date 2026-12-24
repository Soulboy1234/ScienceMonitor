"""Synthetic title checks. The model callbacks are isolated from all providers."""
import json

import pytest

from sciencemonitor.brief_title import VERSION, revise_title


ORIGINAL = "Effects of solar wind pressure on the magnetopause during quiet periods"
RIGHT = "平静期太阳风压力对磁层顶的影响"
REVERSED = "磁层顶对太阳风压力的影响"


def run(proposed, *answers, original=ORIGINAL):
    calls = []

    def request(prompt, schema):
        item = json.loads(prompt.splitlines()[-1])
        assert item["original"] == original
        calls.append((schema["name"], item["title"]))
        answer = answers[len(calls) - 1]
        if isinstance(answer, Exception):
            raise answer
        return answer

    title, audit = revise_title(original, proposed, request)
    assert audit["version"] == VERSION and audit["reason"]
    return title, audit, calls


def test_unchanged_translation_still_gets_an_independent_review():
    title, audit, calls = run(RIGHT, dict(faithful=True, title=""))
    assert title == RIGHT and audit["status"] == "accepted"
    assert calls == [("brief_title_review", RIGHT)]


@pytest.mark.parametrize("proposed", [REVERSED, "", ORIGINAL, "平静期太阳风压力与磁层顶的关系"])
def test_new_translation_is_checked_again_without_showing_the_old_one(proposed):
    title, audit, calls = run(proposed, dict(faithful=False, title=RIGHT), dict(supported=True))
    assert title == RIGHT and audit["status"] == "revised"
    assert calls == [("brief_title_review", proposed), ("brief_title_check", RIGHT)]


@pytest.mark.parametrize("decision", [False, 1, "true", None])
def test_unconfirmed_alternative_is_not_used_even_if_the_first_vote_was_positive(decision):
    title, audit, _ = run(REVERSED, dict(faithful=True, title=RIGHT), dict(supported=decision))
    assert title == ORIGINAL and audit["status"] == "original"


@pytest.mark.parametrize("answer", [
    {}, None, dict(faithful=1, title=""), dict(faithful=False, title=REVERSED),
    dict(faithful=False, title=""), dict(faithful=True, title=[]),
    dict(faithful=True, title="", supported=False),
])
def test_invalid_or_rejected_answers_cannot_promote_the_rejected_translation(answer):
    title, audit, calls = run(REVERSED, answer)
    assert len(calls) == 1 and title == ORIGINAL and audit["status"] == "original"


@pytest.mark.parametrize(("original", "proposal", "reason"), [
    (ORIGINAL, ORIGINAL, "not_chinese"),
    (ORIGINAL, "文献内容概括待补充", "invalid_title"),
    (ORIGINAL, "太阳风压力" * 80, "invalid_title"),
    ("Ion density increased by 20%", "离子密度增加30%", "number_mismatch"),
    ("Ion density increased by 20%", "离子密度降低20%", "scientific_conflict"),
    ("Annular solar eclipse during a magnetic storm", "磁暴期间的日全食", "scientific_conflict"),
    ("Pitch angle distribution of ions", "离子螺距角分布", "scientific_conflict"),
    ("", RIGHT, "missing_original"),
])
def test_positive_model_vote_cannot_override_deterministic_guards(original, proposal, reason):
    title, audit, calls = run(proposal, dict(faithful=True, title=""), original=original)
    assert calls == ([("brief_title_review", proposal)] if original else [])
    assert title == original and audit == dict(version=VERSION, status="original", reason=reason)


@pytest.mark.parametrize("suffix", [
    "\n## 插入段落", "![[嵌入]]", "[外链](https://invalid.test)", "|别名", "<b>标题</b>",
    "&#91;链接&#93;", "%%注释%%", "\u202e内容", " #标签", "{{标题}}",
    " C3 结论", " ==高亮==", " **标题**", " &amp;#91;链接&amp;#93;",
])
def test_markup_in_suggested_title_is_not_rendered_or_stored_in_diagnostics(suffix):
    title, audit, calls = run(RIGHT, dict(faithful=False, title=RIGHT + suffix))
    assert title == ORIGINAL and audit["status"] == "original" and len(calls) == 1
    assert suffix not in str(audit)


def test_unsafe_source_cannot_inject_a_link_or_an_extra_line_on_fallback():
    title, audit, _ = run("", dict(faithful=False, title=""), original="Pressure [[note]]\n# test")
    assert "Pressure" in title and not any(marker in title for marker in ("[[", "\n", "#"))
    assert audit["status"] == "original"


@pytest.mark.parametrize("answers", [(TimeoutError(),), (dict(faithful=False, title=RIGHT), TimeoutError())])
def test_provider_failure_is_not_a_title_decision(answers):
    with pytest.raises(TimeoutError):
        run(REVERSED, *answers)


@pytest.mark.parametrize("original", [
    "Thermospheric response to solar activity",
    "Response of the thermosphere to solar activity",
])
def test_direction_is_bound_to_translated_parts_even_when_model_would_agree(original):
    bad = "太阳活动对热层的响应"
    good = "热层对太阳活动的响应"
    calls = []
    def ask(prompt, schema):
        stage = schema["name"]
        calls.append(stage)
        if stage == "brief_title_roles":
            parts = json.loads(prompt.splitlines()[-1])
            assert parts["driver"] == "solar activity" and "thermospher" in parts["respondent"].lower()
            assert bad not in prompt
            return dict(respondent="热层", driver="太阳活动")
        if stage == "brief_title_check":
            assert good in prompt and bad not in prompt
            return dict(supported=True)
        return dict(faithful=True, title="")
    title, audit = revise_title(original, bad, ask)
    assert title == good and audit["status"] == "revised"
    assert calls == ["brief_title_roles", "brief_title_check"]


def test_bad_role_translation_keeps_original():
    original = "Response of ions to radiation"
    title, audit = revise_title(original, "辐射对离子的响应", lambda *_:dict(driver="辐射", respondent=""))
    assert title == original and audit["status"] == "original"
