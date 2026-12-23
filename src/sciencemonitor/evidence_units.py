"""Check literal boundaries and a small, explicit set of physical units."""
import re
from decimal import Decimal


GROUPED=re.compile(r"(?<![A-Za-z\d.,])(?:[+−-]?[1-9]\d{0,2})(?:[ ,\u00a0\u2009\u202f]\d{3})+(?!\d)")


def join_digits(text):
    """Normalize thousands for comparison only. Never slice the original with these offsets."""
    return GROUPED.sub(lambda m: re.sub(r"[,\s]","",m[0]),text)


def whole_numbers(source, start, end):
    """Reject a quote cutting through a signed value, decimal or exponent."""
    for i in (start,end):
        if (0<i<len(source) and (source[i].isdigit() or source[i-1].isdigit())
                and any(m.start()<i<m.end() for m in GROUPED.finditer(source,max(0,i-48),i+48))):
            return False
    left, right = source[max(0, start-5):start], source[end:end+6]
    if source[start:start+1].isdigit() and re.search(r"[\d.,+−^×-]$|[+−^×-]\s+$|\d[eE]$", left):
        return False
    return not (source[end-1:end].isdigit() and re.match(r"\d|[.,]\d|[eE][+−-]?\d|\s*×\s*10", right))


_VALUE = r"[+-]?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?"
_METRIC = {"公里":"km", "千米":"km", "厘米":"cm", "毫米":"mm", "米":"m"}
_ELECTRIC = {"纳特斯拉":"nT", "微特斯拉":"μT", "毫安":"mA", "千安":"kA", "兆安":"MA", "安培":"A",
             "毫伏":"mV", "千伏":"kV", "兆伏":"MV", "伏特":"V"}
_QUANTITY = re.compile(
    rf"(?<![A-Za-z\d.+-])(?:({_VALUE})(?:\s+to\s+|\s+and\s+[∼~≈]?\s*|\s*[至到]\s*))?({_VALUE})\s*"
    r"(c?m(?:\^?[−-]3|⁻³)|/\s*c?m(?:\^?3|³)"
    r"|(?:[kcm]?m)(?![−-]\d)(?:\s*(?:/\s*(?:s|day)|s\^?-1))?|(?:ms|秒|s(?:ec(?:ond)?s?)?)(?!\s*[−-]\d)|[npμµm]?T|°C|℃|K|°|%|％|倍"
    r"|[mkM]A|(?<=\d)A|[mkM]?V(?:\s*(?:/\s*m|m(?:\^?-1|⁻¹)))?|[纳微]特斯拉|[毫千兆]安(?:培)?|安培"
    r"|(?:[毫千兆]伏(?:特)?|伏特)(?:\s*[/每]\s*米)?"
    r"|(?:公里|千米|毫米|厘米|米)(?:\s*(?:/|每)\s*秒)?)"
    r"(?![a-zA-Z0-9⁻²³]|\s*[/^每])"
)
_SCALE = {"ms":("s", -3), "km": ("m", 3), "cm": ("m", -2), "mm": ("m", -3), "mT": ("T", -3),
          "cm-3": ("m-3", 6),
          "MA": ("A", 6), "kA": ("A", 3), "mA": ("A", -3),
          "MV": ("V", 6), "kV": ("V", 3), "mV": ("V", -3),
          "μT": ("T", -6), "µT": ("T", -6), "nT": ("T", -9), "pT": ("T", -12)}


def quantities(text):
    # Require an explicit exponent. A PDF may flatten 10⁷ to 107, which is ambiguous.
    text=re.sub(r"(?<=\d)\s*×\s*10\s*\^\s*([+-]?\d+)",r"e\1",join_digits(text).replace("−","-"))
    text=re.sub(r"(?<=\d)\s*×\s*10(?=\d)", "×unresolved",text)
    for match in _QUANTITY.finditer(text):
        first,last,unit=match.groups()
        if first and " and " in re.sub(r"\s+"," ",match[0]):
            context=text[max(0,match.start()-22):match.start()]
            if (re.fullmatch(r"(?:19|20)\d\d",first) or re.search(
                    r"(?:\d:|\b(?:fig(?:ure)?s?|cases?|tables?|eqs?|panels?|sections?|stations?)\.?\s+)[∼~≈]?$",context,re.I)):
                first=None
        unit = re.sub(r"\s+", "", unit).replace("％", "%").replace("℃", "°C")
        unit = re.sub(r"(?<=V)m(?:\^?-1|⁻¹)$","/m",unit)
        if unit.startswith("/"):
            unit=unit[1:].rstrip("^3³")+"-3"
        unit=unit.replace("⁻³","-3").replace("^-3","-3")
        if unit in ("秒","sec","secs","second","seconds"):
            unit="s"
        name = unit.replace("每米","/米").partition("/")[0]
        if name[:2] in _ELECTRIC or name in _ELECTRIC:
            unit = _ELECTRIC.get(name, _ELECTRIC.get(name[:2])) + ("/m" if unit.endswith("米") else "")
        elif unit[0] in "公千厘毫米":
            metric = unit.replace("每秒", "/秒").split("/")[0]
            unit = _METRIC[metric] + ("/s" if unit.endswith("秒") else "")
        base, _, rate = re.sub(r"s\^?-1$", "/s", unit).partition("/")
        dim, exponent = _SCALE.get(base, (base, 0))
        # Append a power of ten exactly, without a float conversion or rounding.
        for value in (first, last) if first else (last,):
            mantissa, _, power = value.lower().partition("e")
            if len(power) > 6:
                yield ("unresolved", value, unit)
            else:
                yield (dim, rate, Decimal(mantissa + "e" + str(exponent + int(power or 0))))

