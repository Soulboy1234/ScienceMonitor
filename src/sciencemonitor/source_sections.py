"""Conservative structural evidence; ambiguous prose is never reference-exempt."""
import hashlib
import re

RULE_VERSION = 'sections-v3-heading-only-references'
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
        if not doi:
            return False
        title = entry[:doi.start()].strip()
        # A single title, optionally followed by a bibliographic locator. Several
        # unconstrained prose sentences cannot prove that the whole entry is a citation.
        sentences = re.split(r'(?<=[.!?。！？])\s+', title)
        if not title or len(sentences) > 1 and not re.fullmatch(r'[\w ,:;()–—.\-/]+\b\d+\s*(?:\(\d+\))?\s*[,;:]\s*[\w–\-/]+\.?', ' '.join(sentences[1:])):
            return False
    return True


def source_sections(text):
    headings = list(HEADING.finditer(text))
    cuts = sorted({0, len(text), *(m.start() for m in headings)})
    result = []
    for start, end in zip(cuts, cuts[1:]):
        block = text[start:end]
        heading = next((m.group(1) for m in headings if m.start() == start), 'unsectioned')
        scientific_heading = heading.lower() in {'results','discussion','conclusion','conclusions','结果','讨论','结论'}
        reference = not scientific_heading and reference_material(block)
        heading_only = reference and bool(REFERENCE_HEADING.fullmatch(block.strip()))
        result.append(dict(start=start, end=end, text=block, section=heading,
                           material_type='references' if reference else 'scientific_or_unknown',
                           section_hash=hashlib.sha256(block.encode()).hexdigest(),
                           section_rule=RULE_VERSION, section_reason='reference_heading_only' if heading_only else 'complete_bibliographic_structure' if reference else 'scientific_heading' if scientific_heading else 'unproven_reference_structure'))
    return result


def reference_allowed(text, material=None):
    # Context comes from the original full section, never from the child cache.
    return material['material_type'] == 'references' if material is not None else reference_material(text)
