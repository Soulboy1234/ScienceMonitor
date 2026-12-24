"""Select conclusions from existing scientific text, never from tags."""
import re

GENERIC_PATTERNS = (
    r'利用相关数据分析了.{0,50}变化特征', r'建议结合原标题和摘要确认', r'^该文主要涉及',
    r'摘要显示，该研究给出了与上述问题相关', r'现有总结不足',
)
RESULT_VERBS = re.compile(r'结果|发现|表明|揭示|增加|增大|增强|降低|减小|减弱|提高|限制|依赖|偏差|误差|控制|验证|shows?|reveals?|increases?|decreases?|reduces?|confirms?',re.I)


def generic_conclusion(text):
    return not str(text or '').strip() or any(re.search(p,str(text),re.I) for p in GENERIC_PATTERNS)


def usable_conclusion(summary):
    from .report_references import explicit_references
    from .scientific_brief import read_fields
    sentence=str(summary.one_sentence or '').strip()
    if sentence and sentence == read_fields(summary.body).get("结果") and not any(explicit_references(sentence)):
        return sentence
    if len(sentence)>=12 and not generic_conclusion(sentence) and not any(explicit_references(sentence)) and RESULT_VERBS.search(sentence):
        return sentence
    sentence=str(summary.body or '').strip()
    if len(sentence)>=12 and not generic_conclusion(sentence) and not any(explicit_references(sentence)) and RESULT_VERBS.search(sentence):
        return sentence
    return ''


def unique_summaries(summaries):
    from .report_evidence import paper_identity, evidence_catalog
    aliases=evidence_catalog(summaries)['aliases']
    found={}
    for summary in summaries:
        canonical,keys=paper_identity(summary)
        canonical=canonical if canonical.startswith('doi:') else next((aliases[k] for k in keys if aliases.get(k,'').startswith('doi:')),canonical)
        if canonical not in found or (canonical.startswith('doi:') and not paper_identity(found[canonical])[0].startswith('doi:')):
            found[canonical]=summary
    return list(found.values())


def solar_polar_without_terrestrial_evidence(title_text='',body_text=''):
    text=title_text+' '+body_text
    solar=re.search(r'solar.{0,30}polar|太阳.{0,12}极区|太阳磁场/极区',text,re.I)
    earth=re.search(r'terrestrial|earth[’\'s ]{0,3}(?:ionosph|magnetosph)|geomagnetic|地磁|地球.{0,8}(?:极光|电离层)|aurora(?:l)?\s+(?:electrojet|oval)',text,re.I)
    return bool(solar and not earth)


def note_evidence_title(path, text):
    citation=next((line for line in text.splitlines() if line.startswith('- _') and re.search(r'\(\d{4}\)',line)), '')
    explicit = re.search(r"(?m)^- \*\*题目\*\*：([^\n]+)", text)
    if explicit:
        return explicit[1].strip()
    matched = re.search(r"\(\d{4}\)\. (.+)\. [^.]+\. https?://(?:dx\.)?doi\.org/", citation)
    return matched[1] if matched else path.stem


def supported_instrument_acronym(tag, formal_labels, *evidence):
    """Unknown instrument acronyms require an exact occurrence outside tag lines."""
    leaf = str(tag).removeprefix('仪器/')
    if tag in formal_labels or not str(tag).startswith('仪器/') or not re.fullmatch(r'[A-Z][A-Z0-9-]{1,10}', leaf):
        return True
    text = '\n'.join(line for part in evidence for line in str(part or '').splitlines() if not re.match(r'\s*(?:[-*]\s*)?标签[：:]', line))
    return not text.strip() or bool(re.search(r'(?<![A-Za-z0-9])'+re.escape(leaf).replace(r'\-', r'[-/\s]')+r'(?![A-Za-z0-9])', text))
