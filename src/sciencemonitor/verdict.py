"""A contradictory decision is not an endorsement. Keep the original for inspection."""
import re

LEVELS = ("直接相关", "间接相关", "方法借鉴", "相关性有限")
_NEG = (r"(?:没有|并非|不是|不算|未必|尚无|缺乏|不具备|未|不|无)(?:与[^。，；]{1,12})?"
        r"(?:实质性(?:的)?|明显的|任何)?直接(?:相关|关联|关系|联系|对应|契合|关系到)")
_DIRECT = r"直接(?:相关|关联|对应|契合|关系到)|密切相关|高度契合"


def reconcile(kind, label, reason, *, evidence=True):
    reason = str(reason or "").strip()
    issues = []
    if not reason or not evidence:
        issues.append("缺少理由或可定位的研究证据")
    reason = re.sub(r"(?:并未|并无|未见|不存在|没有|未|无)(?:发生|出现|明显|实质性|任何)?(?:数值|对象|统计口径)?(?:事实错误|错误|误写|混淆|夸大|遗漏|过[度于]外推|矛盾)", "", reason)
    if kind == "关联":
        explicit = re.search(_DIRECT, re.sub(_NEG, "", reason))
        limited = re.search(_NEG+r"|(?:仅|只)(?:为|属|能|有|是)?(?:方法借鉴|间接相关|间接联系)|(?:相关|关联)性有限|^间接相关",reason)
        conflict = (label=="直接相关" and limited) or (label in LEVELS[1:] and explicit)
    elif kind == "标签":
        reject = re.search(r"缺乏.{0,8}依据|缺乏.{0,6}证据|无.{0,6}证据|(?:建议|应|需)(?:予以)?(?:删除|去除|移除|排除)|不应保留|未(?:实际)?使用", reason)
        conflict = (label in ("有直接依据","保留","无法判断","支持") and reject) or (
            label in ("去除","现有证据不足以保留") and re.search(r"建议保留|应当保留|证据充分", reason))
    else:
        error = re.search(r"口径不一致|误归|归属错误|对象错误|误(?:译|写|标)|事实错误|夸大|混淆|不符|遗漏|有误|需(?:要)?(?:修正|纠正|改正)|错误地", reason)
        error = error or re.search(r"(?<![未不无])(?:把|将)[^，。]{1,22}写成|未验证.{0,24}写成已经|与原文相反|遗漏限定|未限定导致|以偏概全|泛化歧义",reason)
        conflict = (label in ("支持","准确","未确认","原表述有依据","修订稿有依据") and error) or (
            label in ("错误","存疑","需要纠正","矛盾") and not error and
            re.search(r"表述正确|符合原文|完全一致|无需修订|与原文相符|无相反证据|指控不成立",reason))
    if label in ("支持","未确认") and re.search(r"需补限定|归属错误|缺少必要限定|混淆|误写|有误|错误地|缺乏.{0,6}依据|与原文不符|应(?:删除|去除|改为)|(?:过度|过于)外推|建议(?:删除|去除)|夸大",reason):
        conflict=True
    if label in ("错误","矛盾","无依据") and re.search(r"(?:判断|标签|表述|概括)(?:完全)?准确|表述正确|无需修订",reason):
        conflict=True
    if conflict:
        issues.append("判断与书面理由可能相反，保留原始回答")
    return dict(raw=label,decision="待复核" if issues else label,issues=issues)


def relation_issues(text, *, completeness=False):
    lead = re.match(r"^\s*(?:1[.、]\s*)?(直接相关|间接相关|方法借鉴|相关性有限)[\s。｜：:，、。-]*(.*)",text,re.S)
    if not lead or not completeness and not lead[2].strip():
        return []
    return reconcile("关联",lead[1],lead[2])["issues"]


def duration_context(source, issues, *, numbered=False):
    pair=re.search(r"同一时长的 (\d+) 个月与 (\d+) 天", " ".join(issues))
    if not pair:
        return ""
    duration=rf"(?<![\d.])(?:{pair[1]}[-‐‑– ]*months?|{pair[2]}[-‐‑– ]*days?)\b"
    hits=list(re.finditer(duration,source,re.I))
    excerpts=sorted(hits,key=lambda m: not re.search(duration,source[m.end():m.end()+180],re.I))[:5]
    options={f"D{i}":source[max(0,m.start()-210):m.end()+225] for i,m in enumerate(excerpts,1)}
    if numbered:
        return options
    return "\n核对每个时长对应的对象，不要将相邻时长当作同义换算。证据不足时省略时长并提示复核。\n"+"\n".join(options.values())


def time_issues(source, output):
    # Require an unambiguous subject-bound year pair, never the union of all data periods.
    for months,days in re.findall(r"(?<![-.\d])([1-9]\d?)\s*个月\s*[（(]\s*约?\s*(\d{1,5})\s*天\s*[）)]",output):
        if not 26*int(months)<=int(days)<=32*int(months):
            return [f"同一时长的 {months} 个月与 {days} 天不相容。核查原文中窗口、间隔、样本数的定义，无法证实的换算请省去。"]
    for name in ("TEC", "EUV", "VTEC", "GEC", "GNSS", "GPS", "CHAMP", "GRACE"):
        if name not in output.upper():
            continue
        years = r"((?:19|20)\d\d)\s*年?\s*(?:至|到|[-–—~‐−]|to|through|and)\s*((?:19|20)\d\d)"
        term = rf"(?<![A-Za-z]){name}(?![A-Za-z])"
        refs = set(re.findall(term + r"(?:\s+(?:measurements?|data|series|records?|observations?|from|between|during|for|collected|in|over|the|period|of)){0,7}\s+" + years,source,re.I))
        if len(refs)!=1:
            continue
        claims = re.findall(years + r"年?(?:的)?\s*"+term+"|"+term+r"(?:数据|观测|记录|时段|序列|为|覆盖|范围|从|自|时间|是|取自|在|采用|使用|期间|分析|\s){0,8}"+years,output,re.I)
        if any((a or c,b or d) not in refs for a,b,c,d in claims):
            return [name+" 的时段与原文绑定的数据时间不一致，请分别核对驱动量和被分析量。"]
    return []
