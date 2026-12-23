from __future__ import annotations

import argparse
import sys
from types import SimpleNamespace

from .cli_support import build_parser, dispatch_command
from .config import collect_project_config_sync_drift, project_root, load_runtime_config, sync_configs_from_project_markdown
from .pipeline import ScienceMonitor


# These entry points only use monitor.root. Inspect the actual working tree
# before any config synchronization or construction of Storage/AnalysisEngine.
CHECKS = {"doctor", "harness-audit", "harness-check", "entropy-check", "golden-eval",
          "maintenance-check", "real-eval"}


def parse_args() -> argparse.Namespace:
    if set(sys.argv[1:]) & {"--help", "-h", "--version"} or (len(sys.argv) > 1 and sys.argv[1] in CHECKS):
        return build_parser({}).parse_args()
    sync_configs_from_project_markdown()
    runtime = load_runtime_config()
    defaults = runtime.get("cli_defaults", {})
    parser = build_parser(defaults)
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    monitor = None
    try:
        if args.command in CHECKS:
            root = project_root()
            if args.command == "real-eval" or getattr(args, "include_real_eval", False):
                if collect_project_config_sync_drift(root):
                    raise ValueError("真实评测前请核对配置同步差异。可运行 doctor --consistency-only。")
            return dispatch_command(args, SimpleNamespace(root=root))
        monitor = ScienceMonitor()
        return dispatch_command(args, monitor)
    except (RuntimeError, ValueError) as exc:
        print(str(exc))
        return 2
    finally:
        if monitor is not None:
            monitor.close()
