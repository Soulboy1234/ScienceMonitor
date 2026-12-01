from __future__ import annotations

import json
import re
from pathlib import Path

PROJECT_CONFIG_JSON_BLOCK_RE = re.compile(r"(?ms)^## Sync: (config/[^\n]+)\n```json\n(.*?)\n```")

def find_project_config_json_blocks(text: str) -> list[tuple[str, str]]:
    return PROJECT_CONFIG_JSON_BLOCK_RE.findall(text)


def parse_project_config_json_blocks(text: str, *, sync_targets: tuple[str, ...]) -> dict[str, dict]:
    payloads: dict[str, dict] = {}
    for relative_path, block in find_project_config_json_blocks(text):
        if relative_path not in sync_targets:
            continue
        payloads[relative_path] = json.loads(block)
    return payloads


def _build_research_preferences_section(research_preferences: dict) -> list[str]:
    return [
        "## Sync: config/research_preferences.json",
        "",
        "这里是研究偏好的日常编辑入口。程序启动时会把下面内容同步到 `config/research_preferences.json`，不需要直接改 JSON。",
        "",
        "### 当前研究重心",
        *[f"- {item}" for item in research_preferences.get("research_focus", [])],
        "",
        "### 特别提醒策略",
        *[f"- {item}" for item in research_preferences.get("priority_alerts", [])],
        "",
        "### 高优先级文章信号",
        *[f"- {item}" for item in research_preferences.get("priority_article_signals", [])],
        "",
        "### 监测范围",
        f"- 监测：{research_preferences.get('monitoring_scope', {}).get('monitoring_domain', 'space_physics')}",
        f"- 单篇总结：{research_preferences.get('monitoring_scope', {}).get('article_summary_domain', 'space_physics')}",
        f"- 周报：{research_preferences.get('monitoring_scope', {}).get('report_domain', 'space_physics')}",
        "",
        "### 深度解读范围",
        f"- 主领域：{research_preferences.get('deep_read_scope', {}).get('primary_domain', 'space_physics')}",
        f"- 允许相关学科：{'是' if research_preferences.get('deep_read_scope', {}).get('allow_related_disciplines', True) else '否'}",
        f"- 优先相关学科：{', '.join(research_preferences.get('deep_read_scope', {}).get('preferred_related_disciplines', [])) or '无'}",
        "",
    ]


def build_project_config_markdown(*, project: Path, runtime: dict, analysis: dict, paths: dict, research_preferences: dict) -> str:
    template = Path(__file__).resolve().parents[2] / "config/templates/project_config_template.md"
    values = {name+"_json":json.dumps(value,ensure_ascii=False,indent=2) for name,value in
              (("runtime",runtime),("analysis",analysis),("paths",paths))}
    values["research_preferences_block"] = "\n".join(_build_research_preferences_section(research_preferences)).rstrip()
    text = template.read_text()
    return re.sub(r"\{\{([a-z_]+)\}\}", lambda match:values[match.group(1)], text).rstrip()+"\n"
