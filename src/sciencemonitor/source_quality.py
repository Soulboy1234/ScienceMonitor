"""Document identity and extraction quality. No network or output writes."""
from __future__ import annotations

from hashlib import sha256
from io import BytesIO
import re
import unicodedata

import pymupdf

from .article_source_text import prepare_scientific_source_text
from .html_extract import html_text_has_web_code

DOI = re.compile(r'\b10\.\d{4,9}/[-.\w;()/:]+', re.I)
SUPPLEMENT = re.compile(
    r'(?im)^\s*(?:supporting (?:information|materials?)|supplement(?:ary|al)\s+(?:materials?|information|data)|'
    r'补充材料|辅助材料|附件|supplement\s+(?:to|for))\b(?!\s+(?:may|is|are|can)\b)'
)
HEADINGS = re.compile(
    r'(?mi)^(?:\d+(?:\.\d+)*\.?\s+)?(introduction|materials and methods|methods?|results?|'
    r'discussions?|conclusions?|summary|experiments?|related work|'
    r'(?:引言|绪论|研究方法|数据与方法|观测结果|结果|讨论|结论|总结)(?=[ \t]*$))\b'
)
DEFECT = re.compile(r'[a-z]{35,}|\(cid:\d+\)|\ufffd')
MULTICOLUMN = re.compile(r'\w.{14,100}\w[ \t]{8,}\w.{14,100}\w')


class UnusableDocument(ValueError):
    """Report why the material cannot support a full-text analysis."""


def cover_doi(text):
    match = DOI.search(text[:4000])
    return match.group().rstrip('.,;').lower() if match else ''


def _title_words(value):
    normalized = unicodedata.normalize('NFKC', value)
    normalized = re.sub(r'\b([A-Z])\s+(?=[A-Z]\b)', r'\1', normalized)
    return re.findall(r'[^\W_]+', normalized.casefold())


def _front_title_matches(cover, title):
    # Title mentions in the abstract and shared vocabulary do not identify a paper.
    front = re.split(r'(?im)^\s*(?:abstract|summary|introduction)\b', cover[:1800], maxsplit=1)[0]
    wanted, words = _title_words(title), _title_words(front)
    actual = ' ' + ' '.join(words) + ' '
    if wanted and ' ' + ' '.join(wanted) + ' ' in actual:
        return True
    if len(wanted) < 5:
        return False
    # Manuscripts can use a capitalized initialism for a phrase in the final title.
    for abbr in set(re.findall(r'\b[A-Z]{3,6}\b', front)):
        for i in range(len(wanted) - len(abbr) + 1):
            if ''.join(w[0] for w in wanted[i:i+len(abbr)]) == abbr.lower():
                variant = wanted[:i] + [abbr.lower()] + wanted[i+len(abbr):]
                if len(variant) >= 3 and ' ' + ' '.join(variant) + ' ' in actual:
                    return True
    # Allow minor preposition edits only when enough content words remain in order.
    def content(tokens):
        return [w for w in tokens if w not in {'for','to','of'}]
    primary = content(wanted)
    return len(primary) >= 6 and ' ' + ' '.join(primary) + ' ' in ' ' + ' '.join(content(words)) + ' '


def identity_matches(cover, doi, title):
    doi, title = doi or '', title or ''
    if SUPPLEMENT.search(cover[:350]):
        return False
    found = cover_doi(cover)
    if doi and found and doi.lower() != found:
        return False
    if not (doi and found):
        return _front_title_matches(cover, title)
    tokens = set(re.findall(r'[a-z0-9]{3,}', title.lower()))
    front = re.split(r'(?im)^\s*(?:abstract|summary|introduction)\b', cover[:4000], maxsplit=1)[0]
    words = set(re.findall(r'[a-z0-9]{3,}', front.lower()))
    if len(tokens) >= 4:
        return len(tokens & words) / len(tokens) >= .8
    return True


def quality_issues(text):
    kinds = {h.lower().removesuffix('s') for h in HEADINGS.findall(text)}
    for alias in re.findall(r'(?mi)^\d+(?:\.\d+)*\.?[ \t]+(methodology|concluding remarks)[ \t]*$', text):
        kinds.add('method' if alias.lower() == 'methodology' else 'conclusion')
    if len(text) < 3000 or len(kinds) < 2:
        return 'insufficient_body'
    if html_text_has_web_code(text):
        return 'web_code'
    if len(DEFECT.findall(text)) >= max(3, len(text) // 2500):
        return 'encoding_or_spacing'
    return ''


def _alternatives(raw, fallback):
    from pypdf import PdfReader
    import pdfplumber

    try:
        yield 'pypdf', [p.extract_text() or '' for p in PdfReader(BytesIO(raw)).pages]
    except Exception:
        pass  # Independent parsers may support different PDF encodings.
    try:
        with pdfplumber.open(BytesIO(raw)) as doc:
            yield 'pdfplumber', [p.extract_text(x_tolerance=1) or '' for p in doc.pages]
    except Exception:
        pass
    if fallback:
        for name, text in fallback():
            yield name, text.split('\f')


def _score(pages):
    # Limit header/footer removal to known running matter at page edges.
    raw = '\n\n'.join(re.sub(r'(?im)^\s*(?:page )?\d{1,3}\s+(?:of|/)\s+\d{1,3}\s*$', '', p) for p in pages)
    text = prepare_scientific_source_text(raw)
    # Never compensate severe mojibake with a large character count.
    score = len(text) - 1000 * len(DEFECT.findall(text)) - 500 * len(MULTICOLUMN.findall(raw))
    return (not quality_issues(text), score), text


def _page_offsets(pages, text):
    # An exact matching line anchors a page to the normalized text. Do not invent
    # offsets for removed front matter, references or ambiguous duplicate lines.
    offsets = {}
    for i, page in enumerate(pages, 1):
        for line in page.splitlines():
            snippet = ' '.join(line.split())[:80]
            if len(snippet) >= 14 and text.count(snippet) == 1:
                offsets[str(i)] = text.index(snippet)
                break
    return offsets


def _swsc_pages(doc, pages):
    """Remove only an isolated, right-aligned, document-wide line-number column."""
    numbers, edges, cleaned, aligned = [], set(), [], 0
    for page, text in zip(doc, pages):
        lines = text.splitlines(keepends=True)
        blocks = page.get_text("dict", flags=pymupdf.TEXTFLAGS_TEXT)["blocks"]
        layout = [line for block in blocks for line in block["lines"]]
        if len(layout) != len(lines):
            return pages
        margin, height = page.rect.width * .11, page.rect.height
        prose = [line["bbox"] for line, value in zip(layout, lines)
                 if line["bbox"][0] >= margin and sum(map(str.isalpha, value)) > 25]
        start = len(numbers)
        for i, line in enumerate(layout):
            x, y, right, _ = line["bbox"]
            if x >= margin or not .1 < y / height < .94:
                continue
            spans = line["spans"]
            if (right >= margin or len(spans) != 1 or spans[0]["size"] > 7
                    or spans[0]["text"].strip() != lines[i].strip()
                    or not re.fullmatch(r"[1-9][0-9]{0,3}", lines[i].strip())
                    or (len(numbers) > start and int(lines[i]) <= numbers[-1])):
                return pages
            aligned += any(top < spans[0]["origin"][1] < bottom for _, top, _, bottom in prose)
            numbers.append(int(lines[i]))
            edges.add(round(right, 1))
            lines[i] = ""
        if len(numbers) == start:
            return pages
        cleaned.append("".join(lines))
    if (len(edges) == 1 and len(numbers) >= 40 and aligned >= .8 * len(numbers)
            and sorted(numbers) == list(range(1, len(numbers) + 1))):
        return cleaned
    return pages


def pdf_material(raw, doi='', title='', limit=0, fallback=None, *, remote=False):
    try:
        with pymupdf.open(stream=raw, filetype='pdf') as doc:
            if doc.needs_pass:
                raise UnusableDocument('encrypted_pdf')
            if (limit and len(doc) > limit) or (remote and len(doc) > 80):
                raise UnusableDocument(f'page_limit: PDF 共 {len(doc)} 页，超过读取上限 {limit or 80}，未截断分析')
            pages = [p.get_text() for p in doc]
            heading = doc.metadata.get('title') or ''
            if len(pages) > 1 and (doi or '').lower().startswith('10.1051/swsc/'):
                pages = _swsc_pages(doc, pages)
    except UnusableDocument:
        raise
    except Exception as exc:
        raise UnusableDocument('invalid_pdf') from exc
    if not pages or not any(p.strip() for p in pages):
        raise UnusableDocument('scan_or_empty')
    if any(not page.strip() for page in pages):
        raise UnusableDocument('empty_page_needs_review')
    cover = heading+'\n'+pages[0]
    if SUPPLEMENT.search(pages[0][:350]) or ((doi or title) and not identity_matches(cover, doi, title)):
        raise UnusableDocument('identity_or_supplement')
    score, text = _score(pages)
    name = 'pymupdf'
    if not score[0] or DEFECT.search(text) or any(MULTICOLUMN.search(p) for p in pages):
        for parser, alternate in _alternatives(raw, fallback):
            if len(alternate) != len(pages) or any(not s.strip() for s in alternate):
                continue
            candidate, cleaned = _score(alternate)
            if candidate > score:
                name, pages, score, text = parser, alternate, candidate, cleaned
    if not score[0]:
        raise UnusableDocument(quality_issues(text))
    layout = {"swsc_layout": 1} if (doi or "").lower().startswith("10.1051/swsc/") else {}
    return text, dict(layout, page_count=len(pages), pages_read=len(pages), truncated=False, extractor=name,
                      pdf_sha256=sha256(raw).hexdigest(), page_offsets=_page_offsets(pages, text),
                      extraction_quality='passed', identity_verified=bool(doi or title))
