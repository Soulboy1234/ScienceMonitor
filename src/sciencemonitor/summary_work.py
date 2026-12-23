"""Local-only queue planning; no source request is sent to estimate duration."""
from .full_text_acquisition import cached_material, retry_due
from .article_summary_meta import row_value
from .article_summary_markdown import clean_source_text
from .analysis_capacity import reusable_analysis
from .summary_coverage import note_needs_reanalysis


def plan_summary_work(row, path, root, http, engine, reuse, upgrade):
    cached = cached_material(root, row_value(row,'doi'), row_value(row,'title'))
    if reuse and path and path.exists() and not note_needs_reanalysis(path,root,doi=row_value(row, "doi"), title=row_value(row,"title"), row=row,engine=engine):
        text = path.read_text()
        if '信息来源/仅摘要' not in text or not upgrade or http is None:
            return {}
        if not cached and root and not retry_due(root,row_value(row,'doi'),row_value(row,'title')):
            return {}
    counts = dict(source_resolution=int(http is not None), model_analysis=1, note_write=1)
    effective = dict(row)
    if cached:
        effective.update(summary_full_text=clean_source_text(cached['scientific_text']), summary_source_kind=cached['source_kind'])
    # Without a known source, future source work may change the cache key.
    if engine and hasattr(engine,'_article_cache_key') and (cached or http is None):
        payload = engine._read_json_cache('articles',engine._article_cache_key(effective))
        if payload and reusable_analysis(payload):
            counts['model_analysis'] = 0
    return counts
