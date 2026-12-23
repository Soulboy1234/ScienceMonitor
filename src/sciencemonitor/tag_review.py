from __future__ import annotations

from .report_quality import solar_polar_without_terrestrial_evidence, note_evidence_title, supported_instrument_acronym

import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from .article_summary_markdown import (
    build_tag_line,
    extract_summary_doi,
    extract_numbered_line,
    extract_summary_body,
)
from .config import article_summaries_root, deep_reads_root, formal_tags_markdown_path, project_root, reports_root
from .tag_governance import (
    OutputTagRewriteEntry,
    OutputTagRewriteResult,
    _infer_pending_family_id,
    _infer_pending_context_prefixes,
    managed_tag_rows,
    _managed_tags,
    formal_tag_labels,
    govern_pending_candidate_tag,
    record_pending_tags,
    refresh_pending_tag_files,
    resolve_existing_output_tag,
)
from .output_guard import publish, snapshot
from .tag_evidence import supports_signal, tag_evidence_text, title_evidence_tags
from .tags import clean_tag_text, load_tag_taxonomy, normalize_haystack_text, tag_rules


FORMAL_ROOTS = ("对象", "事件", "指数", "仪器", "数据", "方法", "模型", "工具", "特征", "应用", "信息来源")
_RULES = tag_rules("review")
CATEGORY_DEFAULT_ROOT = _RULES["CATEGORY_DEFAULT_ROOT"]
DATA_ROOT_HINTS = tuple(_RULES["DATA_ROOT_HINTS"])
TOOL_ROOT_HINTS = ("工具", "软件", "脚本", "代码", "平台", "框架", "库")
MODEL_ROOT_HINTS = tuple(_RULES["MODEL_ROOT_HINTS"])
METHOD_ROOT_HINTS = tuple(_RULES["METHOD_ROOT_HINTS"])
TAG_REVIEW_CONTEXTS = set(_RULES["TAG_REVIEW_CONTEXTS"])
PENDING_LIMIT_BY_CONTEXT = _RULES["PENDING_LIMIT_BY_CONTEXT"]
PENDING_FAMILY_PRIORITY = _RULES["PENDING_FAMILY_PRIORITY"]
PENDING_DETAIL_PENALTY_KEYWORDS = tuple(_RULES["PENDING_DETAIL_PENALTY_KEYWORDS"])
SATELLITE_SUBJECT_PATTERNS = tuple(_RULES["SATELLITE_SUBJECT_PATTERNS"])
SATELLITE_IMPACT_PATTERNS = tuple(_RULES["SATELLITE_IMPACT_PATTERNS"])
SATELLITE_ENVIRONMENT_PATTERNS = tuple(_RULES["SATELLITE_ENVIRONMENT_PATTERNS"])
SATELLITE_IMPACT_NEGATION_PATTERNS = tuple(_RULES["SATELLITE_IMPACT_NEGATION_PATTERNS"])
SATELLITE_ORBIT_DECAY_PATTERNS = tuple(_RULES["SATELLITE_ORBIT_DECAY_PATTERNS"])
OPERATIONAL_FORECAST_PATTERNS = tuple(_RULES["OPERATIONAL_FORECAST_PATTERNS"])
OPERATIONAL_FORECAST_NEGATION_PATTERNS = tuple(_RULES["OPERATIONAL_FORECAST_NEGATION_PATTERNS"])
THERMOSPHERE_CONTEXT_PATTERNS = tuple(_RULES["THERMOSPHERE_CONTEXT_PATTERNS"])
THERMOSPHERE_DENSITY_POSITIVE_PATTERNS = tuple(_RULES["THERMOSPHERE_DENSITY_POSITIVE_PATTERNS"])
THERMOSPHERE_DENSITY_NEGATION_PATTERNS = tuple(_RULES["THERMOSPHERE_DENSITY_NEGATION_PATTERNS"])
THERMOSPHERE_WIND_POSITIVE_PATTERNS = tuple(_RULES["THERMOSPHERE_WIND_POSITIVE_PATTERNS"])
THERMOSPHERE_WIND_NEGATION_PATTERNS = tuple(_RULES["THERMOSPHERE_WIND_NEGATION_PATTERNS"])
ETA_PATTERNS = tuple(_RULES["ETA_PATTERNS"])
ADA_PATTERNS = tuple(_RULES["ADA_PATTERNS"])
IONOSPHERE_CONTEXT_PATTERNS = tuple(_RULES["IONOSPHERE_CONTEXT_PATTERNS"])
IONOSPHERE_TEC_POSITIVE_PATTERNS = tuple(_RULES["IONOSPHERE_TEC_POSITIVE_PATTERNS"])
IONOSPHERE_ELECTRON_DENSITY_POSITIVE_PATTERNS = tuple(_RULES["IONOSPHERE_ELECTRON_DENSITY_POSITIVE_PATTERNS"])
POLAR_CONTEXT_PATTERNS = tuple(_RULES["POLAR_CONTEXT_PATTERNS"])
GEOMAGNETIC_STORM_PATTERNS = tuple(_RULES["GEOMAGNETIC_STORM_PATTERNS"])
SUDDEN_COMMENCEMENT_PATTERNS = tuple(_RULES["SUDDEN_COMMENCEMENT_PATTERNS"])
EARTHQUAKE_PATTERNS = tuple(_RULES["EARTHQUAKE_PATTERNS"])
EARTHQUAKE_NEGATION_PATTERNS = tuple(_RULES["EARTHQUAKE_NEGATION_PATTERNS"])
SUBSTORM_PATTERNS = tuple(_RULES["SUBSTORM_PATTERNS"])
SNMC_PATTERNS = tuple(_RULES["SNMC_PATTERNS"])
STATISTICAL_STUDY_PATTERNS = tuple(_RULES["STATISTICAL_STUDY_PATTERNS"])
PINN_PATTERNS = tuple(_RULES["PINN_PATTERNS"])
XAI_PATTERNS = tuple(_RULES["XAI_PATTERNS"])
TIME_LAG_CORRELATION_PATTERNS = tuple(_RULES["TIME_LAG_CORRELATION_PATTERNS"])
PROBABILITY_GAIN_PATTERNS = tuple(_RULES["PROBABILITY_GAIN_PATTERNS"])
ELECTROKINETIC_PATTERNS = tuple(_RULES["ELECTROKINETIC_PATTERNS"])
INVERSE_PIEZOELECTRIC_PATTERNS = tuple(_RULES["INVERSE_PIEZOELECTRIC_PATTERNS"])
DST_INDEX_PATTERNS = tuple(_RULES["DST_INDEX_PATTERNS"])
DST_INDEX_STRONG_PATTERNS = tuple(_RULES["DST_INDEX_STRONG_PATTERNS"])
DST_INDEX_NEGATION_PATTERNS = tuple(_RULES["DST_INDEX_NEGATION_PATTERNS"])
KP_INDEX_PATTERNS = tuple(_RULES["KP_INDEX_PATTERNS"])
KP_INDEX_STRONG_PATTERNS = tuple(_RULES["KP_INDEX_STRONG_PATTERNS"])
KP_INDEX_EXCLUSION_PATTERNS = tuple(_RULES["KP_INDEX_EXCLUSION_PATTERNS"])
KP_INDEX_NEGATION_PATTERNS = tuple(_RULES["KP_INDEX_NEGATION_PATTERNS"])
SOLAR_WIND_PATTERNS = tuple(_RULES["SOLAR_WIND_PATTERNS"])
HIGH_SPEED_FLOW_PATTERNS = tuple(_RULES["HIGH_SPEED_FLOW_PATTERNS"])
GEOMAGNETIC_STORM_FOCUS_PATTERNS = tuple(_RULES["GEOMAGNETIC_STORM_FOCUS_PATTERNS"])
GRAVITY_WAVE_PATTERNS = tuple(_RULES["GRAVITY_WAVE_PATTERNS"])
EUV_PATTERNS = tuple(_RULES["EUV_PATTERNS"])
FPI_PATTERNS = tuple(_RULES["FPI_PATTERNS"])
ICON_PATTERNS = tuple(_RULES["ICON_PATTERNS"])
ICON_DATA_EVIDENCE_PATTERNS = tuple(_RULES["ICON_DATA_EVIDENCE_PATTERNS"])
MISSION_DATA_EVIDENCE_PATTERNS = {label: tuple(values) for label, values in _RULES["MISSION_DATA_EVIDENCE_PATTERNS"].items()}
MISSION_DATA_NEGATION_PATTERNS = {label: tuple(values) for label, values in _RULES["MISSION_DATA_NEGATION_PATTERNS"].items()}
PLANET_PATTERNS_BY_NAME = {label: tuple(values) for label, values in _RULES["PLANET_PATTERNS_BY_NAME"].items()}
ESCAPE_PATTERNS = tuple(_RULES["ESCAPE_PATTERNS"])
SUN_TO_EARTH_EXPLICIT_PATTERNS = tuple(_RULES["SUN_TO_EARTH_EXPLICIT_PATTERNS"])
SUN_TO_EARTH_SOLAR_DRIVER_PATTERNS = tuple(_RULES["SUN_TO_EARTH_SOLAR_DRIVER_PATTERNS"])
SUN_TO_EARTH_MAGNETOSPHERE_PATTERNS = tuple(_RULES["SUN_TO_EARTH_MAGNETOSPHERE_PATTERNS"])
SUN_TO_EARTH_IONOSPHERE_PATTERNS = tuple(_RULES["SUN_TO_EARTH_IONOSPHERE_PATTERNS"])
SUN_TO_EARTH_THERMOSPHERE_PATTERNS = tuple(_RULES["SUN_TO_EARTH_THERMOSPHERE_PATTERNS"])
SUN_TO_EARTH_COUPLING_PATTERNS = tuple(_RULES["SUN_TO_EARTH_COUPLING_PATTERNS"])
SUN_TO_EARTH_NEGATION_PATTERNS = tuple(_RULES["SUN_TO_EARTH_NEGATION_PATTERNS"])
NON_EARTH_PLANET_PATTERNS = tuple(_RULES["NON_EARTH_PLANET_PATTERNS"])
BROAD_TAG_DROP_PATTERNS = tuple(_RULES["BROAD_TAG_DROP_PATTERNS"])
DEEP_READ_VIRTUAL_OBJECT_PREFIXES = tuple(_RULES["DEEP_READ_VIRTUAL_OBJECT_PREFIXES"])
DEEP_READ_VIRTUAL_OBJECT_TAGS = set(_RULES["DEEP_READ_VIRTUAL_OBJECT_TAGS"])


@dataclass(frozen=True)
class TagReviewAuditIssue:
    path: Path
    current_tags: tuple[str, ...]
    reviewed_tags: tuple[str, ...]


@dataclass(frozen=True)
class TagReviewAuditReport:
    passed: bool
    scanned_files: int
    issues: list[TagReviewAuditIssue]


class TagReviewAgent:
    def __init__(self, root: Path) -> None:
        self.root = root
        self.taxonomy = load_tag_taxonomy(root=root)
        self.formal_labels = formal_tag_labels(root)
        self.category_labels: dict[str, set[str]] = {}
        self.leaf_map: dict[str, set[str]] = {}
        self.suffix_map: dict[str, set[str]] = {}
        for label in self.formal_labels:
            category = self.taxonomy.category_for(label)
            self.category_labels.setdefault(category, set()).add(label)
            parts = [part for part in label.split("/") if part]
            if not parts:
                continue
            self.leaf_map.setdefault(parts[-1], set()).add(label)
            for index in range(len(parts)):
                suffix = "/".join(parts[index:])
                self.suffix_map.setdefault(suffix, set()).add(label)

    def review_tags(
        self,
        tags: list[str],
        *,
        title_text: str = "",
        body_text: str = "",
        extra_text: str = "",
        max_tags: int | None = None,
        context: str = "",
        record_candidates: bool = False,
        doi: str = "",
    ) -> list[str]:
        raw_tags = [tag for tag in tags if supported_instrument_acronym(tag, self.formal_labels, title_text, body_text, extra_text)]
        if _is_deep_read_tag_context(context):
            raw_tags.extend(
                tag
                for tag in _infer_deep_read_evidence_tags(
                    title_text=title_text,
                    body_text=body_text,
                    extra_text=extra_text,
                )
                if tag not in raw_tags
            )
        inferred_context = tuple(
            self.taxonomy.infer_tags_from_text(
                title_text=title_text,
                body_text=body_text,
                extra_text=extra_text,
                max_tags=24,
            )
        )
        context_prefixes = _infer_pending_context_prefixes(title_text=title_text, body_text=body_text, extra_text=extra_text)
        reviewed: list[str] = []
        for raw in raw_tags:
            reviewed.extend(self._review_single_tag(str(raw or "").strip(), inferred_context, context_prefixes, context=context))
        normalized = [item for raw in reviewed if (item := self.taxonomy.normalize_tag(raw))]
        governed_formal: list[str] = []
        pending_candidates: list[str] = []
        for tag in normalized:
            if tag in self.formal_labels:
                if tag not in governed_formal:
                    governed_formal.append(tag)
                continue
            decision = govern_pending_candidate_tag(
                tag,
                formal_labels=self.formal_labels,
                focus_payload=self.taxonomy.payload,
                context_prefixes=context_prefixes,
            )
            if decision.status == "drop":
                continue
            if decision.status == "formal":
                for item in decision.formal_targets:
                    if item not in governed_formal:
                        governed_formal.append(item)
                continue
            if decision.tag:
                pending_candidates.append(decision.tag)
        selected_pending = self._select_pending_candidates(
            pending_candidates,
            context=context,
            title_text=title_text,
            body_text=body_text,
            extra_text=extra_text,
        )
        if record_candidates and selected_pending:
            record_pending_tags(self.root, selected_pending, context=context, doi=doi,
                                title_text=title_text, body_text=body_text)
        # Intermediate model payloads must carry candidates through to the
        # source-aware stage. Only the latter can attach a paper identity.
        if context in {"", "llm_analysis"} and not record_candidates:
            return self.taxonomy.normalize_tags(governed_formal + selected_pending, max_tags=max_tags)
        # Pending children must not suppress formal parents or use their budget.
        normalized = self.taxonomy.normalize_tags(governed_formal, max_tags=max(len(governed_formal), 1))
        status = [tag for tag in normalized if tag.startswith("信息来源/")]
        science = [tag for tag in normalized if tag not in status]
        limit = max_tags or self.taxonomy.default_max_tags
        return science[:max(0, limit - len(status))] + status[:limit]

    def _select_pending_candidates(
        self,
        pending_candidates: list[str],
        *,
        context: str,
        title_text: str,
        body_text: str,
        extra_text: str,
    ) -> list[str]:
        if not pending_candidates:
            return []
        unique_pending = self.taxonomy.normalize_tags(
            pending_candidates,
            max_tags=max(len(pending_candidates), 32),
            root=None,
            context=context,
            record_candidates=False,
        )
        unique_pending = [tag for tag in unique_pending if tag not in self.formal_labels]
        limit = PENDING_LIMIT_BY_CONTEXT.get(str(context or "").strip())
        if not limit or len(unique_pending) <= limit:
            return unique_pending

        scored: list[tuple[int, str, str]] = []
        for tag in unique_pending:
            category = self.taxonomy.category_for(tag)
            family = _infer_pending_family_id(tag, category)
            score = PENDING_FAMILY_PRIORITY.get(family, 20)
            depth = max(tag.count("/"), 0)
            score -= depth * 3
            leaf = tag.split("/")[-1]
            if len(leaf) <= 4:
                score += 4
            if any(keyword in tag for keyword in PENDING_DETAIL_PENALTY_KEYWORDS):
                score -= 10
            if tag.startswith(("仪器/", "模型/", "方法/", "应用/", "数据/")):
                score += 8
            if tag.startswith("对象/") and depth <= 2:
                score += 3
            if title_text and leaf.lower() in title_text.lower():
                score += 2
            if extra_text and leaf in extra_text:
                score -= 2
            scored.append((score, family, tag))

        scored.sort(key=lambda item: (-item[0], item[1], item[2]))
        selected: list[str] = []
        used_families: set[str] = set()
        for score, family, tag in scored:
            if len(selected) >= limit:
                break
            if family in used_families:
                continue
            selected.append(tag)
            used_families.add(family)
        if len(selected) < limit:
            for score, family, tag in scored:
                if len(selected) >= limit:
                    break
                if tag in selected:
                    continue
                selected.append(tag)
        return selected

    def _review_single_tag(
        self,
        raw_tag: str,
        inferred_context: tuple[str, ...],
        context_prefixes: tuple[str, ...],
        *,
        context: str = "",
    ) -> list[str]:
        phrase_alias = self._resolve_phrase_alias(raw_tag, context_prefixes)
        if phrase_alias is not None:
            return phrase_alias
        clean = clean_tag_text(raw_tag)
        if not clean:
            return []
        if _is_deep_read_tag_context(context):
            deep_read_resolution = _resolve_deep_read_abstract_tag(clean)
            if deep_read_resolution is not None:
                return deep_read_resolution
        if any(re.search(pattern, clean, flags=re.IGNORECASE) for pattern in BROAD_TAG_DROP_PATTERNS):
            return []
        resolved = self._resolve_to_formal(clean, inferred_context, context_prefixes)
        if resolved:
            return resolved
        styled = self._style_unknown_tag(clean)
        if _is_deep_read_tag_context(context):
            deep_read_resolution = _resolve_deep_read_abstract_tag(styled)
            if deep_read_resolution is not None:
                return deep_read_resolution
        if any(re.search(pattern, styled, flags=re.IGNORECASE) for pattern in BROAD_TAG_DROP_PATTERNS):
            return []
        resolved = self._resolve_to_formal(styled, inferred_context, context_prefixes)
        if resolved:
            return resolved
        return [styled]

    def _resolve_to_formal(self, tag: str, inferred_context: tuple[str, ...], context_prefixes: tuple[str, ...]) -> list[str] | None:
        resolved = resolve_existing_output_tag(tag, self.formal_labels)
        if resolved:
            return resolved
        clean = clean_tag_text(tag)
        if not clean:
            return None
        category_hint = self.taxonomy.category_for(clean)
        candidates = self._candidate_matches(clean, category_hint)
        if not candidates:
            return None
        if len(candidates) == 1:
            return [candidates[0]]
        best = self._pick_best_candidate(
            candidates,
            raw_tag=clean,
            inferred_context=inferred_context,
            context_prefixes=context_prefixes,
            category_hint=category_hint,
        )
        return [best] if best else None

    def _candidate_matches(self, clean: str, category_hint: str) -> list[str]:
        candidates: set[str] = set()
        for suffix in self._iter_suffixes(clean):
            candidates.update(self.suffix_map.get(suffix, set()))
        leaf = clean.split("/")[-1]
        candidates.update(self.leaf_map.get(leaf, set()))
        if category_hint:
            category_matched = {item for item in candidates if self.taxonomy.category_for(item) == category_hint}
            if category_matched:
                candidates = category_matched
        return sorted(candidates)

    def _pick_best_candidate(
        self,
        candidates: list[str],
        *,
        raw_tag: str,
        inferred_context: tuple[str, ...],
        context_prefixes: tuple[str, ...],
        category_hint: str,
    ) -> str | None:
        if not candidates:
            return None
        scored: list[tuple[int, str]] = []
        for candidate in candidates:
            score = 0
            if candidate == raw_tag:
                score += 20
            if candidate.endswith(f"/{raw_tag}"):
                score += 8
            if category_hint and self.taxonomy.category_for(candidate) == category_hint:
                score += 8
            if candidate.split("/")[-1] == raw_tag.split("/")[-1]:
                score += 3
            for prefix in context_prefixes:
                if candidate.startswith(prefix + "/") or candidate == prefix:
                    score += 10
            for inferred in inferred_context:
                if candidate == inferred:
                    score += 12
                elif candidate.startswith(inferred + "/"):
                    score += 10
                elif inferred.startswith(candidate + "/"):
                    score += 7
                else:
                    common_depth = self._common_prefix_depth(candidate, inferred)
                    if common_depth >= 2:
                        score += 5
                    elif common_depth == 1:
                        score += 2
            scored.append((score, candidate))
        scored.sort(key=lambda item: (-item[0], item[1]))
        if len(scored) == 1:
            return scored[0][1]
        if scored[0][0] > scored[1][0]:
            return scored[0][1]
        return None

    def _resolve_phrase_alias(self, raw_tag: str, context_prefixes: tuple[str, ...]) -> list[str] | None:
        original = str(raw_tag or "").strip()
        if not original:
            return None
        folded = re.sub(r"[\s_/-]+", " ", original).strip().lower()
        if not folded:
            return None
        compact = re.sub(r"[\s_/-]+", "", original).strip().lower()
        if re.fullmatch(r"(?:对象|事件)?(?:地磁暴|磁暴|geomagneticstorm|magneticstorm)", compact):
            return ["事件/磁暴"]
        if re.fullmatch(r"(?:对象)?(?:赤道热层异常|eta|equatorialthermosphereanomaly)", compact):
            return ["对象/热层/ETA"]
        if re.fullmatch(r"(?:方法)?(?:ada|上升下降加速度分析(?:ada)?|升降轨加速度分析(?:ada)?|ascendingdescendingaccelerometry)", compact):
            return ["方法/ADA"]
        if re.fullmatch(r"(?:仪器)?(?:champstar加速度计|star加速度计|champaccelerometer|champstaraccelerometer)", compact):
            return ["仪器/CHAMP"]
        if re.fullmatch(r"(?:对象|指数)?d(?:st|指数|indexst?|st)", compact):
            return ["指数/Dst"]
        if re.fullmatch(r"(?:对象|指数)?(?:kp(?:指数|index)?|k(?:指数|indexp?|pindex))", compact):
            return ["指数/Kp"]
        if re.fullmatch(r"(?:对象|指数)?(?:f10[.．]?7|f107|f107指数|f10[.．]?7指数)", compact):
            return ["指数/F107"]
        if re.fullmatch(r"(?:对象|指数)?(?:euv|euv辐射|euv通量|extremeultraviolet)", compact):
            return ["指数/EUV"]
        if re.fullmatch(r"(?:对象|仪器|数据)?(?:co2|二氧化碳|carbondioxide)", compact):
            return ["对象/热层/成分"]
        if re.fullmatch(r"(?:仪器|模型)?(?:sdwaccm|waccm|wholeatmospherecommunityclimatemodel)", compact):
            return ["模型/WACCM"]
        if re.fullmatch(r"(?:模型)?(?:nrlmsise00|nrlmsise0|nrlmsise|msise00)", compact):
            return ["模型/NRLMSISE-00"]
        if re.fullmatch(r"(?:仪器)?(?:swarmc|swarma|swarmb|swarm)", compact):
            return ["仪器/Swarm"]
        if re.fullmatch(r"(?:对象|仪器|数据)?(?:image网络|imagemagnetometernetwork|imagenetwork)", compact):
            return ["仪器/磁强计"]
        if re.fullmatch(r"(?:对象|仪器)?(?:全天空相机|allskycamera|allskyimager|asc)", compact):
            return ["仪器/全天空相机"]
        if re.fullmatch(r"(?:事件|对象|应用)?(?:卫星会合|conjunction|satelliteconjunction|cola|collisionavoidance)", compact):
            return ["事件/卫星会合"]
        if re.fullmatch(r"(?:对象)?(?:热层风|热层的风|thermosphericwind|neutralwind)", compact):
            return ["对象/热层/风场"]
        if re.fullmatch(r"(?:对象)?(?:极区对all|极区对流|polarconvection)", compact):
            return ["对象/极区/等离子体对流"]
        if re.fullmatch(r"(?:事件|对象)?(?:日冕物质抛|日冕物质抛射|cme|coronalmass(?:ejection)?)", compact):
            return ["事件/磁暴/CME"]
        if re.fullmatch(r"(?:对象)?(?:极区)?(?:极光)?(?:流光|auroralstreamer|auroralstreamers|streamer|streamers)", compact):
            return ["对象/极区/极光"]
        if re.fullmatch(r"(?:对象)?极区极光流光", compact):
            return ["对象/极区/极光"]
        if re.fullmatch(r"(?:对象|事件)?(?:极地亚暴|polarsubstorm|polarsubstorms)", compact):
            return ["事件/亚暴"]
        if re.fullmatch(r"(?:对象)?(?:极慢太阳风|慢太阳风|slowsolarwind|veryslowsolarwind)", compact):
            return ["对象/太阳风"]
        if re.fullmatch(r"(?:对象)?(?:西向电喷流|西向极光电喷流|westwardelectrojet|westwardauroralelectrojet)", compact):
            return ["对象/极区/PEJ"]
        if re.fullmatch(r"(?:对象|应用)?(?:低地球轨道|近地轨道|lowearthorbit|leo)", compact):
            return ["应用/卫星轨道"]
        if folded in {"earth", "地球"}:
            return []
        mapping = (
            ((r"低纬电离层|low latitude ionosphere|low latitude ionospheric",), ["对象/电离层/低纬"]),
            ((r"磁层状态|magnetosphere state",), ["对象/磁层"]),
            ((r"热层风|thermospheric wind|neutral wind",), ["对象/热层/风场"]),
            ((r"中性密度|neutral density|mass density",), ["对象/热层/密度"]),
            ((r"赤道热层异常|equatorial thermosphere anomaly",), ["对象/热层/ETA"]),
            ((r"上升.{0,4}下降.{0,8}加速度|ascending descending accelerometry|ascending-descending accelerometry",), ["方法/ADA"]),
            ((r"热层温度|thermospheric temperature",), ["对象/热层/温度"]),
            ((r"o n2|o/n2|thermospheric composition",), ["对象/热层/成分"]),
            ((r"polar convection boundary|极区对流边界",), ["对象/极区/对流边界"]),
            ((r"polar convection|极区对流|高纬过程 极区对流",), ["对象/极区/等离子体对流"]),
            ((r"电子密度|electron density",), self._electron_density_default(context_prefixes)),
            ((r"月球|moon",), ["对象/其他行星/月球"]),
            ((r"火星|mars|martian",), ["对象/其他行星/火星"]),
            ((r"土星|saturn|saturnian",), ["对象/其他行星/土星"]),
        )
        for patterns, targets in mapping:
            if any(re.search(pattern, folded, flags=re.IGNORECASE) for pattern in patterns):
                return list(targets)
        return None

    @staticmethod
    def _electron_density_default(context_prefixes: tuple[str, ...]) -> list[str]:
        if "对象/极区" in context_prefixes:
            return ["对象/极区/电子密度"]
        return ["对象/电离层/电子密度"]

    def _style_unknown_tag(self, clean: str) -> str:
        if any(clean == root or clean.startswith(root + "/") for root in FORMAL_ROOTS):
            return clean
        category_hint = self.taxonomy.category_for(clean)
        if category_hint == "instrument_data":
            root = self._instrument_or_data_root(clean)
        elif category_hint == "model_method":
            root = self._method_model_or_tool_root(clean)
        else:
            root = CATEGORY_DEFAULT_ROOT.get(category_hint, "对象")
        return f"{root}/{clean}" if clean and not clean.startswith(root + "/") else clean

    def _instrument_or_data_root(self, clean: str) -> str:
        if any(clean == prefix or clean.startswith(prefix + "/") for prefix in ("仪器", "数据")):
            return clean.split("/", 1)[0]
        if any(hint.lower() in clean.lower() for hint in DATA_ROOT_HINTS):
            return "数据"
        return "仪器"

    def _method_model_or_tool_root(self, clean: str) -> str:
        if any(clean == prefix or clean.startswith(prefix + "/") for prefix in ("方法", "模型", "工具")):
            return clean.split("/", 1)[0]
        if any(hint.lower() in clean.lower() for hint in TOOL_ROOT_HINTS):
            return "工具"
        if any(hint.lower() in clean.lower() for hint in MODEL_ROOT_HINTS):
            return "模型"
        if any(hint.lower() in clean.lower() for hint in METHOD_ROOT_HINTS):
            return "方法"
        if clean.isascii() and clean.upper() == clean and len(clean) >= 3:
            return "模型"
        return "方法"

    @staticmethod
    def _iter_suffixes(tag: str) -> list[str]:
        parts = [part for part in tag.split("/") if part]
        return ["/".join(parts[index:]) for index in range(len(parts))]

    @staticmethod
    def _common_prefix_depth(left: str, right: str) -> int:
        left_parts = [item for item in left.split("/") if item]
        right_parts = [item for item in right.split("/") if item]
        depth = 0
        for left_part, right_part in zip(left_parts, right_parts):
            if left_part != right_part:
                break
            depth += 1
        return depth


def _is_deep_read_tag_context(context: str) -> bool:
    return str(context or "").startswith("deep_read")


def _resolve_deep_read_abstract_tag(tag: str) -> list[str] | None:
    clean = clean_tag_text(tag)
    if not clean:
        return []
    if clean in DEEP_READ_VIRTUAL_OBJECT_TAGS:
        return []
    leaf = clean.split("/")[-1]
    folded_leaf = re.sub(r"[\s_/-]+", "", leaf).lower()
    folded_clean = re.sub(r"[\s_/-]+", "", clean).lower()
    if re.search(r"joule|焦耳加热|焦耳热", folded_leaf):
        return ["对象/极区/焦耳加热"]
    if re.search(r"fieldalignedcurrent|^facs?$|场向电流", folded_leaf):
        return ["对象/磁层/电流体系"]
    if re.search(r"inductivecircuitmodel|电感?电路模型|电路模型", folded_leaf):
        return ["模型/电路模型"]
    if re.search(r"atmosphericgravitywave|大气重力波", folded_leaf):
        return ["对象/重力波"]
    if re.search(r"tidalwave|潮汐波", folded_leaf):
        return ["对象/潮汐"]
    if re.search(r"auroralprecipitation|particleprecipitation|electronprecipitation|极光沉降|粒子沉降|电子沉降", folded_leaf):
        return ["对象/电子沉降"]
    if re.search(r"meanmolecularmass|nitricoxide|carbondioxide|atomicoxygen|一氧化氮|二氧化碳|原子氧|平均分子量", folded_leaf):
        return ["对象/热层/成分"]
    if re.search(r"plasmadensity|等离子体密度", folded_leaf):
        return ["对象/电离层/电子密度"]
    if re.search(r"plasmatemperature|等离子体温度", folded_leaf):
        return ["对象/电离层/电子温度"]
    if re.search(r"iondrift|plasmadrift|离子漂移|等离子体流速", folded_leaf):
        return ["对象/电离层/离子飘移"]
    if re.search(r"magneticfielddisturbance|地磁扰动|磁场扰动", folded_leaf):
        return ["对象/地磁"]
    if re.search(r"radiativecooling|辐射冷却", folded_leaf):
        return ["对象/热层/温度"]
    if clean.startswith(DEEP_READ_VIRTUAL_OBJECT_PREFIXES):
        return []
    if re.fullmatch(r"(?:电学)?放电(?:现象|机制)?", folded_leaf):
        return []
    if re.fullmatch(r"(?:物理)?机制(?:解释|重构)?|能量(?:转换|释放)?|动力学过程", folded_leaf):
        return []
    if folded_clean in {"对象电学放电现象", "对象能量转换", "对象物理机制", "对象动力学过程"}:
        return []
    return None


def _infer_deep_read_evidence_tags(
    *,
    title_text: str = "",
    body_text: str = "",
    extra_text: str = "",
) -> list[str]:
    title_haystack = _support_haystack(title_text=title_text, body_text="", extra_text="")
    primary_body_text = _primary_deep_read_body_text(body_text)
    haystack = _support_haystack(title_text=title_text, body_text=primary_body_text, extra_text=extra_text)
    if not haystack:
        return []

    inferred: list[str] = []

    def add(tag: str) -> None:
        if tag not in inferred:
            inferred.append(tag)

    if should_keep_sun_to_earth_coupling_tag(title_text=title_text, body_text=primary_body_text, extra_text=extra_text):
        add("对象/日地耦合")
    if _has_any(haystack, PINN_PATTERNS):
        add("方法/建模/机器学习/PINN")
    if _has_any(haystack, XAI_PATTERNS):
        add("方法/可解释模型/XAI")
    if _has_any(haystack, GEOMAGNETIC_STORM_PATTERNS):
        add("事件/磁暴")
    if should_keep_earthquake_tag(title_text=title_text, body_text=primary_body_text, extra_text=extra_text):
        add("事件/地震")
    if _has_any(haystack, DST_INDEX_PATTERNS) and should_keep_dst_index_tag(
        title_text=title_text,
        body_text=primary_body_text,
        extra_text=extra_text,
    ):
        add("指数/Dst")
    if _has_any(haystack, KP_INDEX_PATTERNS) and should_keep_kp_index_tag(
        title_text=title_text,
        body_text=primary_body_text,
        extra_text=extra_text,
    ):
        add("指数/Kp")
    title_density_signal = _has_any(title_haystack, THERMOSPHERE_DENSITY_POSITIVE_PATTERNS) or (
        _has_any(title_haystack, (r"\bdensit(?:y|ies)\b", r"密度"))
        and (_has_any(title_haystack, THERMOSPHERE_CONTEXT_PATTERNS) or _has_any(title_haystack, ETA_PATTERNS))
    )
    title_wind_signal = _has_any(title_haystack, THERMOSPHERE_WIND_POSITIVE_PATTERNS) or (
        _has_any(title_haystack, (r"\bwind(?:s)?\b", r"风"))
        and (_has_any(title_haystack, THERMOSPHERE_CONTEXT_PATTERNS) or _has_any(title_haystack, ETA_PATTERNS))
    )
    if title_density_signal and should_keep_thermosphere_density_tag(
        title_text=title_text,
        body_text=body_text,
        extra_text=extra_text,
    ):
        add("对象/热层/密度")
    if title_wind_signal and should_keep_thermosphere_wind_tag(
        title_text=title_text,
        body_text=body_text,
        extra_text=extra_text,
    ):
        add("对象/热层/风场")
    if _has_any(haystack, ETA_PATTERNS):
        add("对象/热层/ETA")
    if _has_any(haystack, ADA_PATTERNS):
        add("方法/ADA")
    if _has_any(haystack, SNMC_PATTERNS):
        add("方法/SNMC")
    if _has_any(haystack, STATISTICAL_STUDY_PATTERNS):
        add("方法/统计研究")
    if _has_any(haystack, TIME_LAG_CORRELATION_PATTERNS):
        add("特征/时滞相关")
    if _has_any(haystack, PROBABILITY_GAIN_PATTERNS):
        add("特征/概率增益")
    if _has_any(haystack, ELECTROKINETIC_PATTERNS):
        add("特征/电渗流")
    if _has_any(haystack, INVERSE_PIEZOELECTRIC_PATTERNS):
        add("特征/逆压电效应")
    return inferred


@lru_cache(maxsize=16)
def _load_tag_review_agent_cached(root_text: str, focus_mtime_ns: int, formal_mtime_ns: int) -> TagReviewAgent:
    del focus_mtime_ns, formal_mtime_ns
    return TagReviewAgent(Path(root_text))


def load_tag_review_agent(root: Path | None = None) -> TagReviewAgent:
    project = (root or project_root()).resolve()
    focus_path = project / "config" / "focus_tags.json"
    formal_path = formal_tags_markdown_path(project)
    return _load_tag_review_agent_cached(
        str(project),
        focus_path.stat().st_mtime_ns if focus_path.exists() else 0,
        formal_path.stat().st_mtime_ns if formal_path.exists() else 0,
    )


def clear_tag_review_cache() -> None:
    _load_tag_review_agent_cached.cache_clear()


def should_keep_satellite_impact_tag(
    *,
    title_text: str = "",
    body_text: str = "",
    extra_text: str = "",
) -> bool:
    positive_haystack = _primary_focus_haystack(title_text=title_text, body_text=body_text, limit=320)
    full_haystack = _support_haystack(title_text=title_text, body_text=body_text, extra_text=extra_text)
    if not positive_haystack:
        return True
    if any(re.search(pattern, full_haystack, flags=re.IGNORECASE) for pattern in SATELLITE_IMPACT_NEGATION_PATTERNS):
        return False
    if not any(re.search(pattern, positive_haystack, flags=re.IGNORECASE) for pattern in SATELLITE_SUBJECT_PATTERNS):
        return False
    if not any(re.search(pattern, positive_haystack, flags=re.IGNORECASE) for pattern in SATELLITE_ENVIRONMENT_PATTERNS):
        return False
    if not any(re.search(pattern, positive_haystack, flags=re.IGNORECASE) for pattern in SATELLITE_IMPACT_PATTERNS):
        return False
    return True


def should_keep_thermosphere_density_tag(
    *,
    title_text: str = "",
    body_text: str = "",
    extra_text: str = "",
) -> bool:
    positive_haystack = _support_haystack(title_text=title_text, body_text=body_text, extra_text="")
    full_haystack = _support_haystack(title_text=title_text, body_text=body_text, extra_text=extra_text)
    if not positive_haystack:
        return False
    if _has_any(full_haystack, THERMOSPHERE_DENSITY_NEGATION_PATTERNS):
        return False
    return _has_any(positive_haystack, THERMOSPHERE_CONTEXT_PATTERNS) and _has_any(
        positive_haystack, THERMOSPHERE_DENSITY_POSITIVE_PATTERNS
    )


def should_keep_thermosphere_wind_tag(
    *,
    title_text: str = "",
    body_text: str = "",
    extra_text: str = "",
) -> bool:
    positive_haystack = _support_haystack(title_text=title_text, body_text=body_text, extra_text="")
    full_haystack = _support_haystack(title_text=title_text, body_text=body_text, extra_text=extra_text)
    if not positive_haystack:
        return False
    if _has_any(full_haystack, THERMOSPHERE_WIND_NEGATION_PATTERNS):
        return False
    return _has_any(positive_haystack, THERMOSPHERE_WIND_POSITIVE_PATTERNS)


def should_keep_sun_to_earth_coupling_tag(
    *,
    title_text: str = "",
    body_text: str = "",
    extra_text: str = "",
) -> bool:
    haystack = _support_haystack(title_text=title_text, body_text=body_text, extra_text="")
    full_haystack = _support_haystack(title_text=title_text, body_text=body_text, extra_text=extra_text)
    if not haystack:
        return False
    if _has_any(full_haystack, SUN_TO_EARTH_NEGATION_PATTERNS):
        return False
    if _has_any(haystack, SUN_TO_EARTH_EXPLICIT_PATTERNS):
        return True
    if _has_any(full_haystack, NON_EARTH_PLANET_PATTERNS):
        return False
    if not _has_any(haystack, SUN_TO_EARTH_SOLAR_DRIVER_PATTERNS):
        return False
    if not _has_any(haystack, SUN_TO_EARTH_COUPLING_PATTERNS):
        return False
    sphere_hits = sum(
        1
        for patterns in (
            SUN_TO_EARTH_MAGNETOSPHERE_PATTERNS,
            SUN_TO_EARTH_IONOSPHERE_PATTERNS,
            SUN_TO_EARTH_THERMOSPHERE_PATTERNS,
        )
        if _has_any(haystack, patterns)
    )
    return sphere_hits >= 3


def _support_haystack(*, title_text: str = "", body_text: str = "", extra_text: str = "") -> str:
    return normalize_haystack_text(" ".join(part for part in (title_text, _strip_tag_lines(body_text), extra_text) if part))


def _primary_focus_haystack(*, title_text: str = "", body_text: str = "", limit: int = 240) -> str:
    body = _strip_tag_lines(body_text)
    return normalize_haystack_text(" ".join(part for part in (title_text, body[:limit]) if part))


def _has_any(haystack: str, patterns: tuple[str, ...]) -> bool:
    return any(re.search(pattern, haystack, flags=re.IGNORECASE) for pattern in patterns)


def _match_count(haystack: str, patterns: tuple[str, ...]) -> int:
    return sum(1 for pattern in patterns if re.search(pattern, haystack, flags=re.IGNORECASE))


def should_keep_solar_wind_tag(
    *,
    title_text: str = "",
    body_text: str = "",
) -> bool:
    positive_haystack = _primary_focus_haystack(title_text=title_text, body_text=body_text, limit=260)
    if not positive_haystack:
        return True
    return _has_any(positive_haystack, SOLAR_WIND_PATTERNS)


def should_keep_high_speed_flow_tag(
    *,
    title_text: str = "",
    body_text: str = "",
) -> bool:
    positive_haystack = _primary_focus_haystack(title_text=title_text, body_text=body_text, limit=260)
    if not positive_haystack:
        return True
    return _has_any(positive_haystack, HIGH_SPEED_FLOW_PATTERNS)


def should_keep_geomagnetic_storm_tag(
    *,
    title_text: str = "",
    body_text: str = "",
    extra_text: str = "",
) -> bool:
    title_haystack = normalize_haystack_text(title_text)
    extra_haystack = normalize_haystack_text(extra_text)
    positive_haystack = _primary_focus_haystack(title_text="", body_text=body_text, limit=260)
    if not title_haystack and not positive_haystack and not extra_haystack:
        return True
    if _has_any(title_haystack, GEOMAGNETIC_STORM_PATTERNS):
        return True
    if "related_summary_tags:" in str(extra_text or "").lower() and _has_any(extra_haystack, GEOMAGNETIC_STORM_PATTERNS):
        return True
    return _has_any(positive_haystack, GEOMAGNETIC_STORM_FOCUS_PATTERNS)


def should_keep_gravity_wave_tag(
    *,
    title_text: str = "",
    body_text: str = "",
) -> bool:
    title_haystack = normalize_haystack_text(title_text)
    positive_haystack = _primary_focus_haystack(title_text="", body_text=body_text, limit=180)
    if not title_haystack and not positive_haystack:
        return True
    if _has_any(title_haystack, GRAVITY_WAVE_PATTERNS):
        return True
    return _match_count(positive_haystack, GRAVITY_WAVE_PATTERNS) >= 2


def should_keep_euv_tag(
    *,
    title_text: str = "",
    body_text: str = "",
) -> bool:
    positive_haystack = _support_haystack(title_text=title_text, body_text=body_text, extra_text="")
    if not positive_haystack:
        return True
    return _has_any(positive_haystack, EUV_PATTERNS)


def should_keep_dst_index_tag(
    *,
    title_text: str = "",
    body_text: str = "",
    extra_text: str = "",
) -> bool:
    title_haystack = _support_haystack(title_text=title_text, body_text="", extra_text="")
    primary_body_text = _primary_deep_read_body_text(body_text)
    positive_haystack = _support_haystack(title_text=title_text, body_text=primary_body_text, extra_text="")
    full_haystack = _support_haystack(title_text=title_text, body_text=body_text, extra_text=extra_text)
    if not positive_haystack:
        return True
    if _has_any(full_haystack, DST_INDEX_NEGATION_PATTERNS):
        return False
    if _has_any(title_haystack, DST_INDEX_STRONG_PATTERNS):
        return True
    if _has_any(positive_haystack, DST_INDEX_STRONG_PATTERNS):
        return True
    space_context = (
        GEOMAGNETIC_STORM_PATTERNS
        + SOLAR_WIND_PATTERNS
        + SUN_TO_EARTH_MAGNETOSPHERE_PATTERNS
        + SUN_TO_EARTH_IONOSPHERE_PATTERNS
        + SUN_TO_EARTH_THERMOSPHERE_PATTERNS
    )
    return _has_any(positive_haystack, DST_INDEX_PATTERNS) and _has_any(positive_haystack, space_context)


def should_keep_kp_index_tag(
    *,
    title_text: str = "",
    body_text: str = "",
    extra_text: str = "",
) -> bool:
    title_haystack = _support_haystack(title_text=title_text, body_text="", extra_text="")
    primary_body_text = _primary_deep_read_body_text(body_text)
    positive_haystack = _support_haystack(title_text=title_text, body_text=primary_body_text, extra_text="")
    full_haystack = _support_haystack(title_text=title_text, body_text=body_text, extra_text=extra_text)
    if not positive_haystack:
        return True
    if _has_any(full_haystack, KP_INDEX_NEGATION_PATTERNS):
        return False
    if _has_any(title_haystack, KP_INDEX_STRONG_PATTERNS):
        return True
    if _has_any(positive_haystack, KP_INDEX_STRONG_PATTERNS):
        return True
    if _has_any(positive_haystack, KP_INDEX_EXCLUSION_PATTERNS):
        return False
    space_context = (
        GEOMAGNETIC_STORM_PATTERNS
        + SOLAR_WIND_PATTERNS
        + SUN_TO_EARTH_MAGNETOSPHERE_PATTERNS
        + SUN_TO_EARTH_IONOSPHERE_PATTERNS
        + SUN_TO_EARTH_THERMOSPHERE_PATTERNS
    )
    return _has_any(positive_haystack, KP_INDEX_PATTERNS) and _has_any(positive_haystack, space_context)


def should_keep_earthquake_tag(
    *,
    title_text: str = "",
    body_text: str = "",
    extra_text: str = "",
) -> bool:
    title_haystack = _support_haystack(title_text=title_text, body_text="", extra_text="")
    if _has_any(title_haystack, EARTHQUAKE_PATTERNS):
        return True
    primary_haystack = _primary_focus_haystack(title_text=title_text, body_text=body_text, limit=1400)
    if _has_any(primary_haystack, EARTHQUAKE_NEGATION_PATTERNS):
        return False
    if _has_any(primary_haystack, EARTHQUAKE_PATTERNS):
        return True
    extra_haystack = _support_haystack(title_text="", body_text="", extra_text=extra_text)
    if _has_any(extra_haystack, EARTHQUAKE_PATTERNS) and _has_any(
        extra_haystack,
        (
            r"\bcatalog(?:s)?\b",
            r"\bcorrelation\b",
            r"\bseismicity\b",
            r"目录",
            r"相关",
            r"强震",
        ),
    ):
        return True
    return False


def should_keep_fpi_tag(
    *,
    title_text: str = "",
    body_text: str = "",
) -> bool:
    positive_haystack = _support_haystack(title_text=title_text, body_text=body_text, extra_text="")
    if not positive_haystack:
        return True
    return _has_any(positive_haystack, FPI_PATTERNS)


def should_keep_icon_tag(
    *,
    title_text: str = "",
    body_text: str = "",
) -> bool:
    positive_haystack = _support_haystack(title_text=title_text, body_text=body_text, extra_text="")
    if not positive_haystack:
        return True
    return _has_any(positive_haystack, ICON_PATTERNS)


def should_keep_mission_data_tag(
    tag: str,
    *,
    title_text: str = "",
    body_text: str = "",
    extra_text: str = "",
) -> bool:
    patterns = MISSION_DATA_EVIDENCE_PATTERNS.get(clean_tag_text(tag))
    if not patterns:
        return True
    positive_haystack = _support_haystack(title_text=title_text, body_text=body_text, extra_text=extra_text)
    if not positive_haystack:
        return True
    negation_patterns = MISSION_DATA_NEGATION_PATTERNS.get(clean_tag_text(tag), ())
    if negation_patterns and _has_any(positive_haystack, negation_patterns):
        return False
    return _has_any(positive_haystack, patterns)


def should_keep_other_planet_tag(
    tag: str,
    *,
    title_text: str = "",
    body_text: str = "",
) -> bool:
    positive_haystack = _support_haystack(title_text=title_text, body_text=body_text, extra_text="")
    if not positive_haystack:
        return True
    parts = [part for part in clean_tag_text(tag).split("/") if part]
    if len(parts) < 3 or parts[0] != "对象" or parts[1] != "其他行星":
        return True
    planet = parts[2]
    planet_patterns = PLANET_PATTERNS_BY_NAME.get(planet)
    if planet_patterns and not _has_any(positive_haystack, planet_patterns):
        return False
    if parts[-1] == "逃逸":
        return _has_any(positive_haystack, ESCAPE_PATTERNS)
    return True


def should_keep_formal_tag(
    tag: str,
    *,
    title_text: str = "",
    body_text: str = "",
    extra_text: str = "",
) -> bool:
    clean = clean_tag_text(tag)
    if not clean or (clean.startswith("对象/极区") and solar_polar_without_terrestrial_evidence(title_text, body_text)):
        return False
    if (title_text or body_text) and not supports_signal(clean, title_text + " " + body_text):
        return False
    if clean == "应用/卫星影响":
        return should_keep_satellite_impact_tag(title_text=title_text, body_text=body_text, extra_text=extra_text)
    if clean == "应用/卫星轨道衰减":
        haystack = _support_haystack(title_text=title_text, body_text=body_text, extra_text=extra_text)
        return not haystack or _has_any(haystack, SATELLITE_ORBIT_DECAY_PATTERNS)
    if clean == "应用/业务化预报":
        haystack = _support_haystack(title_text=title_text, body_text=body_text, extra_text=extra_text)
        if _has_any(haystack, OPERATIONAL_FORECAST_NEGATION_PATTERNS):
            return False
        return not haystack or _has_any(haystack, OPERATIONAL_FORECAST_PATTERNS)
    if clean == "对象/日地耦合" or clean.startswith("对象/日地耦合/"):
        return should_keep_sun_to_earth_coupling_tag(title_text=title_text, body_text=body_text, extra_text=extra_text)
    if clean == "对象/太阳风":
        return should_keep_solar_wind_tag(title_text=title_text, body_text=body_text)
    if clean == "对象/太阳风/高速流":
        return should_keep_high_speed_flow_tag(title_text=title_text, body_text=body_text)
    if clean.startswith("对象/其他行星/"):
        return should_keep_other_planet_tag(clean, title_text=title_text, body_text=body_text)
    haystack = _support_haystack(title_text=title_text, body_text=body_text, extra_text=extra_text)
    if not haystack:
        return True

    if clean == "对象/热层/密度":
        return should_keep_thermosphere_density_tag(title_text=title_text, body_text=body_text, extra_text=extra_text)

    if clean == "对象/重力波":
        return should_keep_gravity_wave_tag(title_text=title_text, body_text=body_text)

    if clean.startswith("对象/热层/风场"):
        if _has_any(haystack, THERMOSPHERE_WIND_NEGATION_PATTERNS):
            return False
        return _has_any(haystack, THERMOSPHERE_WIND_POSITIVE_PATTERNS)

    if clean == "对象/电离层/TEC":
        return _has_any(haystack, IONOSPHERE_TEC_POSITIVE_PATTERNS) and _has_any(haystack, IONOSPHERE_CONTEXT_PATTERNS)

    if clean == "对象/电离层/电子密度":
        return _has_any(haystack, IONOSPHERE_ELECTRON_DENSITY_POSITIVE_PATTERNS) and _has_any(haystack, IONOSPHERE_CONTEXT_PATTERNS)

    if clean == "对象/极区/电子密度":
        return _has_any(haystack, IONOSPHERE_ELECTRON_DENSITY_POSITIVE_PATTERNS) and _has_any(haystack, POLAR_CONTEXT_PATTERNS)

    storm_patterns = {"事件/亚暴": SUBSTORM_PATTERNS, "事件/磁暴/急始": SUDDEN_COMMENCEMENT_PATTERNS}
    if clean in storm_patterns:
        return _has_any(haystack, storm_patterns[clean])

    if clean == "事件/磁暴" or clean.startswith("事件/磁暴/"):
        return should_keep_geomagnetic_storm_tag(title_text=title_text, body_text=body_text, extra_text=extra_text)

    if clean == "事件/地震":
        return should_keep_earthquake_tag(title_text=title_text, body_text=body_text, extra_text=extra_text)

    if clean == "指数/EUV":
        return should_keep_euv_tag(title_text=title_text, body_text=body_text)

    if clean == "指数/Dst":
        return should_keep_dst_index_tag(title_text=title_text, body_text=body_text, extra_text=extra_text)

    if clean == "指数/Kp":
        return should_keep_kp_index_tag(title_text=title_text, body_text=body_text, extra_text=extra_text)

    if clean == "仪器/FPI":
        return should_keep_fpi_tag(title_text=title_text, body_text=body_text)

    if clean == "仪器/ICON":
        return should_keep_icon_tag(title_text=title_text, body_text=body_text)

    return True


def prune_unsupported_formal_tags(
    tags: list[str],
    *,
    title_text: str = "",
    body_text: str = "",
    extra_text: str = "",
    context: str = "",
) -> list[str]:
    haystack = _support_haystack(title_text=title_text, body_text=body_text, extra_text=extra_text)
    primary_body_text = _primary_deep_read_body_text(body_text) if _is_deep_read_tag_context(context) else body_text
    kept: list[str] = []
    for tag in tags:
        clean = clean_tag_text(tag)
        if context not in ("", "llm_analysis") and clean == "仪器/CHAMP" and not _has_any(haystack, (r"(?<![a-z0-9])CHAMP(?![a-z0-9])",)):
            continue
        if _is_deep_read_tag_context(context) and clean == "对象/热层/密度":
            if not should_keep_thermosphere_density_tag(title_text=title_text, body_text=primary_body_text, extra_text=""):
                continue
        if _is_deep_read_tag_context(context) and clean.startswith("对象/热层/风场"):
            if not should_keep_thermosphere_wind_tag(title_text=title_text, body_text=primary_body_text, extra_text=""):
                continue
        if _is_deep_read_tag_context(context) and clean == "仪器/ICON":
            if not _has_any(_support_haystack(title_text=title_text, body_text=body_text, extra_text=extra_text), ICON_DATA_EVIDENCE_PATTERNS):
                continue
        if _is_deep_read_tag_context(context) and clean in MISSION_DATA_EVIDENCE_PATTERNS:
            if not should_keep_mission_data_tag(clean, title_text=title_text, body_text=body_text, extra_text=extra_text):
                continue
        if clean == "对象/太阳风/高速流":
            if should_keep_formal_tag(clean, title_text=title_text, body_text=body_text, extra_text=extra_text):
                kept.append(clean)
            elif should_keep_formal_tag("对象/太阳风", title_text=title_text, body_text=body_text, extra_text=extra_text):
                kept.append("对象/太阳风")
            continue
        if should_keep_formal_tag(clean, title_text=title_text, body_text=body_text, extra_text=extra_text):
            kept.append(clean)
    deduped: list[str] = []
    for tag in kept:
        if tag not in deduped:
            deduped.append(tag)
    return deduped


def _primary_deep_read_body_text(body_text: str) -> str:
    text = str(body_text or "")
    return re.split(
        r"(?m)^###\s*(?:局限性|可复现性|与已有工作的关系|和我已有工作的关系|后续问题|需要人工复核)"
        r"|^##\s*总结"
        r"|^- 和我已有工作的关系：",
        text,
        maxsplit=1,
    )[0]


def _strip_tag_lines(text: str) -> str:
    lines: list[str] = []
    for raw_line in str(text or "").splitlines():
        stripped = raw_line.strip()
        if stripped.startswith(("- 标签：", "- 标签:")) or (stripped.startswith(("- [DOI]", "- [PDF]")) and "#" in stripped):
            continue
        lines.append(raw_line)
    return "\n".join(lines)


def _extract_output_line_tags(line: str) -> list[str]:
    return _managed_tags(line)


def _output_review_evidence(project: Path, path: Path, text: str) -> tuple[str, str]:
    try:
        path.relative_to(article_summaries_root(project))
        body = extract_summary_body(text)
        if body.lstrip().startswith(("标签：", "标签:")):
            body = ""
        body = body or _strip_tag_lines(text)
        supplement = extract_numbered_line(text, "- 「补充信息」")
        return body, supplement
    except Exception:
        return _strip_tag_lines(text), ""


def review_generated_tags(
    tags: list[str],
    *,
    root: Path | None = None,
    title_text: str = "",
    body_text: str = "",
    extra_text: str = "",
    max_tags: int | None = None,
    context: str = "",
    record_candidates: bool = False,
    doi: str = "",
) -> list[str]:
    supplied_source = bool(title_text or body_text)
    title_text, body_text, extra_text = map(tag_evidence_text, (title_text, body_text, extra_text))
    project = root or project_root()
    agent = load_tag_review_agent(project)
    if context not in ("", "llm_analysis"):
        if supplied_source and not (title_text.strip() or body_text.strip()):
            return [tag for tag in dict.fromkeys(tags) if tag in agent.formal_labels and tag.startswith("信息来源/")]
        tags = title_evidence_tags(tags, title_text, body_text, _RULES["TITLE_EVIDENCE"], agent.formal_labels)
    reviewed = agent.review_tags(
        tags,
        title_text=title_text,
        body_text=body_text,
        extra_text=extra_text,
        max_tags=max_tags,
        context=context,
        record_candidates=record_candidates,
        doi=doi,
    )
    return prune_unsupported_formal_tags(
        reviewed,
        title_text=title_text,
        body_text=body_text,
        extra_text=extra_text,
        context=context,
    )


def reconcile_auto_output_tags_with_review(root: Path | None = None) -> OutputTagRewriteResult:
    project = root or project_root()
    return _reconcile_output_tags_with_review(
        project,
        (
            (article_summaries_root(project), "output_review"),
            (deep_reads_root(project), "deep_read_output_review"),
        ),
    )


def reconcile_all_auto_output_tags_with_review(root: Path | None = None) -> OutputTagRewriteResult:
    project = root or project_root()
    return _reconcile_output_tags_with_review(
        project,
        (
            (article_summaries_root(project), "output_review"),
            (deep_reads_root(project), "deep_read_output_review"),
            (reports_root(project), "report_output_review"),
        ),
    )


def reconcile_deep_read_output_tags_with_review(root: Path | None = None) -> OutputTagRewriteResult:
    project = root or project_root()
    return _reconcile_output_tags_with_review(
        project,
        ((deep_reads_root(project), "deep_read_output_rewrite"),),
    )


def _review_tag_rows(project, path, text, context, *, record=False):
    title = note_evidence_title(path, text)
    body, extra = _output_review_evidence(project, path, text)
    if context.startswith("deep_read_output"):
        # Background discussion, comparison work and future uses do not prove actual use.
        sections = re.findall(r"(?ms)^### (?:一句话总述|如何做|关键结果|最终结论)\s*\n(.*?)(?=^#{2,3} |\Z)", text)
        if sections:
            body = "\n".join(sections)
    report = context == "report_output_review"
    for index, current, prefix, ending in managed_tag_rows(text):
        if report:
            from .report_tags import report_tag_evidence
            title, body, extra = report_tag_evidence(project, text, index)
        reviewed = review_generated_tags(
            current, root=project, title_text=title, body_text=body, extra_text=extra,
            max_tags=max(len(current), 14), context=context, record_candidates=record and not report,
            doi=extract_summary_doi(prefix),
        )
        yield index, current, reviewed, prefix, ending


def review_note_header(project, path, text, *, deep=False, source=""):
    """Use the same evidence for final publication and subsequent library audits."""
    context = "deep_read_output_review" if deep else "output_review"
    lines = text.splitlines(keepends=True)
    for index, current, reviewed, prefix, ending in _review_tag_rows(project, path, text, context):
        # An instrument supported by direct source observations may have been
        # omitted from the synopsis. Future-work mentions alone cannot justify it.
        for tag in current:
            if tag.startswith("仪器/") and tag not in reviewed:
                term = re.escape(tag.split("/")[-1])
                if re.search(rf"\b{term}\s+(?:data|observations|measurements)\b", tag_evidence_text(source), re.I) and not re.search(term, _strip_tag_lines(text), re.I):
                    reviewed.append(tag)
        if set(current) != set(reviewed):
            lines[index] = f"{prefix} {build_tag_line(reviewed)}".rstrip() + ending
        break
    return "".join(lines)


def _reconcile_output_tags_with_review(
    project: Path,
    bases: tuple[tuple[Path, str], ...],
) -> OutputTagRewriteResult:
    formal = formal_tag_labels(project)
    modified_entries: list[OutputTagRewriteEntry] = []
    remaining_nonformal_counts: dict[str, int] = {}
    scanned_files = 0
    writes = {}
    for base, review_context in bases:
        if not base.exists():
            continue
        for path in sorted(base.rglob("*.md")):
            if path.name.startswith("."):
                continue
            scanned_files += 1
            old = snapshot(path)
            text = old.decode()
            lines = text.splitlines(keepends=True)
            changes = []
            for index, current, reviewed, prefix, ending in _review_tag_rows(project, path, text, review_context, record=True):
                if reviewed == current:
                    continue
                lines[index] = f"{prefix} {build_tag_line(reviewed)}".rstrip() + ending
                changes.extend((tag, tuple(reviewed)) for tag in current if tag not in reviewed)
            updated_text = "".join(lines)
            changed = text != updated_text
            if changed:
                writes[path] = old, updated_text.encode()
            final_tags = _managed_tags(updated_text)
            remaining_nonformal = tuple(tag for tag in final_tags if tag not in formal)
            if changed:
                modified_entries.append(
                    OutputTagRewriteEntry(
                        path=path,
                        changes=_dedupe_change_pairs(changes),
                        remaining_nonformal=remaining_nonformal,
                    )
                )
            for tag in remaining_nonformal:
                remaining_nonformal_counts[tag] = int(remaining_nonformal_counts.get(tag, 0) or 0) + 1
    if writes:
        publish(project, writes)
    refresh_pending_tag_files(project)
    return OutputTagRewriteResult(
        scanned_files=scanned_files,
        modified_entries=modified_entries,
        remaining_nonformal_counts=dict(sorted(remaining_nonformal_counts.items(), key=lambda item: (-item[1], item[0]))),
    )


def run_tag_output_review(root: Path | None = None) -> TagReviewAuditReport:
    project = root or project_root()
    return _run_tag_output_review_for_bases(
        project,
        (
            (article_summaries_root(project), "output_review"),
            (deep_reads_root(project), "deep_read_output_review"),
            (reports_root(project), "report_output_review"),
        ),
    )


def run_deep_read_tag_output_review(root: Path | None = None) -> TagReviewAuditReport:
    project = root or project_root()
    return _run_tag_output_review_for_bases(
        project,
        ((deep_reads_root(project), "deep_read_output_review"),),
    )


def _run_tag_output_review_for_bases(
    project: Path,
    bases: tuple[tuple[Path, str], ...],
) -> TagReviewAuditReport:
    issues: list[TagReviewAuditIssue] = []
    scanned_files = 0
    for base, review_context in bases:
        if not base.exists():
            continue
        for path in sorted(base.rglob("*.md")):
            if path.name.startswith("."):
                continue
            scanned_files += 1
            text = path.read_text(encoding="utf-8")
            for _, current_tags, reviewed_tags, _, _ in _review_tag_rows(project, path, text, review_context):
                if tuple(reviewed_tags) != tuple(current_tags) and set(reviewed_tags) != set(current_tags):
                    issues.append(
                        TagReviewAuditIssue(
                            path=path,
                            current_tags=tuple(current_tags),
                            reviewed_tags=tuple(reviewed_tags),
                        )
                    )
    return TagReviewAuditReport(passed=not issues, scanned_files=scanned_files, issues=issues)


def render_tag_output_review_summary(report: TagReviewAuditReport) -> str:
    lines = [
        "Tag output review summary:",
        f"- scanned_files={report.scanned_files}",
        f"- issues={len(report.issues)}",
        f"- overall={'ok' if report.passed else 'failed'}",
    ]
    if not report.issues:
        lines.append("- violations: none")
        return "\n".join(lines)
    lines.append("- violations:")
    for issue in report.issues[:10]:
        lines.append(
            "  - "
            + f"{issue.path}: current={list(issue.current_tags)} -> reviewed={list(issue.reviewed_tags)}"
        )
    if len(report.issues) > 10:
        lines.append(f"  - ... 另外还有 {len(report.issues) - 10} 个文件")
    return "\n".join(lines)


def _dedupe_change_pairs(changes: list[tuple[str, tuple[str, ...]]]) -> list[tuple[str, tuple[str, ...]]]:
    deduped: list[tuple[str, tuple[str, ...]]] = []
    seen: set[tuple[str, tuple[str, ...]]] = set()
    for change in changes:
        if change not in seen:
            seen.add(change)
            deduped.append(change)
    return deduped
