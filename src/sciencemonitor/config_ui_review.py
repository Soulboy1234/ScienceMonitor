from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path
from types import SimpleNamespace

from .config import project_root
from .config_ui_page import render_page, _load_asset


@dataclass(frozen=True)
class ConfigUIReviewIssue:
    category: str
    message: str


@dataclass(frozen=True)
class ConfigUIReviewReport:
    passed: bool
    issues: list[ConfigUIReviewIssue]


def evaluate_ui_check(page, name, args=None):
    script = _load_asset("config_ui_checks.js")
    return page.evaluate(f"arg => {script}.{name}(arg)", args)


def _sample_rendered_html(project: Path) -> str:
    data = json.loads(_load_asset("config_ui_review.json"))["sample"]
    data["manual_requests"] = [SimpleNamespace(**item) for item in data["manual_requests"]]
    state = data["ui_state"]
    state["maintenance_status"]["path"] = str(project / "log/maintenance/latest.md")
    for key in ("latest_report", "latest_deep_read", "latest_article_summary", "latest_manual_result"):
        state[key] = str(project / "README.md")
    start_day = date(2026, 3, 14)
    chart_days = []
    for offset in range(30):
        current = start_day + timedelta(days=offset)
        token_count = 0
        if current.isoformat() == "2026-04-09":
            token_count = 463894
        elif current.isoformat() == "2026-04-10":
            token_count = 438700
        chart_days.append(
            {
                "date": current.isoformat(),
                "label": f"{current.month}月{current.day}日",
                "short_label": f"{current.month}/{current.day}",
                "show_label": offset in {0, 29},
                "total_tokens": token_count,
                "runs": 1 if token_count else 0,
                "providers": {"codex_local": {"tokens": token_count, "label": "Codex 本地", "color": "#d9482b"}},
            }
        )
    state["token_usage_chart"]["days"] = chart_days
    return render_page(project=project, **data)


def run_config_ui_review(root: Path | None = None) -> ConfigUIReviewReport:
    project = root or project_root()
    assets = project / "src/sciencemonitor/ui_assets"
    html = _sample_rendered_html(project)
    js = (assets / "config_ui.js").read_text(encoding="utf-8")
    css = (assets / "config_ui.css").read_text(encoding="utf-8")
    checks = json.loads(_load_asset("config_ui_review.json"))["checks"]
    issues = []
    for category, content, expected, message in (
        ("missing_fragment", html, True, "缺少 UI 关键片段"),
        ("forbidden_fragment", html, False, "UI 出现了不应暴露的片段"),
        ("missing_css_fragment", css, True, "缺少 UI 布局关键 CSS"),
        ("missing_js_fragment", js, True, "缺少 UI 交互关键 JS"),
        ("forbidden_js_fragment", js, False, "不应存在会导致自动刷新的 JS"),
    ):
        for fragment in checks[category]:
            if (fragment in content) != expected:
                issues.append(ConfigUIReviewIssue(category, f"{message}：{fragment}"))
    return ConfigUIReviewReport(passed=not issues, issues=issues)


def render_config_ui_review_summary(report: ConfigUIReviewReport) -> str:
    lines = [
        "Config UI review summary:",
        f"- issues={len(report.issues)}",
        f"- overall={'ok' if report.passed else 'failed'}",
    ]
    if report.issues:
        lines.append("- violations:")
        for item in report.issues:
            lines.append(f"  - {item.category}: {item.message}")
    else:
        lines.append("- violations: none")
    return "\n".join(lines)
