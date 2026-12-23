"""Regression cases for source-based tags and the manual candidate queue."""
import json
import shutil
from pathlib import Path
from types import SimpleNamespace

import pytest

from sciencemonitor.config import load_sources, load_topics
from sciencemonitor.deep_reads import _infer_additional_deep_read_tags
from sciencemonitor.tag_governance import (
    ensure_tag_governance_files, govern_pending_candidate_tag,
    promote_selected_pending_tags, refresh_pending_tag_files, resolve_existing_output_tag,
)
from sciencemonitor.tag_review import review_generated_tags
from sciencemonitor.tags import load_tag_taxonomy
from sciencemonitor.topics import TopicClassifier

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def project(tmp_path, monkeypatch):
    for name in ('OUTPUT_ROOT', 'DATA_ROOT', 'STATE_ROOT'):
        monkeypatch.delenv('SCIENCEMONITOR_' + name, raising=False)
    (tmp_path / 'config').mkdir()
    shutil.copyfile(ROOT / 'config/focus_tags.json', tmp_path / 'config/focus_tags.json')
    ensure_tag_governance_files(tmp_path, refresh_pending=True)
    return tmp_path


def test_fac_requires_supported_use_outside_references(project):
    # Xue et al. 10.1029/2022SW003381. The URL originally triggered FAC.
    title = 'Examining the Economic Costs of the 2003 Halloween Storm Effects on Aviation'
    body = 'We use flight data provided by https://ffac.ch/guide.\nReferences\nFACs and aurora. GNSS.'
    current = '对象/磁层/电流体系'
    assert current not in _infer_additional_deep_read_tags(project, metadata_title=title, full_text=body)
    assert current not in review_generated_tags([current], root=project, title_text=title,
                                               body_text=body, context='deep_read')
    observed = 'We measured FACs in the auroral ionosphere using Swarm satellite observations.'
    assert current in _infer_additional_deep_read_tags(project, metadata_title=title, full_text=observed)
    assert current not in _infer_additional_deep_read_tags(project, metadata_title=title,
                                                            full_text='Background\nFACs\nMethods\nFlight data.')


@pytest.mark.parametrize('title,body', [
    ('Heliospheric helium', 'Using Advanced Composition Explorer (ACE) Cosmic Ray Isotope Spectrometer data.'),
    ('Electron firehose instability in the plasma sheet', 'Multi-ion composition in a magnetospheric plasma.'),
])
def test_composition_is_not_automatically_a_thermosphere_topic(title, body):
    result = TopicClassifier(load_topics()).classify(
        SimpleNamespace(title=title, abstract=body, authors=[]), load_sources()[0])
    assert result.scope.decision == 'include'
    assert 'thermosphere' not in result.topics
    assert '对象/热层/成分' not in review_generated_tags(
        ['对象/热层/成分'], title_text=title, body_text=body, context='article_summary')


def test_roots_and_alias_consistency(project):
    tax = load_tag_taxonomy(project)
    assert resolve_existing_output_tag('对象/热层/质量密度', tax.preferred_labels) == ['对象/热层/密度']
    for tag, category in [('方法/反演A', 'model_method'), ('数据/样本B', 'instrument_data'),
                          ('事件/台风', 'event_driver'), ('对象/太阳风/速度', 'research_object')]:
        decision = govern_pending_candidate_tag(tag, formal_labels=tax.preferred_labels, focus_payload=tax.payload)
        assert tax.category_for(tag) == decision.category_id == category
        if tag == '事件/台风':
            assert decision.family_id != 'solar_corona_heliosphere'


def test_formal_only_and_independent_review_with_evidence(project):
    before = {f:f.read_bytes() for f in (project / 'config').rglob('*') if f.is_file()}
    options = dict(root=project, title_text='A field study', body_text='We estimate 纬度响应宽度.',
                   context='article_summary', doi='10.1029/2026TEST', record_candidates=True)
    tag = '对象/纬度响应宽度'
    for _ in range(2):
        assert tag not in review_generated_tags([tag], **options)
    assert before == {f:f.read_bytes() for f in (project / 'config').rglob('*') if f.is_file()}
    from sciencemonitor.tag_candidates_store import candidate_evidence
    evidence = candidate_evidence(project, tag)
    assert len(evidence) == 1
    assert evidence[0]['doi'] == '10.1029/2026test'
    assert '纬度响应宽度' in evidence[0]['evidence']
    assert evidence[0]['context'] == 'article_summary'
    path = refresh_pending_tag_files(project)
    first = path.read_text()
    refresh_pending_tag_files(project)
    assert first == path.read_text()
    pending = json.loads((project / 'config/pending_tags.json').read_text())['tags'][tag]
    assert pending['usage_count'] == 0
    assert pending['count'] == 1
    assert '10.1029' not in first
    path.write_text(first.replace('[ ] ' + tag, '[x] ' + tag))
    promote_selected_pending_tags(project)
    assert tag not in path.read_text()
    assert tag in review_generated_tags([tag], **options)


def test_pending_never_displaces_formal_or_status(project):
    tags = review_generated_tags(['对象/光变增益', '仪器/CHAMP', '信息来源/仅摘要'],
                                 title_text='CHAMP observations of 光变增益', root=project,
                                 context='article_summary', max_tags=2)
    assert tags == ['仪器/CHAMP', '信息来源/仅摘要']


def test_ambiguous_acronyms_do_not_confer_evidence(project):
    tags = ['仪器/ACE', '指数/IMF', '对象/电离层/TEC']
    got = review_generated_tags(tags, title_text='Surface detection and space science',
                                body_text='The IMF refers to the initial mass function.',
                                context='deep_read', root=project)
    assert not set(tags) & set(got)
    got = review_generated_tags(tags, title_text='Ionospheric TEC response to solar wind',
                                body_text='Using ACE spacecraft observations to measure IMF.',
                                context='deep_read', root=project)
    assert set(tags) <= set(got)


def test_reviewed_candidate_does_not_reappear_after_retry(project):
    from sciencemonitor.config import data_root
    from sciencemonitor.tag_candidates_store import candidate_evidence, candidate_counts
    from sciencemonitor.tag_governance import write_tag_candidates_report

    tag = '对象/纬度响应宽度'
    options = dict(root=project, title_text='Latitude response', body_text='We estimate response width.',
                   doi='10.1029/2026TEST', record_candidates=True)
    for context in ('article_summary', 'deep_read'):
        review_generated_tags([tag], context=context, **options)
    path = write_tag_candidates_report(project)
    rows = json.loads((data_root(project) / 'tag_candidate_evidence.json').read_text())
    assert candidate_counts(project)[tag]['count'] == 1
    assert len(rows) == 2 and not any(row['matched'] for row in rows)
    path.write_text(path.read_text().replace(tag + ' （0次，候选 1 篇）', tag + ' （0次，候选 1 篇） - 删除'))
    promote_selected_pending_tags(project)
    review_generated_tags([tag], context='article_summary', **options)
    assert not candidate_evidence(project)
    assert tag not in refresh_pending_tag_files(project).read_text()


def test_reconcile_uses_only_owned_tag_rows_and_per_article_evidence(project):
    from sciencemonitor.config import article_summaries_root, reports_root, data_root
    from sciencemonitor.tag_review import reconcile_all_auto_output_tags_with_review
    from sciencemonitor.tag_candidates_store import candidate_evidence

    note = article_summaries_root(project) / 'sample.md'
    report = reports_root(project) / 'weekly.md'
    for path in (note, report):
        path.parent.mkdir(parents=True, exist_ok=True)
    manual = '- 「文中引用」\r\n- #对象/纬度响应宽度 手写内容\r\n- 标签： #磁暴\r\n'
    note.write_bytes(('- [DOI](https://doi.org/10.1000/demo) #对象/纬度响应宽度 #信息来源/仅摘要\r\n'
                      '- 原文出现纬度响应宽度。\r\n' + manual).encode())
    report.write_text('1. 英文题目：Field-aligned current study\n   - 标签： #对象/磁层/电流体系\n'
                      '2. 英文题目：Aviation costs\n   - 标签： #对象/磁层/电流体系 #信息来源/仅摘要\n')
    reconcile_all_auto_output_tags_with_review(project)
    assert note.read_bytes().endswith(manual.encode())
    assert note.read_bytes().startswith(b'- [DOI](https://doi.org/10.1000/demo) #')
    assert report.read_text().count('#对象/磁层/电流体系') == 1
    assert candidate_evidence(project)[0]['doi'] == '10.1000/demo'
    assert len(list((data_root(project) / 'output_backups').rglob('*.bak'))) == 2
    assert not reconcile_all_auto_output_tags_with_review(project).modified_entries


@pytest.mark.parametrize("doi", ["10.1029/2026sw005321", "10.5194/angeo-44-1259-2026"])
def test_real_ace_abstract_cannot_supply_thermosphere_or_stale_topic_label(project, doi):
    from sciencemonitor.article_summary_text import get_focus_tags
    cases = json.loads((ROOT / 'tests/fixtures/real_monitor_scope_cases.json').read_text())
    row = next(x['row'] for x in cases['records'] if x['row']['doi'].lower() == doi)
    assert 'Advanced Composition Explorer' in row['abstract']
    source = next(item for item in load_sources() if item.id == row['source_id'])
    result = TopicClassifier(load_topics()).classify(SimpleNamespace(**row), source)
    assert 'thermosphere' not in result.topics
    assert result.scope.decision == 'include'
    assert not any(tag.startswith('对象/热层') for tag in get_focus_tags(row, root=project))


def test_background_and_reference_cases_never_justify_signals(project):
    from sciencemonitor.article_summary_text import infer_rule_based_tags_from_parts
    from sciencemonitor.topics import TopicClassifier
    text = ('Effects on aviation costs.\n2. Background\nCHAMP observations\n3. Results\nFlight delays.\n'
            'References\nObservations of FACs during a geomagnetic storm.\nIonospheric TEC from GPS.')
    tags = infer_rule_based_tags_from_parts(body_text=text, root=project)
    assert not set(tags) & {'仪器/GNSS', '仪器/CHAMP', '事件/磁暴', '对象/电离层/TEC'}
    assert '对象/磁层/电流体系' not in review_generated_tags(
        ['对象/磁层/电流体系'], title_text='Transport', body_text=text, root=project, context='article_summary')
    got = TopicClassifier(load_topics()).classify(
        SimpleNamespace(title='Costs', abstract=text, authors=[]), load_sources()[0])
    assert 'ionosphere' not in got.topics


def test_ambiguous_abbreviations_require_local_context(project):
    tags = review_generated_tags(
        ['仪器/ACE', '指数/IMF/By', '对象/磁层/电流体系'], title_text='A satellite instrument',
        body_text=('Our data show an IMF Bz response in the solar wind. '
                   + 'Additional tests were completed. ' * 14 + 'The ACE score and FAC designation.'),
        root=project, context='article_summary')
    assert tags == []


def test_thermospheric_density_is_not_negated_by_a_separate_limitation(project):
    # 10.1029/2022SW003376. A limitation about satellite drag starts a new sentence.
    title = "Improving the Extraction Ability of Thermospheric Mass Density Variations From Observational Data by Deep Learning"
    tags = review_generated_tags(
        ["对象/热层/密度"], root=project, title_text=title, context="article_summary_render",
        body_text="文中使用 CHAMP 观测数据研究热层质量密度。",
        extra_text="工作涉及热层密度的影响，特别是南北半球响应的差异。虽然未直接讨论卫星阻力，仍可借鉴。",
    )
    assert "对象/热层/密度" in tags
    assert "应用/卫星影响" not in tags


@pytest.mark.parametrize("context", ["article_summary", "deep_read", "output_review"])
def test_explicit_title_concepts_recover_missing_formal_labels(project, context):
    tags = review_generated_tags(
        ["信息来源/仅摘要"], root=project, context=context,
        title_text="Neural-network forecasts of satellite orbital decay during geomagnetic storms",
        body_text="Low Earth orbit prediction and space weather.",
    )
    assert {"应用/预测", "应用/卫星轨道衰减", "事件/磁暴", "方法/建模/机器学习"} <= set(tags)
    assert "信息来源/仅摘要" in tags
    tags = review_generated_tags(
        [], root=project, context=context, title_text="Field-aligned currents and IMF B y dependence at the polar cusp",
        body_text="Measurements by satellites in the magnetosphere.",
    )
    assert {"对象/磁层/电流体系", "指数/IMF/By", "对象/极区/cusp"} <= set(tags)


@pytest.mark.parametrize("title,inputs,blocked", [
    ("Interstellar scintillation in radio pulsars", ["对象/电离层/闪烁"], {"对象/电离层/闪烁"}),
    ("Editorial: new directions in solar forecasting", ["方法/数值模拟"], {"方法/数值模拟", "应用/预测"}),
    ("Swarm intelligence for thermal engineering", [], {"仪器/Swarm", "对象/热层"}),
    ("Initial mass function measured by observations of a galaxy", ["指数/IMF/By"], {"指数/IMF/By"}),
    ("Bayesian neural networks in materials engineering", [], {"对象/热层/密度", "对象/电离层"}),
    ("Cusp singularities and decay in quantum systems", [], {"对象/极区/cusp", "应用/卫星轨道衰减"}),
])
def test_subject_disambiguation_avoids_remote_homonyms(project, title, inputs, blocked):
    tags = review_generated_tags(inputs, root=project, context="output_review", title_text=title,
                                 body_text="A review of the literature and related methods.")
    assert not blocked.intersection(tags)


@pytest.mark.parametrize("body", ["References\nFACs of the magnetosphere", "https://ffac.ch/",
                                   "Background\nACE observations of solar wind IMF and ionospheric TEC"])
def test_no_usable_source_does_not_confirm_acronyms(project, body):
    tags = ["对象/磁层/电流体系", "仪器/ACE", "对象/电离层/TEC", "指数/IMF", "信息来源/仅摘要"]
    assert review_generated_tags(tags, root=project, body_text=body, context="article_summary") == ["信息来源/仅摘要"]
