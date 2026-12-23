"""Restrict automatic tagging to topical evidence, independently of text coverage."""
from __future__ import annotations

import re

_EXCLUDED = re.compile(
    r"(?:references|bibliography|acknowledg(?:e)?ments?|background|related work|affiliations?|"
    r"参考文献|研究背景|相关工作|作者单位|致谢|和我已有工作的关系|后续问题|需要人工复核)", re.I,
)
_SCIENCE = re.compile(
    r"(?:abstract|introduction|(?:data and )?methods?|materials and methods|observations?|results?|"
    r"discussion|conclusions?|appendix(?:\s+[A-Z])?|摘要|研究方法|数据|结果|讨论|结论|附录)", re.I,
)
_URL = re.compile(r"(?i)(?:https?://|www\.|doi:\s*10\.)[^\s<>]+|\b[a-z0-9.-]+\.(?:org|com|net|edu|ch)(?:/\S*)?")
_LABEL = re.compile(r"^\s*(?:[-*]\s*)?(?:标签[：:]|\[(?:PDF|DOI)\]|related_summary_tags:|#\S+/)")
_AFFILIATION = re.compile(r"^\s*(?:\d+\s*)?(?:department of|institute of|university of|school of)\b", re.I)
FAC = r"field[-\s‐–]?aligned (?:and perpendicular )?currents?|场向电流|电流体系|电流线|(?<![a-z0-9])facs?(?![a-z0-9])"
_SPACE = r"\b(?:spacecraft|ionospher\w*|solar wind|magnet\w*|interplanetary|swarm|geomagnetic|aurora\w*|satellite)\b|卫星|太阳风|极光|磁层|电离层|地磁"
_CAMPAIGN = r"\b(?:data|measur\w*|observ\w*|solar wind|spacecraft|satellite|swepam|mag)\b|观测|卫星|数据|太阳风"


def tag_evidence_text(text: str) -> str:
    """A tagging-only view. Never alters the paper source or exempts analysis blocks."""
    kept = []
    excluded = False
    for line in str(text or "").splitlines():
        heading = re.sub(r"^[#\d.\s]+", "", line).strip(" :：")
        if heading.casefold() in {"references", "bibliography", "参考文献", "- 「文中引用」"}:
            break
        if _EXCLUDED.fullmatch(heading):
            excluded = True
        elif _SCIENCE.fullmatch(heading):
            excluded = False
        if excluded or _LABEL.match(line) or _AFFILIATION.match(line):
            continue
        kept.append(_URL.sub(" ", line))
    return "\n".join(kept)


_CITED = re.compile(r"\bet al\.?\s*[,([]*\s*(?:19|20)\d{2}|\b(?:previous|earlier|other) (?:studies|work)|此前研究|前人|他人|已有研究|等人",re.I)
_NEGATED = re.compile(r"\b(?:did not|do not|without|(?-i:[Nn]o)|not using|excluded|excluding|future work)\b|未(?:实际)?使用|未采用|未涉及|不包含|未来可",re.I)
_WAVELET = r"\bwavelet(?:s|\b)|小波"


def topical_sentences(text, pattern):
    for sentence in re.split(r"(?<=[!?。；;])|(?<!\bet al\.)(?<=\.)\s+(?=[A-Z])|\n+",text):
        if not re.search(pattern,sentence,re.I):
            continue
        if _CITED.search(sentence) and not re.search(r"\bwe (?:also |here )?(?:use|apply|applied|adopt|perform)|本文采用",sentence,re.I):
            continue
        if not _NEGATED.search(sentence):
            yield sentence


def _mission_role(tag,text):
    names = {"仪器/电离层测高仪":r"ionosondes?|电离层测高仪","仪器/射电掩星":r"radio occultation|射电掩星"}
    name = tag.split("/")[-1]
    if tag not in names and name not in {"CHAMP","DMSP","GRACE","GRACE-FO","Swarm","MMS","SuperDARN"}:
        return True
    symbol = r"Swarm(?:[- ]?[ABC])?" if name=="Swarm" else re.escape(name)
    pattern = names.get(tag,r"(?<![a-z0-9-])"+symbol+r"(?![a-z0-9-])")
    mentions = list(topical_sentences(text,pattern))
    if not mentions:
        return False
    if len(mentions)>2 or len(text)<3000:
        return True
    active = r"\b(?:we|our|this (?:work|study|paper)|herein|were (?:used|obtained|derived|taken)|are used)\b|本文|本研究|使用|采用|利用"
    data = r"data|observ|measure|record|acceleromet|数据|观测|测量"
    return any(re.search(active,s,re.I) and re.search(data,s,re.I) for s in mentions)


def corroborated_missions(tags,proposed,title,methods,source):
    """A secondary rule hit in long text also needs a role in the title or central claims."""
    kept=[]
    signals={"事件/亚暴":r"substorms?|亚暴","事件/磁重联":r"reconnection|磁重联",
             "事件/地震":r"\bearthquakes?\b|地震",
             "模型/WACCM":r"WACCM(?![-‐‑– ]?X)","模型/WACCM-X":r"WACCM[-‐‑– ]?X",
             "对象/极区/极光":r"\baurora\w*|极光","对象/磁层/太阳风耦合":r"solar.wind|太阳风|日地耦合",
             "对象/磁层/电流体系":FAC,"指数/Kp":r"(?<![a-z0-9])Kp(?![a-z0-9])|K指数",
             "指数/Dst":r"(?<![a-z0-9])Dst(?![a-z0-9])|D指数"}
    for tag in tags:
        token=re.escape(tag.split("/")[-1])
        if len(source)>3000 and tag not in proposed and tag in signals and not re.search(signals[tag],title+" "+methods,re.I):
            continue
        if (len(source)>3000 and tag not in proposed and re.fullmatch(r"仪器/(?:CHAMP|GRACE(?:-FO)?|Swarm|ACE|DMSP|MMS)",tag)
                and not re.search(rf"(?<![a-z0-9]){token}(?![a-z0-9])",title+" "+methods,re.I)):
            continue
        kept.append(tag)
    return kept


def supports_signal(tag: str, text: str) -> bool:
    """Shared ambiguous acronym tests for suggested and inferred labels."""
    def found(pattern):
        return re.search(pattern, text, re.I) is not None

    def supported_nearby(pattern, signal):
        return any(re.search(signal, text[max(0, hit.start()-160):hit.end()+160], re.I)
                   for hit in re.finditer(pattern, text, re.I))

    if tag.startswith("仪器/") and not _mission_role(tag,text):
        return False
    if tag=="模型/AMPERE":
        return any(topical_sentences(text,r"\bAMPERE\s*(?:model\b|模型)|模型\s*AMPERE\b"))
    if tag in {"模型/WACCM","模型/WACCM-X"}:
        variant=r"WACCM[-‐‑– ]?X" if tag.endswith("-X") else r"WACCM(?![-‐‑– ]?X)"
        return any(topical_sentences(text,rf"(?<![a-z0-9]){variant}(?![a-z0-9])"))
    if tag in {"指数/Dst","指数/Kp","指数/AE"}:
        term = rf"(?<![a-z0-9]){re.escape(tag.split('/')[-1])}(?![a-z0-9])"
        analog = r"\banalog(?:ous|y)? (?:to|of|with)\b|类比|仿照"
        if found(term) and found(analog):
            return any(not re.search(analog,s,re.I) for s in topical_sentences(text,term))
    if "小波" in tag:
        return any(topical_sentences(text,_WAVELET))
    if tag == "方法/数值模拟" and re.match(r"\s*(?:editorial|社论)\b",text,re.I):
        return bool(re.search(r"we (?:performed|ran|conducted)\b.{0,40}simulations?|本文(?:采用|开展|进行)了?数值模拟",text,re.I))
    if tag in {"对象/磁层/电流体系", "对象/极区/FACs"}:
        text = " ".join(topical_sentences(text,FAC))
        return found(r"field[-\s‐–]?aligned (?:and perpendicular )?currents?|场向电流|电流体系|电流线") or supported_nearby(FAC, _SPACE)
    if tag == "对象/极区/极光" and found(r"\baurora\w*|极光"):
        stripped=re.sub(r"\bauroral[- ]+(?:electrojet|zones?|latitudes?)\b|极光(?:电集流|电射流|带纬度)","",text,flags=re.I)
        return bool(re.search(r"\baurora\w*|极光",stripped,re.I))
    if tag == "仪器/极光图像":
        return any(re.search(r"imag(?:e|ery|ing)|photograph|camera|照片|成像|图像|相机",s,re.I)
                   for s in topical_sentences(text,r"aurora(?:l)?|极光"))
    if tag == "仪器/ACE":
        return supported_nearby(r"(?<![a-z0-9])ace(?![a-z0-9])|advanced composition explorer", _CAMPAIGN)
    if tag == "指数/IMF" or tag.startswith("指数/IMF/"):
        if tag != "指数/IMF" and not (
            found(r"(?:imf|interplanetary magnetic field|行星际磁场)[ _-]*b[ _-]*" + tag[-1] + r"(?![a-z0-9])")
            or re.search(r"(?<![a-z0-9])B[_ ]?" + tag[-1] + r"(?![a-z0-9])", text)):
            return False
        return found(r"interplanetary magnetic field|行星际磁场") or (
            supported_nearby(r"(?<![a-z0-9])imf(?:[_ ]?b[_ ]?[xyz])?(?![a-z0-9])", _SPACE)
            and not found(r"initial mass function|international monetary fund"))
    if tag == "对象/电离层/闪烁":
        return any(re.search(r"ionospher|GNSS|GPS|电离层|导航卫星",s,re.I)
                   for s in topical_sentences(text,r"scintillation|闪烁"))
    if tag.startswith("对象/热层/风场") and found(r"\bHWM(?:07|14|93)?\b|horizontal wind model"):
        if found(r"ray.tracing|射线追踪|射线追溯|反向追踪|background (?:neutral )?winds?|背景风场"):
            wind = r"thermospheric winds?|neutral winds?|热层风|中性风"
            return any(re.search(r"\b(?:observ\w*|measur\w*|FPI|radar|compar\w*)\b|实测|比较|观测",s,re.I)
                       for s in topical_sentences(text,wind))
    if tag == "对象/热层":
        return found(r"热层|thermospher\w*|upper atmosphere|neutral density|卫星阻力|[Oo]\s*/\s*N[2₂]")
    if tag == "对象/热层/成分":
        return found(r"热层成分|热层.{0,8}组分|thermospher\w*.{0,35}composition|[Oo]\s*/\s*N[2₂]|"
                     r"一氧化氮|二氧化碳|nitric oxide|carbon dioxide|\bco2\b|\bNO cooling\b")
    return True


def title_evidence_tags(tags, title, body, rules, formal):
    """Only unambiguous concepts from the title can add formal labels.

    For ambiguous names, require a second domain signal in the title or the
    opening passages. Bibliographic data and review commentary cannot add tags.
    """
    if not title or "信息来源/仅元数据" in tags:
        return tags
    title = re.sub(r"[‐‑–—]", "-", title)
    if re.search(r"(?:^|[. ])(?:editorial|corrigendum|erratum|retraction)\s*[:：]|^社论", title, re.I):
        return [tag for tag in tags if tag.startswith("信息来源/")]
    lead = title + " " + body[:900]
    matched = [tag for tag, patterns in rules.items() if tag in formal and
               re.search(patterns[0], title, re.I) and all(re.search(p, lead, re.I) for p in patterns[1:])]
    return list(dict.fromkeys([*tags, *matched]))
