from dataclasses import replace
from pathlib import Path

from tests.test_reporting import _sample_summary
from sciencemonitor.config import UserPreferenceProfile
from sciencemonitor.reporting import format_journal_section, build_report_recommendation_reason
from sciencemonitor.report_quality import usable_conclusion
from sciencemonitor.tag_review import review_generated_tags


def test_old_generic_sentence_replaced_with_existing_specific_result():
    summary=replace(_sample_summary(),one_sentence='文章围绕行星际环境，利用相关数据分析了行星际环境的变化特征。',
                    body='采用MAVEN离子数据约束火星磁层。结果表明IMF锥角增大时氧离子逃逸率降低30%。')
    # B1 also applies to local fallbacks: preserve the complete scientific parent.
    assert usable_conclusion(summary)==summary.body
    assert '变化特征' not in build_report_recommendation_reason(replace(summary,recommendation=''))


def test_insufficient_evidence_is_explicit_and_multitag_discovery_is_not_duplicated():
    summary=replace(_sample_summary(),one_sentence='该文主要涉及对象/其他行星/火星，建议结合原标题和摘要确认。',
                    body='利用相关数据分析了变化特征。',tags=['对象/其他行星/火星','事件/行星际驱动'])
    rendered='\n'.join(format_journal_section('JGR', [summary,summary],preferences=UserPreferenceProfile()))
    assert '窗口内文章数：1' in rendered and '今日新增' not in rendered
    assert '现有总结不足' in rendered
    assert '建议结合原标题' not in rendered and '利用相关数据' not in rendered


def test_solar_polar_does_not_become_terrestrial_aurora():
    title='Solar Polar Field Reversal Influences on the Solar Wind During Weak Polar Field Cycles 24 and 25'
    raw=['对象/太阳风','对象/太阳/极区磁场','对象/极区/极光','太阳磁场/极区']
    tags=review_generated_tags(raw,title_text=title,body_text='太阳极区磁场反转影响太阳风，采用PFSS重建日冕场。')
    assert not any(t.startswith('对象/极区') for t in tags)
    assert any(t.startswith('对象/太阳') for t in tags)
    earth=review_generated_tags(['对象/极区/极光'],title_text='Auroral response in the terrestrial polar cap during a geomagnetic storm')
    assert '对象/极区/极光' in earth


def test_unknown_instrument_acronym_requires_own_evidence():
    tags=review_generated_tags(['仪器/GRE','仪器/GRACE'], title_text='Thermospheric density',
                              body_text='CHAMP and GRACE observations constrain density.\n标签：#仪器/GRE')
    assert '仪器/GRE' not in tags
    assert '仪器/GRACE' in tags
    tags=review_generated_tags(['仪器/XYZ'], body_text='The XYZ instrument measures ion density.')
    assert '仪器/XYZ' in tags


def test_report_only_journal_table_uses_window_count_label(tmp_path):
    from datetime import date
    from sciencemonitor.reporting import build_report
    from tests.test_reporting import _write_minimal_report_project
    _write_minimal_report_project(tmp_path)
    summary=_sample_summary()
    text,_=build_report(date(2026,11,16),[summary],root=tmp_path,require_analysis=False)
    assert '| 期刊 | 窗口内文章数 |' in text
    assert '新增文章数' not in text
