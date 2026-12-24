from copy import deepcopy

import pytest

from sciencemonitor import scientific_brief as brief
from sciencemonitor.brief_scope import issue
from tests.test_scientific_brief import local


@pytest.mark.parametrize("label,quote,wrong,right", [
    ("结果", "The model matches the dayside observations but fails on the nightside.",
     "模型与观测吻合", "模型与日侧观测吻合，夜侧有偏差"),
    ("结果", "The maximum decay index and helicity normalized by flux distinguish events.",
     "螺旋度和衰减指数可以区分事件", "归一化螺旋度和最大衰减指数可以区分事件"),
    ("结果", "The fit fails on the second flyby. It matches both the field and density observations.",
     "模型同时匹配两次飞越", "第二次飞越的拟合失败，改进后能匹配磁场和密度"),
    ("结果", "Across the entire ensemble, 100% of samples have amplitudes ≤4.",
     "100%的振幅小于4", "在该组样本中所有振幅均不超过4"),
    ("结果", "Flux decreases at small pitch angles and increases at medium pitch angles.",
     "小俯仰角通量下降，中等俯仰角上升，存在能量转折", "小俯仰角通量下降，中等俯仰角上升"),
    ("方法", "We calculate χ² in the infrared band.",
     "在该波段提取光变曲线后计算卡方", "在该波段计算卡方统计量"),
    ("结论", "We propose that a wave drives the flow.", "波驱动该流动", "作者推测波驱动该流动"),
    ("结论", "A gradient can drive the flow.", "梯度驱动该流动", "梯度可能驱动该流动"),
])
def test_scope_recheck_applies_only_to_unqualified_text(label, quote, wrong, right):
    assert issue(label, wrong, quote)
    assert not issue(label, right, quote)


def test_corrections_must_pass_scope_and_model_and_cache_rechecks(local,monkeypatch):
    engine, row, calls = local
    row["abstract"] = row["abstract"].replace("Density increased by 25% during the main phase.",
        "Density increased by 25% on the dayside and decreased on the nightside.")
    ask = engine._run_structured
    def model(prompt,schema,name,**kw):
        if schema["name"]=="brief_qualify":
            assert "nightside" in prompt and "accelerometer" not in prompt
            return dict(结果=dict(refs=[4],text="日侧密度增加25%，夜侧下降"))
        return ask(prompt,schema,name,**kw)
    monkeypatch.setattr(engine,"_run_structured",model)
    result = engine.analyze_article(row,0)
    assert "日侧密度" in result.body
    assert calls[-1] == ("brief_check", ["结果"])
    assert brief.valid_brief(result.coverage, row["abstract"])
    calls.clear()
    assert engine.analyze_article(row,0).body == result.body and not calls
    old = deepcopy(result.coverage)
    old["science_review"]["fields"]["结果"]["text"] = "主相密度增加25%。"
    from sciencemonitor.summary_coverage import body_hash
    old["reviewed_hash"] = body_hash(*brief._render(old["science_review"]["fields"]))
    old["science_review"]["proof"] = brief._proof(old)
    assert not brief.valid_brief(old, row["abstract"])


def test_joint_bounds_and_flyby_polarity():
    assert issue("结论", "能量高于5或温度高于9时反演偏差变大",
                 "Inversion errors increase above roughly 5 eV and 9 K.")
    assert not issue("结果", "模型同时匹配两次飞越", "The model matches both flybys.")
    assert not issue("结果", "中等俯仰角出现能量转折",
                     "We find a transition at medium pitch angles.")


def test_detectors_from_independent_observations_trigger_combined_data_check():
    from sciencemonitor.brief_scope import concerns
    fields = {"数据": dict(text="使用AAA探测器测量温度", refs=[1]),
              "结果": dict(text="AAA与BBB给出相同温度", refs=[2])}
    cat = {1:dict(quote="We used AAA."), 2:dict(quote="Temperatures from AAA and BBB agree.")}
    assert "数据" in concerns(fields,cat)
    fields["数据"].update(text="使用AAA和BBB的测温数据",refs=[2])
    assert not concerns(fields,cat)


def test_dimensions_and_approximate_limit_must_be_explicit():
    assert issue("结论","二维模拟给出了上限","Efficiency decreases in a three‐ dimensional geometry.")
    assert not issue("结论","二维模拟给出了上限","We derived the upper bound in two dimensions.")
    assert issue("结果","偏离约8%时发生转换","Conversion occurs for deviations up to ~8%.")
    assert not issue("结果","偏离约8%以内时发生转换","Conversion occurs for deviations up to ~8%.")


def test_both_flybys_can_actually_match():
    assert not issue("结果", "模型同时匹配两次飞越观测", "The model matches both flyby observations.")


def test_qualifying_result_also_rechecks_instrument_pair_in_new_result():
    from sciencemonitor.brief_scope import concerns, qualify
    cat = {1:dict(quote="We used AAA measurements."),
           2:dict(quote="On the dayside, temperatures from AAA and BBB agree, unlike on the nightside.")}
    fields = {"数据":dict(text="使用AAA探测器测量温度",refs=[1]), "结果":dict(text="观测结果一致",refs=[2])}
    def model(prompt, schema):
        if schema["name"]=="brief_check":
            return {"结果":True, "数据":True}
        return dict(结果=dict(refs=[2],text="AAA与BBB的日侧温度一致，夜侧不一致"),
                    数据=dict(refs=[2],text="AAA与BBB的温度资料"))
    assert qualify(fields,cat,model,brief.SLOT,brief._verify) == ["结果","数据"]
    assert not concerns(fields,cat) and len(fields)==2


def test_end_of_sentence_decimal_limit_is_not_an_ensemble():
    reason = issue("结果", "观测振幅小于4", "Observed amplitudes were ≤4.")
    assert reason and "模拟" not in reason
    assert not issue("结果", "观测振幅不大于4", "Observed amplitudes were ≤4.")


def test_station_name_caption_and_group_qualification():
    assert issue("数据", "位于北河（Northbrook）台站的观测", "Measurements from a station at Northbrook, New Zealand.")
    assert not issue("数据", "Northbrook台站的观测", "Measurements from a station at Northbrook, New Zealand.")
    assert issue("数据", "两组数据的比较", "(a) Comparison of measurements with predictions.")
    assert issue("方法", "匹配固定与移动射线", "We compare the two motion classes under equal elevation.")
    assert issue("结果", "增强2 TECU", "We find 2 TECU on nearly repeated paths and 3 TECU on moving paths.")
    assert not issue("结果", "近似重复路径上增强2 TECU", "We find 2 TECU on nearly repeated paths and 3 TECU on moving paths.")


def test_flattened_exponents_must_not_be_guessed():
    quote = "We assume a mass of 4 × 1016 kg."
    assert issue("数据", "假定质量为4 × 1016 kg", quote)
    assert not issue("数据", "使用不同质量的模拟样本", quote)


def test_data_caption_replaced_using_new_body_sentence():
    from sciencemonitor.brief_scope import qualify
    caption = "(a) Comparison of simulated and observed plasma."
    citation = "We used the satellite data set in the study."
    source = caption + " " + citation
    cat = {1:dict(quote=caption,start=0,end=len(caption))}
    fields = dict(数据=dict(refs=[1],text="两组数据比较"))
    def request(prompt,schema):
        assert citation in prompt and caption not in prompt
        if schema["name"]=="brief_check":
            return {"数据":True}
        return dict(数据=dict(refs=[2],text="卫星实测数据集"))
    assert qualify(fields,cat,request,brief.SLOT,brief._verify,source)==["数据"]
    assert cat[2]["quote"]==citation and fields["数据"]["refs"]==[2]


def test_lower_bound_of_error_does_not_mean_low_error():
    assert issue("结果","模型误差较低","The model produces relative errors as low as 40%.")


def test_result_can_shorten_instrument_names_without_hiding_joint_measurements():
    from sciencemonitor.brief_scope import concerns
    cat = {1:dict(quote="We used AAA detectors."),
           2:dict(quote="Temperature from AAA and temperature from BBB agree.")}
    fields = {"数据":dict(text="使用AAA探测器测量温度",refs=[1]),
              "结果":dict(text="两组数据的温度一致",refs=[2])}
    assert "数据" in concerns(fields,cat)


def test_rewording_percent_as_everyone_preserves_sample_limit():
    quote = "Across the ensemble, 100% of particles remained stable."
    assert issue("结果", "粒子均保持稳定", quote)
    assert not issue("结果", "该组样本中粒子均保持稳定", quote)


def test_simulation_estimate_must_keep_the_authors_explicit_limit():
    from sciencemonitor import brief_scope
    sentence = "Our simulations assume a plane geometry."
    bound = "The estimated efficiencies therefore represent an upper bound."
    source = "We estimated transmission efficiency. " + sentence + " " + bound
    fields = dict(结果=dict(text="模拟的转换效率为20%。", refs=[1]), 结论=dict(text="转换机制可行。", refs=[1]))
    cat = {1:dict(start=0,end=36,quote=source[:36])}
    def model(prompt, schema):
        assert bound in prompt and sentence in prompt
        if schema["name"]=="brief_check":
            return {"结论":True}
        return dict(结论=dict(text="平面几何假设下的效率估计为上限",refs=[2,3]))
    review = {}
    assert brief_scope.needs_limits(fields,review)
    brief_scope.check_limits(fields,source,cat,model,brief.SLOT,brief._verify,review)
    assert not brief_scope.needs_limits(fields,review)
    assert "上限" in fields["结论"]["text"]
    assert cat[3]["quote"]==bound


def test_rewriting_does_not_lose_the_seasonal_comparison():
    from sciencemonitor.brief_scope import concerns
    fields = {"科学问题":dict(text="春季与秋季的变化有何区别？",refs=[1]),
              "结果":dict(text="秋季最多。",refs=[1])}
    cat = {1:dict(quote="The peaks occur in spring and autumn.")}
    assert "结果" in concerns(fields,cat)
    fields["结果"]["text"] = "春季和秋季均有峰值。"
    assert not concerns(fields,cat)


def test_detectability_does_not_count_as_data():
    assert issue("数据", "轨道测量可检索出目标参数", "This study demonstrates that flux can be retrieved from measurements.")
    assert not issue("数据", "模拟不同高度的观测", "We simulate observations at different altitudes.")


def test_damaged_exponent_rewrite_cannot_select_a_conclusion():
    from sciencemonitor.brief_scope import qualify
    fields = dict(数据=dict(text="模拟质量为4 × 1016 kg",refs=[1]),结论=dict(text="磁场可能被检测到。",refs=[2]))
    cat = {1:dict(quote="We simulate a mass of 4 × 1016 kg."),2:dict(quote="The field can be measured.")}
    def request(prompt, schema):
        assert "The field" not in prompt
        return {"数据":dict(text="模拟的天体质量",refs=[1])} if schema["name"]=="brief_qualify" else {"数据":True}
    assert qualify(fields,cat,request,brief.SLOT,brief._verify)==["数据"]
    assert "数据" in fields


def test_joint_data_use_original_inputs_instead_of_consistency_result():
    from sciencemonitor.brief_scope import concerns, qualify
    result = "The temperatures from AAA and from BBB are broadly consistent."
    inputs = "We used observations from AAA and BBB to study the plasma."
    source = result + " " + inputs
    fields = dict(数据=dict(text="AAA和BBB的温度具有一致性。",refs=[1]),
                  结果=dict(text="两台探测器的温度一致。",refs=[1]))
    cat={1:dict(start=0,end=len(result),quote=result)}
    assert "数据" in concerns(fields,cat)
    def request(prompt, schema):
        assert inputs in prompt
        if schema["name"]=="brief_check":
            return {"数据":True}
        return dict(数据=dict(text="使用AAA和BBB的等离子体观测",refs=[2]))
    assert qualify(fields,cat,request,brief.SLOT,brief._verify,source)==["数据"]
    assert fields["数据"]["refs"]==[2]


def test_mentioning_bound_is_not_enough_without_the_assumption_evidence():
    from sciencemonitor import brief_scope
    a, b, c = "The model explains the result.", "We assume plane propagation.", "The efficiencies represent an upper bound."
    source = " ".join((a,b,c))
    fields = dict(结果=dict(text="效率达到10%。",refs=[1]),结论=dict(text="假设平面传播时效率为上限。",refs=[3]))
    cat={i:dict(quote=q,start=source.index(q),end=source.index(q)+len(q)) for i,q in enumerate([a,b,c],1)}
    def request(prompt,schema):
        if schema["name"]=="brief_check":
            return {"结论":True}
        return dict(结论=dict(text="假定平面传播时的效率为上限",refs=[2,3]))
    brief_scope.check_limits(fields,source,cat,request,brief.SLOT,brief._verify,{})
    assert fields["结论"]["refs"]==[2,3]


def test_missing_input_falls_back_to_direct_simulation_range_with_own_quote():
    from sciencemonitor.brief_scope import recover_simulation
    direct = "We simulate a rocky body with a range of surface temperatures."
    source = "We used a particle code. " + direct + " The probe can detect a field."
    fields, cat = {}, {}
    def request(prompt,schema):
        assert direct in prompt and "probe" not in prompt and "code" not in prompt
        if schema["name"]=="brief_check":
            return {"数据": True}
        return {"数据":dict(text="模拟不同表面温度的岩质天体",refs=[1])}
    recover_simulation(fields,source,cat,request,brief.SLOT,brief._verify)
    assert fields["数据"]["refs"]==[1] and cat[1]["quote"]==direct


def test_detector_details_do_not_hide_joint_inputs_from_the_rest_of_the_article():
    from sciencemonitor import brief_scope
    single = "AAA records the flux with three detectors."
    both = "We use satellite data from AAA and BBB observations."
    fields = dict(数据=dict(text="AAA的三个探测器记录通量数据。", refs=[1]))
    cat = {1:dict(start=0,end=len(single),quote=single)}
    def request(prompt, schema):
        assert both in prompt
        if schema["name"] == "brief_check":
            return {"数据":True}
        return dict(数据=dict(text="AAA和BBB的联合观测数据",refs=[2]))
    review = {}
    assert brief_scope.needs_joint_search(fields,review)
    brief_scope.joint_search(fields,single+" "+both,cat,request,brief.SLOT,brief._verify,review)
    assert not brief_scope.needs_joint_search(fields,review)
    assert fields["数据"]["refs"] == [2]


def test_conditional_existence_requires_a_condition_not_just_a_possible_mechanism():
    quote = "If the existence of the hot component is confirmed, it may be related to rapid heating."
    assert issue("结论","高温组分可能与快速加热有关",quote)
    assert not issue("结论","若确认存在高温组分，则其可能与快速加热有关",quote)
