"""Research object decisions shared by ingestion and historical business reads."""
from dataclasses import dataclass
import re

from .utils import normalize_text

RULE_VERSION = 'scope-v5-real-space-objects'
SUBJECTS = (
    r'\b(?:frb|fast radio burst|pulsar|neutron star|black hole|galax(?:y|ies)|quasar)s?\b',
    r"\b(?:earth(?:'s)? core|core[- ]mantle|diamond anvil)\b",
    r'\basteroid\b.*\b(?:weathering|surface|spectr|famil)', r'\bspace weathering\b',
    r'\b(?:impact crater|mare fecunditatis|mare tranquillitatis|lunar (?:geolog\w*|mineral\w*)|mineralogy|laboratory (?:optics|optical|camera))\b|矿物学|月球矿物|实验室光学',
)
DOMAIN = re.compile(r'\b(?:ionosph\w*|thermosph\w*|magnetosph\w*|solar wind|geomagnetic\w*|interplanetary|heliosph\w*|auror\w*|coronal\w*|solar (?:flares?|cycles?|polar|activity)|satellite drag|orbit(?:al)? decay|total electron content|radiation belts?|superdarn|sporadic e|f[-‐ ]region|joule heating)\b|电离层|热层|磁层|空间天气|太阳风', re.I)
# Specific physical objects and established instruments/acronyms may establish
# relevance; generic operational/prediction/scintillation words may not.
DOMAIN = re.compile(DOMAIN.pattern + r"|\b(?:space weather|cme|coronal mass ejection|imf|tec|plasma bubble|gnss scintillation|field[- ]aligned currents?|neutral density|upper atmosphere|tids|mstid|equatorial ionization anomaly|ring current|plasmasphere|polar cap|substorm|fabry[- ]perot|drag environment)\b|地磁暴|卫星阻力|轨道衰减", re.I)
# Curated physical objects, separate from broad topic keywords. Hyphens and
# plural morphology describe the same object; bare forecast/chorus/SEP do not.
DOMAIN = re.compile(DOMAIN.pattern + r"|\b(?:foreshock of earth|earth(?:'s)? foreshock|plasma sheets?|lunar plasma|solar[- ]energetic[- ]particles?|magnetotail|magnetopause|plasmapause|magnetosheath|solar[- ]corona|sunspots?|solar[- ]prominences?|filament[- ]eruptions?|plasmaspheric[- ]hiss|(?:whistler[- ]mode|emic)[- ]waves?|(?:martian|jovian|saturnian|mercurian|venusian|planetary)[- ](?:plasma|exosph\w*))\b|磁尾|磁层顶|磁鞘|日冕|日球层|太阳高能粒子|辐射带|波粒相互作用", re.I)
# Mission names need a physical context in the same clause, not a bare acronym
# or generic words such as waves, plasma, simulations or spacecraft.
MISSION = re.compile(r'\b(?:mms|magnetospheric multiscale|cluster)\b', re.I)
MISSION_CONTEXT = re.compile(r'\b(?:cusp|bow shock|foreshock|ion cyclotron waves?|mirror mode structures?|bursty bulk flows?|reconnection)\b', re.I)
BRIDGE = re.compile(r"\b(?:(?:terrestrial|earth(?:'s)?|earth’s)\s+(?:ionosph\w*|magnetosph\w*|thermosph\w*)|ionosph\w*\s+(?:disturbances?|probes?|measurements?)|satellite drag|space weather forecast\w*)\b", re.I)
# Negate a relationship to the domain, never an arbitrary scientific predicate.
RELATION_PREFIX = re.compile(r"(?:\b(?:unrelated|unconnected)\s+to|\b(?:not|no longer)\s+(?:related|relevant|connected)\s+to|\bnot\s+(?:about|concerned with)|\b(?:do|does)\s+not\s+(?:study|investigate)|\bno\s+relation\s+to|\b(?:only|solely)\s+(?:as\s+)?background(?:\s+(?:on|of))?|(?:与|和))\s*[^,;.!?。；，]{0,70}$", re.I)
RELATION_SUFFIX = re.compile(r"^(?:\s+(?:is|are)\s+(?:unrelated|irrelevant)\s+to\s+(?:this|our|the|present)\s+(?:study|work|research)|(?:密度|扰动|变化|影响)?(?:无关|不相关))|^.{0,35}?(?:\b(?:only|solely)\s+(?:as\s+)?background|\bas\s+background\s+only|仅(?:作|为|是).{0,8}背景)", re.I)


def _active_matches(clause, pattern):
    for match in pattern.finditer(clause):
        before, after = clause[:match.start()], clause[match.end():]
        prefix = RELATION_PREFIX.search(before)
        # Chinese 与/和 alone is an ordinary conjunction, only its negative
        # suffix establishes a relationship denial.
        negative_prefix = prefix and prefix.group().strip() not in {'与','和'} and not re.search(r'\bnot\s+unrelated\s+to\s*$', before)
        if not negative_prefix and not RELATION_SUFFIX.search(after):
            yield match.group()



@dataclass(frozen=True)
class ScopeDecision:
    decision: str
    reason_codes: tuple[str, ...]
    matched_evidence: tuple[str, ...]
    rule_version: str = RULE_VERSION


def monitor_scope_decision(title: str, abstract: str = '') -> ScopeDecision:
    heading = re.sub(r'[-‐‑–]', ' ', normalize_text(title).replace('’', "'"))
    body = re.sub(r'[-‐‑–]', ' ', normalize_text(abstract))
    clauses = re.split(r'[.!?。;；，]|\b(?:but|however|whereas|yet)\b|但是|然而|但|却', heading+';'+body)
    nonspace = [hit for clause in clauses for pattern in SUBJECTS for hit in _active_matches(clause,re.compile(pattern))]
    bridges = [hit for clause in clauses for hit in _active_matches(clause, BRIDGE)]
    evidence = [hit for clause in clauses for hit in _active_matches(clause, DOMAIN)]
    evidence.extend(hit for clause in clauses if any(_active_matches(clause, MISSION))
                    for hit in _active_matches(clause, MISSION_CONTEXT))
    if nonspace and not bridges:
        return ScopeDecision('exclude', ('non_space_research_object',), tuple(nonspace))
    if evidence or bridges:
        return ScopeDecision('include', ('explicit_application_bridge' if nonspace else 'space_domain_evidence',), tuple(dict.fromkeys(evidence+bridges)))
    reason = 'negated_or_background_domain_relation' if DOMAIN.search(heading+' '+body) else 'no_domain_evidence_in_available_material' if body else 'awaiting_abstract'
    return ScopeDecision('uncertain', (reason,), ())
