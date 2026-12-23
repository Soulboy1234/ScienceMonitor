from __future__ import annotations

from dataclasses import dataclass
import re

from .models import Paper, SourceConfig, TopicProfile
from .utils import normalize_text
from .tag_evidence import tag_evidence_text
from .monitor_scope import ScopeDecision, monitor_scope_decision

AUXILIARY_TOPIC_IDS = {"methods_models"}
NON_SPACE_NOISE_KEYWORDS = (
    "quasar|ultraluminous x-ray source|x-ray source|black hole|neutron star|supernova|"
    "galaxy|galaxies|agn|active galactic nucleus|stellar|star formation|exoplanet|"
    "cosmology|accretion disk|spark discharge|metamaterial"
).split("|")


def outside_monitor_scope(title: str, abstract: str = "") -> bool:
    return monitor_scope_decision(title, abstract).decision == "exclude"


@dataclass
class ClassificationResult:
    topics: list[str]
    topic_labels: list[str]
    relevance_score: float
    matched_keywords: list[str]
    has_domain_anchor: bool
    has_strong_domain_anchor: bool
    has_noise_conflict: bool
    out_of_scope: bool = False
    scope: ScopeDecision | None = None


class TopicClassifier:
    def __init__(self, topics: list[TopicProfile]) -> None:
        self.topics = topics

    def classify(self, paper: Paper, source: SourceConfig) -> ClassificationResult:
        haystack = normalize_text(tag_evidence_text("\n".join([paper.title, paper.abstract])))
        matched_topics: list[str] = []
        topic_labels: list[str] = []
        matched_keywords: list[str] = []
        score = 0.0
        scope = monitor_scope_decision(paper.title, paper.abstract)
        has_domain_anchor = scope.decision == "include"
        has_strong_domain_anchor = scope.decision == "include"
        has_noise_conflict = self._has_noise_conflict(haystack)

        for topic in self.topics:
            topic_hits = [keyword for keyword in topic.keywords if self._keyword_matches(haystack, keyword)]
            if topic_hits:
                matched_topics.append(topic.id)
                topic_labels.append(topic.label)
                matched_keywords.extend(topic_hits[:3])
                score += 2.0 + min(2.0, 0.35 * len(topic_hits))

        primary_topics = self._primary_topics(matched_topics)

        score += self._source_score_bonus(source)
        score += min(len(paper.authors), 6) * 0.03
        if paper.abstract:
            score += min(len(paper.abstract) / 400.0, 1.0)

        if source.mode == "full" and not matched_topics:
            score += 1.0
        elif source.mode == "topic_filter" and (not primary_topics or not has_domain_anchor or not has_strong_domain_anchor):
            score -= 2.5
        elif source.mode == "watchlist" and (not primary_topics or not has_domain_anchor or not has_strong_domain_anchor):
            score -= 4.0
        if source.mode in {"topic_filter", "watchlist"} and has_noise_conflict and not has_strong_domain_anchor:
            score -= 5.0

        return ClassificationResult(
            topics=matched_topics,
            topic_labels=topic_labels,
            relevance_score=round(score, 3),
            matched_keywords=matched_keywords,
            has_domain_anchor=has_domain_anchor,
            has_strong_domain_anchor=has_strong_domain_anchor,
            has_noise_conflict=has_noise_conflict,
            out_of_scope=scope.decision == "exclude",
            scope=scope,
        )

    def should_keep(self, result: ClassificationResult, source: SourceConfig) -> bool:
        if result.out_of_scope or (result.scope and result.scope.decision != "include"):
            return False
        primary_topics = self._primary_topics(result.topics)
        if source.mode == "full":
            return True
        eligible = bool(primary_topics) and result.has_domain_anchor and result.has_strong_domain_anchor
        if source.mode == "topic_filter":
            return eligible
        return source.mode == "watchlist" and eligible and not result.has_noise_conflict and result.relevance_score >= 3.0

    def _source_score_bonus(self, source: SourceConfig) -> float:
        return {"core": 1.5, "related": 0.75, "watchlist": 0.25}.get(source.tier, 0.0)

    def _keyword_matches(self, haystack: str, keyword: str) -> bool:
        normalized = normalize_text(keyword)
        if normalized == "imf" and re.search(r"initial mass function|international monetary fund", haystack):
            return False
        if normalized == "tec" and re.search(r"thermoelectric cooler|thermal expansion coefficient", haystack):
            return False
        if not normalized:
            return False
        if re.search(r"[\u4e00-\u9fff]", normalized):
            return normalized in haystack
        # All Latin terms, including short acronyms, require word boundaries.
        parts = [re.escape(part) for part in re.split(r"[\s‐‑–-]+", normalized) if part]
        phrase = r"[\s‐‑–-]+".join(parts)
        return bool(parts) and re.search(rf"(?<![a-z0-9]){phrase}(?![a-z0-9])", haystack) is not None

    def _primary_topics(self, topic_ids: list[str]) -> list[str]:
        return [topic_id for topic_id in topic_ids if topic_id not in AUXILIARY_TOPIC_IDS]

    def _has_noise_conflict(self, haystack: str) -> bool:
        return any(self._keyword_matches(haystack, keyword) for keyword in NON_SPACE_NOISE_KEYWORDS)
