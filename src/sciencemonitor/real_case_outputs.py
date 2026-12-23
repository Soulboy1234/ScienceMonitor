from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path

from .fixture_comparison import compare_fixture


@dataclass(frozen=True)
class RealCaseFixtureCheckResult:
    case_id: str
    artifact_name: str
    fixture_path: Path
    actual_path: Path
    passed: bool
    updated: bool
    diff_path: Path | None
    message: str


def required_artifacts(report=False, deep=False):
    return ("summary", "status") + (("report",) if report else ()) + (("deep_read",) if deep else ())


def real_complete(results, checks, artifacts, *, update=False):
    expected = {(item.case_id, name) for item in results for name in artifacts}
    return (bool(results) and all(r.passed for r in results)
            and len(checks) == len(expected) == len(results) * len(artifacts)
            and {(c.case_id, c.artifact_name) for c in checks} == expected
            and all(c.passed and c.updated == update for c in checks))


def compare_real_case_fixtures(
    results: list["RealCaseEvalResult"],
    *,
    fixture_root: Path,
    log_root: Path,
    update: bool = False,
    include_report: bool = False,
    include_deep_read: bool = False,
) -> list[RealCaseFixtureCheckResult]:
    checks = []
    specs = {}
    for r in results:
        if not re.fullmatch(r"[\w-]+", r.case_id) or r.case_id in specs:
            raise ValueError("真实案例编号无效或重复。")
        specs[r.case_id] = _build_real_case_artifact_specs(r) if r.passed else {}
    required = required_artifacts(include_report, include_deep_read)
    if update and any(getattr(r, "science_status", None) != "quotes_located" for r in results):
        raise ValueError("科学状态未核实或待复核，禁止更新真实案例基线。")
    if update and (not specs or any(set(items) != set(required) for items in specs.values())):
        raise ValueError("产物不完整或范围不符，无法更新真实案例基线。")
    for result in results:
        key = result.case_id
        case_root = log_root / key / "fixture_compare"
        actual, diffs = case_root / "actual", case_root / "diffs"
        actual.mkdir(parents=True, exist_ok=True)
        diffs.mkdir(parents=True, exist_ok=True)
        for name in required:
            filename = name + (".json" if name == "status" else ".md")
            fixture = fixture_root / key / filename
            if name not in specs[key]:
                checks.append(RealCaseFixtureCheckResult(key, name, fixture, actual / filename,
                              False, False, None, "missing output" if result.passed else "case failed"))
                continue
            text = specs[key][name]
            comparison = compare_fixture(fixture, actual / filename, diffs / f"{name}.diff", text, update=update)
            checks.append(RealCaseFixtureCheckResult(key, name, **comparison))
    return checks


def render_real_case_eval_summary(results: list["RealCaseEvalResult"]) -> str:
    lines = [
        "Real case eval summary:",
        f"- cases={len(results)}",
        f"- passed={sum(1 for item in results if item.passed)}",
        f"- failed={sum(1 for item in results if not item.passed)}",
    ]
    for item in results:
        status = "ok" if item.passed else "failed"
        abstract_flag = "failed" if not item.passed else ("abstract-only" if item.abstract_only else "full-text")
        lines.append(f"- {item.case_id}: {status} source={item.source_kind} mode={abstract_flag} science={item.science_status}")
        for field in ("summary", "report", "deep_read", "deep_read_pdf", "metadata"):
            path = getattr(item, field + "_path")
            if path:
                lines.append(f"  {field}={path}")
        lines.append(f"  note={item.message}")
    return "\n".join(lines)


def render_real_case_fixture_summary(
    results: list["RealCaseEvalResult"],
    checks: list[RealCaseFixtureCheckResult],
) -> str:
    lines = [render_real_case_eval_summary(results), "", "Real case fixture summary:"]
    lines.append(f"- artifacts={len(checks)}")
    lines.append(f"- passed={sum(1 for item in checks if item.passed)}")
    lines.append(f"- updated={sum(1 for item in checks if item.updated)}")
    lines.append(f"- failed={sum(1 for item in checks if not item.passed)}")
    for item in checks:
        status = "updated" if item.updated else ("ok" if item.passed else "drift")
        lines.append(f"- {item.case_id}/{item.artifact_name}: {status}")
        lines.append(f"  fixture={item.fixture_path}")
        lines.append(f"  actual={item.actual_path}")
        lines.append(f"  note={item.message}")
        if item.diff_path:
            lines.append(f"  diff={item.diff_path}")
    return "\n".join(lines)


def _build_real_case_artifact_specs(result: "RealCaseEvalResult") -> dict[str, str]:
    specs = {}
    for key in ("summary", "report", "deep_read"):
        path = getattr(result, key + "_path")
        if path and path.is_file():
            text = _normalize_eval_markdown(path.read_text(encoding="utf-8"))
            if text.strip():
                specs[key] = text
    if not result.metadata_path or not result.metadata_path.is_file():
        return specs
    record = json.loads(result.metadata_path.read_text(encoding="utf-8"))
    expected = dict(case_id=result.case_id, summary_source_kind=result.source_kind,
                    abstract_only=result.abstract_only, report_generated=bool(result.report_path),
                    deep_read_generated=bool(result.deep_read_path))
    if not isinstance(record, dict) or any(type(record.get(k)) is not type(v) or record[k] != v
                                           for k, v in expected.items()):
        return specs
    if record.get("science_status", "unknown") != getattr(result, "science_status", "unknown"):
        return specs
    expected["deep_read_source_kind"] = record.get("deep_read_source_kind", "")
    specs["status"] = json.dumps(expected, ensure_ascii=False, indent=2) + "\n"
    return specs


def _normalize_eval_markdown(text: str) -> str:
    normalized = text.replace("\r\n", "\n").replace("\r", "\n")
    normalized = re.sub(r"记录时间戳:\s*.+", "记录时间戳: <TIMESTAMP>", normalized)
    normalized = re.sub(r"- 生成时间：.+", "- 生成时间：<TIMESTAMP>", normalized)
    normalized = re.sub(r"\n{3,}", "\n\n", normalized).strip()
    return normalized + "\n"
