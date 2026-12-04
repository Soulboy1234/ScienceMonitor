#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import re
from pathlib import Path


ANALYSIS_BLOCK_RE = re.compile(
    r"(?ms)(^## Sync: config/analysis\.json\n```json\n)(.*?)(\n```)",
)


def configure_install(project_root: Path, model: str) -> None:
    analysis_path = project_root / "config" / "analysis.json"
    project_config_path = project_root / "PROJECT_CONFIG.md"

    analysis = json.loads(analysis_path.read_text(encoding="utf-8"))
    if not isinstance(analysis, dict):
        raise ValueError("config/analysis.json must contain a JSON object")
    ollama = analysis.setdefault("ollama_api", {})
    if not isinstance(ollama, dict):
        raise ValueError("config/analysis.json ollama_api must be a JSON object")
    analysis["provider"] = "ollama_api"
    ollama["model"] = model
    normalized = json.dumps(analysis, ensure_ascii=False, indent=2)
    analysis_path.write_text(normalized + "\n", encoding="utf-8")

    markdown = project_config_path.read_text(encoding="utf-8")
    updated, count = ANALYSIS_BLOCK_RE.subn(
        lambda match: match.group(1) + normalized + match.group(3),
        markdown,
        count=1,
    )
    if count != 1:
        raise ValueError("PROJECT_CONFIG.md is missing the config/analysis.json sync block")
    project_config_path.write_text(updated, encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description="Configure a packaged ScienceMonitor installation.")
    parser.add_argument("--project-root", required=True, type=Path)
    parser.add_argument("--model", required=True)
    args = parser.parse_args()
    configure_install(args.project_root.resolve(), args.model)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
