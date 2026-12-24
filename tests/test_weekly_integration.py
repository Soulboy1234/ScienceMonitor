"""Cross-layer preservation tests: backlinks, cache identity, state and provider calls."""
from datetime import date
from pathlib import Path
import shutil
import json

import pytest
from unittest.mock import patch

from sciencemonitor.article_fetch import SummarySourceMaterial
from sciencemonitor.article_summaries import load_article_summary_template, load_existing_summary_result, summary_key
from sciencemonitor.llm import AnalysisEngine
from sciencemonitor.models import Paper
from sciencemonitor.pipeline import ScienceMonitor
from sciencemonitor.summary_coverage import MARKER, pending_review, read_coverage_marker, read_summary_fields
from sciencemonitor.article_summary_markdown import extract_summary_body

ROOT=Path(__file__).resolve().parents[1]


@pytest.mark.parametrize("brief", [False, True])
def test_hot_report_reuses_persisted_analysis_and_backlinks_keep_metadata(tmp_path, monkeypatch, brief):
    monkeypatch.setattr("sciencemonitor.task_model.installed_digest", lambda *args: "offline")
    monkeypatch.setenv('SCIENCEMONITOR_STATE_ROOT',str(tmp_path/'state'))
    monkeypatch.setenv('SCIENCEMONITOR_OUTPUT_ROOT',str(tmp_path/'out'))
    shutil.copytree(ROOT/'config',tmp_path/'config',ignore=shutil.ignore_patterns('local.paths.json'))
    cfg = tmp_path / 'config/analysis.json'
    settings = json.loads(cfg.read_text())
    settings['article_summaries']['grounded_brief'] = brief
    cfg.write_text(json.dumps(settings))
    monitor=ScienceMonitor(tmp_path)
    day=date(2026,11,16)
    monitor.storage.upsert_papers([Paper('warm','jgr_space_physics','JGR: Space Physics','JGR: Space Physics',
        'Thermospheric density during a geomagnetic storm','Observations show thermospheric density increased by 30%.',day,'10.1234/warm','https://example.test/warm',authors=['A Author'],topics=['thermosphere'],topic_labels=['热层'],tier='core',mode='full')])
    payload=dict(evidence_quotes=['Observations show thermospheric density increased by 30%.'],chinese_title='磁暴期间热层密度增加的观测',tags=['对象/热层/密度','事件/磁暴','信息来源/仅摘要'],
                 body='利用卫星观测比较磁暴前后热层密度，发现密度增加30%。',supplement='当前总结仅基于摘要和元数据生成。',
                 recommendation='卫星观测提供了磁暴期间热层密度变化的具体约束。',one_sentence='磁暴期间卫星观测的热层密度增加30%。')
    def model(prompt,schema,name,**kwargs):
        if schema["name"] == "brief_title_review":
            return dict(faithful=True, title="")
        if schema["name"] == "brief_reread":
            return {k: dict(action="保留", refs=[], text="") for k in schema["schema"]["properties"]}
        if schema['name'] == 'brief_extract':
            return dict(chinese_title=payload["chinese_title"], tags=payload["tags"],
                        科学问题=dict(refs=[1], text="热层密度如何变化"),
                        数据=dict(refs=[1], text="热层密度观测值"),
                        方法=dict(refs=[], text=""), 结果=dict(refs=[1], text="热层密度增加30%"),
                        结论=dict(refs=[], text=""))
        if schema['name'] == 'brief_check':
            return dict.fromkeys(schema['schema']['properties'], True)
        if schema['name'] in ('brief_repair', 'brief_lookup', 'brief_focus'):
            return {k: dict(refs=[], text="") for k in schema['schema']['properties']}
        if schema['name']=='claim_audit':
            evidence, claims = prompt.split("\n原文\n")[-1].split("\n逐项核查\n")
            return {key:dict(role='其他',span=text,quote=payload['evidence_quotes'][0],refs=[next(iter(json.loads(evidence)))],
                             reason='原文观测支持',decision='支持',revision='') for key,text in json.loads(claims).items()}
        if schema['name']=='relation_alignment':
            return dict(reference='1',reason='本文的密度观测提供了事件对照依据，向其他场景迁移仍需验证。',level='方法借鉴')
        if schema['name']=='relation_reading':
            return dict(level='方法借鉴',scope='有条件待验')
        return payload if schema['name']=='article_analysis' else dict(topic_insights=[],evidence_sections=[])
    material=SummarySourceMaterial(doi='10.1234/warm',title='Thermospheric density during a geomagnetic storm',
             journal='JGR: Space Physics',url='https://example.test/warm',authors=['A Author'],published_date=day.isoformat(),
             abstract='Observations show thermospheric density increased by 30%.',summary_text='Observations show thermospheric density increased by 30%.',source_kind='stored_abstract',abstract_only=True)
    try:
        with patch('sciencemonitor.article_summaries.resolve_summary_source_material',return_value=material) as resolver, patch.object(monitor.analysis_engine,'_run_structured',side_effect=model) as calls:
            _,cold=monitor.generate_windowed_report(day,upgrade_abstract_summaries=False)
            cold_count=calls.call_count
            stages = [c.args[1]['name'] for c in calls.call_args_list]
            expected = ({"brief_extract", "brief_check", "brief_repair", "brief_title_review", "brief_reread"} if brief
                        else {"claim_audit", "relation_alignment", "relation_reading"})
            assert expected | {"report_analysis"} <= set(stages)
            assert cold["summarized_count"] == 1 and cold["review_pending_count"] == 0
            assert cold.get("reread_count",0) == int(brief)
            assert cold.get("complete_brief_count",0) == 0
            note=next((tmp_path/'out/auto/article_summaries').glob('*.md'))
            text=note.read_text()
            assert '记录时间戳:' in text and 'sciencemonitor-analysis:' in text and 'sciencemonitor-summary:' in text
            expected_sentence = "热层密度增加30%。" if brief else payload["one_sentence"]
            assert read_summary_fields(text, extract_summary_body(text))["one_sentence"] == expected_sentence
            if brief:
                assert "「结果」热层密度增加30%。" in text and "需人工" not in text
            assert read_coverage_marker(text)['analysis_coverage']=='complete'
            _,hot=monitor.generate_windowed_report(day,upgrade_abstract_summaries=False)
            assert calls.call_count==cold_count and resolver.call_count==1
            assert hot.get("reread_count",0) == int(brief)
            assert hot['run_stats']['results']==dict(reused=1,created=0,updated=0,failed=0,pending=0)
            assert hot['run_stats']['coverage']=={'complete':1}
            monitor.analysis_engine = AnalysisEngine(tmp_path)
            with patch.object(monitor.analysis_engine, "_run_structured", side_effect=AssertionError("unexpected request")) as ask:
                _, restored = monitor.generate_windowed_report(day, upgrade_abstract_summaries=False)
                assert restored["run_stats"]["results"]["reused"] == 1
                assert resolver.call_count == 1
                ask.assert_not_called()

            note.write_text(MARKER.sub("", note.read_text()))
            row = monitor.storage.get_recent_papers(day, day)[0]
            template = load_article_summary_template(tmp_path / "config/templates/article_summary_template.md")
            legacy = load_existing_summary_result({summary_key(row):note}, row, template, tmp_path, persist_repairs=False)
            assert legacy.science_status == "needs_review"
            assert not monitor.analysis_engine.matches_route(legacy)
            assert pending_review(legacy, monitor.analysis_engine)
    finally:monitor.close()
