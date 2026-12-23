"""Inventory expansion and retrieval from the paper only. No evaluation data is required."""
from contextlib import contextmanager
from contextvars import ContextVar
import hashlib
import re

from . import result_numbers as links, claim_review as cr, fact_inventory as fi
from .result_numbers import EXTRA, _UNIT, _AMOUNT
from .evidence_units import quantities, whole_numbers

_ORIGINAL=re.compile(r"(?<![\w.])"+_AMOUNT+_UNIT+r"(?!\w|[-−/])")
_units=ContextVar("evidence_units",default=EXTRA)


@contextmanager
def frozen_units():
    """Keep the original Unicode boundaries for the sealed study, including on early exit."""
    token=_units.set(_ORIGINAL)
    try:
        yield
    finally:
        _units.reset(token)


FINDING=re.compile(r"\b(?:observ|measur|chang|peak|predict|found|show|calculat|estim|obtain|increas|decreas|reach|result|reveal|enhanc|reduc|correlat|averag|maximum|minimum|tendenc|trend|uncertaint|delay|error)\w*",re.I)
HISTORY=re.compile(r"et al\.|(?:earlier|other|previous|prior) (?:work|stud|observation)|https?://|\b(?:appendix|table|figure)\s+\d|doi:",re.I)


def select(source,seed,limit=10):
    """Protect the strongest V8 rows and spend remaining places on distinct findings."""
    book=dict(seed)
    fingerprint=hashlib.sha256(source.encode()).hexdigest()
    def values(s):
        return set(quantities(s))|set(_units.get().findall(s))
    seen=set().union(*(values(r["text"]) for r in seed.values()))
    headings=fi._sections(source)
    choices=[]
    for a,b in cr.evidence_spans(source):
        s=source[a:b]
        if not 35<=len(s)<=475 or HISTORY.search(s) or not whole_numbers(source,a,b):
            continue
        amounts=values(s)
        if not amounts-seen or source.count(s)!=1:
            continue
        section=next((k for pos,k in reversed(headings) if pos<=a and a-pos<4600),"")
        summary=section in ("abstract","key points","summary") or "conclusion" in section
        if not summary and not FINDING.search(s) and not fi.RESULT.search(s):
            continue
        penalty=bool(re.search(r"\b(?:operates?|instrument|sensor|sampling|resolution|cadence|typically|grid spacing)\b",s,re.I))
        rank=(min(27,fi._rank(s,"",amounts))+14*summary+7*bool(FINDING.search(s))
              +5*bool(re.search(r"\b(?:we|our)\b",s,re.I))+3*bool(re.search(r"\d[.]\d",s))
              +5*bool(_units.get().search(s))-9*penalty-6*(len(s)>340))
        choices.append((-rank,a,b,amounts))
    for _,a,b,amounts in sorted(choices,key=lambda r:r[:3]):
        if len(book)>=limit:
            break
        if amounts-seen:
            book[f"F{len(book)+1}"]=dict(start=a,end=b,text=source[a:b],source_hash=fingerprint)
            seen.update(amounts)
    return book


def aligned(source,sentence):
    """Same literal numeric and clause guards as the paired score, plus extended physical units."""
    numbers=links.dated_values(sentence,[source])
    return (numbers is not None and numbers<=links.values(source)
            and links.quantities_bound(sentence,[source]) and not cr.unit_mismatch(source,sentence)
            and not links.reversal(sentence,source)
            and set(_units.get().findall(sentence))<=set(_units.get().findall(source)))


def retrieve(source,sentence,anchor,*,expand=False):
    """Keep the assigned row intact and retrieve adjacent context plus independent matches."""
    spans=[(a,b) for a,b in cr.evidence_spans(source) if whole_numbers(source,a,b)]
    positions=[]
    def add(a,b):
        if (a,b) not in positions and 0<=a<b<=len(source) and whole_numbers(source,a,b):
            positions.append((a,b))
    if anchor:
        a,b=anchor["start"],anchor["end"]
        if source[a:b]!=anchor["text"]:
            raise ValueError("Source mismatch")
        add(a,b)
        if expand and (a,b) in spans:
            i=spans.index((a,b))
            left=spans[i-1][0] if i and 0<=a-spans[i-1][1]<=6 else a
            right=spans[i+1][1] if i+1<len(spans) and 0<=spans[i+1][0]-b<=6 else b
            add(left,right)
    if expand or not anchor or not aligned(anchor["text"],sentence):
        hints=cr._signals(sentence,True)
        requested=set(quantities(sentence))
        numeric=links.values(sentence)
        energy=set(_units.get().findall(sentence))
        def rank(pos):
            s=source[slice(*pos)]
            units=set(quantities(s))
            digits=links.values(s)
            other=set(_units.get().findall(s))
            return (requested<=units and numeric<=digits and energy<=other,
                    len(requested&units)+len(energy&other),len(numeric&digits),
                    len(hints&cr._signals(s)), -len(s))
        for a,b in sorted(spans,key=rank,reverse=True)[:5]:
            if len(positions)>=(5 if expand else 2):
                break
            add(a,b)
    return [dict(start=a,end=b,text=source[a:b]) for a,b in positions]
