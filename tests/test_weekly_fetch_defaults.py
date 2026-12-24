"""The limit applies to raw results, before scope filtering."""
from inspect import signature
import json
from pathlib import Path

from sciencemonitor.cli_support import build_parser
from sciencemonitor.config_ui_page_sections import render_weekly_report_view
from sciencemonitor.pipeline import ScienceMonitor

ROOT = Path(__file__).resolve().parents[1]


def test_fetch_defaults_across_interfaces(monkeypatch):
    monkeypatch.setattr("sciencemonitor.wiley_tdm.configured", lambda: False)
    assert signature(ScienceMonitor.run_daily).parameters["max_per_source"].default == 100
    for file in (None, "runtime.json", "defaults/runtime.json"):
        runtime = json.loads((ROOT / "config" / file).read_text()) if file else {}
        defaults = runtime.get("cli_defaults", {})
        parser = build_parser(defaults)
        for name in ("update", "daily"):
            if file:
                assert defaults[name + "_max_per_source"] == 100
            assert parser.parse_args([name]).max_per_source == 100
            assert parser.parse_args([name, "--max-per-source", "19"]).max_per_source == 19
        html = render_weekly_report_view(ROOT, runtime, {}, {})
        assert 'name="report_max_per_source_run" value="100"' in html
