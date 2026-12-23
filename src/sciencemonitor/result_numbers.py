"""Literal measurements, signed values and local date checks shared with the V10 review."""
from decimal import Decimal
import re

from . import claim_review as cr, fact_inventory as fi, fact_writing as fw
from .evidence_units import quantities, join_digits

_UNIT=r"((?:[kMGmμ]?Hz|[kMG]?eV|[kM]?W|[nμ]?Pa|TECU|dB|[mµμ]?g|[nμ]?rad|nA|[μµ]?s|min(?:utes?)?|hours?|h|days?))"
_AMOUNT=r"([+−-]?\d+(?:\.\d+)?)\s*"
# Han characters adjacent to a measurement are ordinary prose. Do not match an identifier
# suffix (X2.34 Hz), the start of a compound unit, or a substring of a decimal.
EXTRA=re.compile(r"(?<![A-Za-z0-9_.])"+_AMOUNT+_UNIT+r"(?![A-Za-z0-9_]|[-−/])")
VALUE=re.compile(r"(?<![a-zA-Z\d.+-])[+-]?\d+(?:[.]\d+)?(?!\d|[.]\d)")


def values(text):
    return {Decimal(m[0]) for m in VALUE.finditer(join_digits(text).replace("−","-"))}


MONTHS="January February March April May June July August September October November December".split()
DATE=re.compile(r"(?:(?<!\d)(\d{4})年)?(?<!\d)(1[0-2]|0?[1-9])月(3[01]|[12]\d|0?[1-9])日")


def dated_values(text,evidence):
    """Resolve a localized month only in an actual date, never by unrelated digits."""
    for m in DATE.finditer(text):
        yr,month,day=m.groups()
        name=MONTHS[int(month)-1]
        month_word=rf"(?:{name}|{name[:3]}[.]?)"
        day_word=rf"0?{int(day)}(?:st|nd|rd|th)?"
        suffix=rf"[, ]+\s*{yr}" if yr else ""
        pattern=rf"(?<!\w)(?:{day_word}\s+{month_word}|{month_word}\s+{day_word}){suffix}(?!\w)"
        if not any(m[0] in s or re.search(pattern,s,re.I) for s in evidence):
            return None
    return values(DATE.sub("",text))


def quantities_bound(text,evidence):
    """A single clause cannot borrow the other half of its comparison from a different snippet."""
    for part in re.split(r"[；，。]",text):
        amounts=set(quantities(part))
        if amounts and not any(amounts<=set(quantities(p)) for p in evidence):
            return False
    return True


def reversal(text,evidence):
    """Reject an explicit swap of two endpoints, or a wind component assigned to the opposite direction."""
    for left,right in re.findall(r"(?:从|由)(\d+(?:\.\d+)?%?).{0,6}?(?:到|至)(\d+(?:\.\d+)?%?)",text):
        if left!=right and re.search(rf"(?<![\d.]){re.escape(right)}\s+to\s+{re.escape(left)}(?![\d.])",evidence,re.I):
            return True
    for zh,eng,opposite in (("东","east","west"),("西","west","east"),("北","north","south"),("南","south","north")):
        for m in re.finditer(rf"(?:向{zh}|{zh}向)(?!视场|观测方向)[^，。；]{{0,12}}?(\d+(?:\.\d+)?\s*(?:m/s|米[/每]秒))", text):
            def found(direction):
                pattern=direction+r"ward(?!\s+(?:FoV|field of view))[^.;]{0,60}?(\d+(?:\.\d+)?\s*m/s)"
                return any(set(quantities(m[1]))==set(quantities(n)) for n in re.findall(pattern,evidence,re.I))
            if found(opposite) and not found(eng):
                return True
    return False


_MONTH=r"(?:1[0-2]|0?[1-9])"
_DAY=r"(?:3[01]|[12]\d|0?[1-9])"
_SEP=r"(?:至|到|与|及|和|、|[–—-])"
_CAL=re.compile(r"(?<![\d.])(?:(?P<yr>\d{4})年\s*)?"
                rf"(?P<months>{_MONTH}(?:月?\s*{_SEP}\s*{_MONTH})*)月"
                rf"(?:(?P<days>{_DAY}(?:日?\s*{_SEP}\s*{_DAY})*)日)?")
_RANGE=r"(?:\s*[-–—]\s*|\s+(?:to|through|until)\s+)"
_LIST=r"(?:,\s*(?:and\s+)?|\s+(?:and|&)\s+)"
_MONTH_TOKEN=re.compile(r"(?<!\d)\d{1,2}月")


def month(n):
    name=MONTHS[int(n)-1]
    # Lowercase modal 'may' never proves the month of May.
    token=name if name=="May" else rf"(?i:{name}|{name[:3]}\.?"+(r"|Sept\.?" if name=="September" else "")+")"
    return r"(?<![A-Za-z])"+token+r"(?![A-Za-z])"


def sequence(raw,render):
    chunks=re.split(r"月?日?\s*("+_SEP+r")\s*",raw)
    result=render(chunks[0])
    for i in range(1,len(chunks),2):
        result+=(_RANGE if chunks[i] in "至到–—-" else _LIST)+render(chunks[i+1])
    return result


def dated(match,evidence):
    names=sequence(match["months"],month)
    yr=match["yr"]
    days=match["days"]
    if days:
        if re.search(_SEP,match["months"]):
            return False
        dates=sequence(days,lambda n:rf"(?<!\d)0?{int(n)}(?:st|nd|rd|th)?(?!\d)")
        names=rf"(?:{dates}\s+{names}|{names}\s+{dates})"
    if yr:
        names=rf"(?:{names},?\s+{yr}(?!\d)|(?<!\d){yr}\s+{names})"
    return any(re.search(names,s) or match[0] in s for s in evidence)


def months_in(text):
    return [i for i in range(1,13) if re.search(month(i),text)]


def numbers(text,evidence):
    """Remove only dates proven within a single excerpt. Never borrow an unrelated number."""
    for i in months_in(text):
        if not any(re.search(month(i),s) for s in evidence):
            return None
    if not _MONTH_TOKEN.search(text):
        return dated_values(text,evidence)
    for match in _CAL.finditer(text):
        if not dated(match,evidence):
            return None
    masked=_CAL.sub(" ",text)
    if _MONTH_TOKEN.search(masked):
        return None
    return values(masked)


def extended(text,evidence):
    return set(EXTRA.findall(text))<=set().union(*(set(EXTRA.findall(s)) for s in evidence))


def concern(item,sentence):
    """A missing or compressed clause, reversed comparison or unbound digit needs a local edit."""
    if not isinstance(sentence,str) or not fw.assemble({"F":item},[sentence])[0]:
        return "缺句或格式"
    s=item["text"]
    n=numbers(sentence,[s])
    if n is None:
        return "日期顺序或范围"
    if not n<=values(s):
        return "额外数字或符号"
    if reversal(sentence,s) or not fi._conditions(s,sentence):
        return "方向或条件"
    if not quantities_bound(sentence,[s]) or not extended(sentence,[s]) or cr.unit_mismatch(s,sentence):
        return "量值与单位"
    if set(EXTRA.findall(s))-set(EXTRA.findall(sentence)):
        return "扩展单位遗漏"
    if set(quantities(s))-set(quantities(sentence)):
        return "结果量值遗漏"
    if fi.INTERVAL.search(s) and not set(map(Decimal,fi.INTERVAL.search(s).groups()))<=n:
        return "年份范围"
    for m in re.finditer(r"(?<![\d.])\d+(?:\.\d+)?\s*(?:[–—±]|(?<=\d)-)\s*\d+(?:\.\d+)?(?![\d.])",s):
        if re.sub(r"\s+","",m[0]) not in re.sub(r"\s+","",sentence):
            return "区间或误差遗漏"
    if not set(quantities(s)) and not values(s)<=n:
        return "数值遗漏"
    return ""


def preserves(item,old,new):
    """Keep every already grounded measurement of the earlier row when editing it."""
    if concern(item,new) or not isinstance(old,str):
        return False
    source=item["text"]
    for parse in (quantities,EXTRA.findall):
        if not set(parse(old)).intersection(parse(source))<=set(parse(new)):
            return False
    old_numbers=numbers(old,[source])
    if old_numbers and not old_numbers.intersection(values(source))<=numbers(new,[source]):
        return False
    if not set(months_in(old)).intersection(months_in(source))<=set(months_in(new)):
        return False
    for m in _CAL.finditer(old):
        if dated(m,[source]) and not dated(m,[new]):
            return False
    return True

def problem(text,evidence,*,numeric=True):
    source="\n".join(evidence)
    if not quantities_bound(text,evidence) or cr.unit_mismatch(source,text):
        return "量值待核"
    if numeric and not extended(text,evidence):
        return "量值待核"
    digits=numbers(text,evidence) if numeric else dated_values(text,evidence)
    if digits is None:
        return "日期待核"
    if digits-values(source):
        return "数字待核"
    if reversal(text,source):
        return "对应待核"
    return ""
