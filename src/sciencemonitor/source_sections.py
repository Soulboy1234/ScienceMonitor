"""Conservative structural evidence; ambiguous prose is never reference-exempt."""
import hashlib
import re

RULE_VERSION = 'sections-v4-publisher-bibliography'
HEADING = re.compile(r'^\s*(?:\d+(?:\.\d+)*[.\s]+)?(references|bibliography|参考文献|results|discussion|conclusions?|结果|讨论|结论|appendix|acknowledg(?:e)?ments?)\s*:?\s*$', re.I | re.M)
REFERENCE_HEADING = re.compile(r'^\s*(?:\d+(?:\.\d+)*[.\s]+)?(?:references|bibliography|参考文献)\s*:?\s*$', re.I)
# A bibliographic year has a separator; author-year subjects of verbs do not.
ENTRY = re.compile(r'^(?:\[\d+\]\s*)?[A-ZÀ-Ž][\wÀ-ž\s.,&’\'-]{0,180}\((?:19|20)\d{2}[a-z]?\)\s*[.,:]', re.M)
DOI_END = re.compile(r'(?:https?://(?:dx\.)?doi\.org/|doi:\s*)10\.[^\s]+\s*\.?$', re.I)


def reference_material(text):
    # PDF extraction may retain the heading after removing the bibliography.
    # Exempt only the complete standalone heading, never an unknown body below it.
    if REFERENCE_HEADING.fullmatch(text.strip()):
        return True
    lines = text.strip().splitlines()
    if lines and REFERENCE_HEADING.fullmatch(lines[0]):
        lines = lines[1:]
    body = '\n'.join(lines).strip()
    if not body or HEADING.search(body):
        return False
    starts = list(ENTRY.finditer(body))
    if not starts or starts[0].start() != 0:
        return False
    for i, match in enumerate(starts):
        authors = re.findall(r"[A-Za-zÀ-ž]+", match.group().split('(')[0])
        if any(not word[0].isupper() and word not in {'et','al','and','de','van','von'} for word in authors):
            return False
        entry = body[match.end():starts[i+1].start() if i+1<len(starts) else len(body)].strip()
        doi = DOI_END.search(entry)
        if not doi or "doi.org/" in entry[:doi.start()].lower():
            return False
        title = entry[:doi.start()].strip()
        # A single title, optionally followed by a bibliographic locator. Several
        # unconstrained prose sentences cannot prove that the whole entry is a citation.
        sentences = re.split(r'(?<=[.!?。！？])\s+', title)
        if not title or len(sentences) > 2 or len(sentences) == 2 and not re.fullmatch(r'[\w ,:;()–—.\-/]+\b\d+\s*(?:\(\d+\))?\s*[,;:]\s*[\w–\-/]+\.?', sentences[1]):
            return False
    return True


# Accept publisher back-links only as part of a complete, single-line citation.
YEAR_END = re.compile(r', (?:19|20)\d\d[a-z]?\. (a(?:, [b-z])*)$')
DOI_LINK = r'https?://(?:dx\.)?doi\.org/10\.\d{4,9}/\S+'
AUTHORS = {'et','al','and','de','van','von','the','le','la','da','di','du','of'}


def _year_last(line):
    author, _, rest = line.partition(': ')
    year = YEAR_END.search(rest)
    links = year[1].split(', ') if year else []
    if not links or ''.join(links) != 'abcdefghijklmnopqrstuvwxyz'[:len(links)]:
        return False
    if not re.fullmatch(r"[A-ZÀ-Ž][\w., &’'‐–-]+", author):
        return False
    if any(w[0].islower() and w not in AUTHORS for w in re.findall(r"[^\W\d_]+", author)):
        return False
    core = rest[:year.start()]
    doi = re.search(r', '+DOI_LINK+'$', core)
    if doi:
        core = core[:doi.start()]
    if ' [data set]' in core:
        return bool(doi and core.endswith(', '+author+' [data set]') and not re.search(r'[.!?] ', core))
    if not re.match(r"[^,]+, [A-ZÀ-Ž]\.", author) or (doi and "://" in core):
        return False
    access = re.search(r', https?://[^ ]+ \(last access: \d{1,2} [A-Z][a-z]+ (?:19|20)\d\d\)$', core)
    if access and not doi:
        title = re.sub(r', abstract no\. \d+$', '', core[:access.start()])
    elif ', edited by: ' in core:
        title, editors = core.split(', edited by: ', 1)
        if not (doi and ', in: ' in title and re.fullmatch(r"(?:[A-Z][\w'-]+, (?:[A-Z]\. *)+, (?:and )?)+[A-Z][\w ]+, \d+–\d+", editors)):
            return False
    else:
        locator = re.search(r', [A-Z][\w. )-]*, \d+, (?:[A-Za-z]?\d+(?:[ –-]\d+)?|e\d{4}\w+)$', core)
        if locator and any(w[0].islower() and w not in {'of','and','the','in','on','for'} for w in re.findall(r"[A-Za-z]+", locator[0].split(',')[1])):
            return False
        if not locator or (not doi and not re.search(r'\d+–\d+$', core)):
            return False
        title = core[:locator.start()]
    return bool(title.strip() and not re.search(r'[.?!。！？]\s|https?://', title))


def _publisher_references(block):
    heading, _, body = block.strip().partition('\n')
    if not REFERENCE_HEADING.fullmatch(heading) or not body or HEADING.search(body):
        return False
    if re.search(r'\b(?:we (?:find|show|conclude|report|observe)|our (?:results|measurements)|conclusions?:|appendix\b)', body, re.I):
        return False
    rows = body.splitlines()
    if len(rows) >= 2 and all(_year_last(line.strip()) for line in rows):
        return True
    # Split only the proof copy. Recheck every resulting entry and keep original offsets.
    separated = re.sub('('+DOI_LINK+r') +(?=[A-ZÀ-Ž])', r'\1\n', body)
    return separated != body and all(
        len(re.findall(DOI_LINK, row)) == 1 and ENTRY.match(row) and reference_material(row)
        for row in separated.splitlines()
    )


def source_sections(text):
    headings = list(HEADING.finditer(text))
    cuts = sorted({0, len(text), *(m.start() for m in headings)})
    result = []
    for start, end in zip(cuts, cuts[1:]):
        block = text[start:end]
        heading = next((m.group(1) for m in headings if m.start() == start), 'unsectioned')
        scientific_heading = heading.lower() in {'results','discussion','conclusion','conclusions','结果','讨论','结论'}
        reference = not scientific_heading and (reference_material(block) or _publisher_references(block))
        heading_only = reference and bool(REFERENCE_HEADING.fullmatch(block.strip()))
        result.append(dict(start=start, end=end, text=block, section=heading,
                           material_type='references' if reference else 'scientific_or_unknown',
                           section_hash=hashlib.sha256(block.encode()).hexdigest(),
                           section_rule=RULE_VERSION, section_reason='reference_heading_only' if heading_only else 'complete_bibliographic_structure' if reference else 'scientific_heading' if scientific_heading else 'unproven_reference_structure'))
    return result


def reference_allowed(text, material=None):
    # Context comes from the original full section, never from the child cache.
    return material['material_type'] == 'references' if material is not None else reference_material(text)
