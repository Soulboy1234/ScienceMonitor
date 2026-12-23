"""Compare one normalized evaluation artifact, keeping baseline creation opt-in."""
import difflib
from pathlib import Path


def compare_fixture(fixture_path: Path, actual_path: Path, diff_path: Path, text: str,
                    *, update: bool) -> dict:
    actual_path.write_text(text, encoding="utf-8")
    paths = dict(fixture_path=fixture_path, actual_path=actual_path)
    expected = fixture_path.read_text(encoding="utf-8") if not update and fixture_path.exists() else None
    if update:
        fixture_path.parent.mkdir(parents=True, exist_ok=True)
        fixture_path.write_text(text, encoding="utf-8")
        result = dict(passed=True, updated=True, message="updated fixture")
    elif expected is None:
        result = dict(passed=False, updated=False, message="missing fixture")
    else:
        if expected != text:
            diff = difflib.unified_diff(
                expected.splitlines(keepends=True), text.splitlines(keepends=True),
                fromfile=str(fixture_path), tofile=str(actual_path),
            )
            diff_path.write_text("".join(diff), encoding="utf-8")
            return dict(**paths, diff_path=diff_path, passed=False, updated=False,
                        message="output drift detected")
        result = dict(passed=True, updated=False, message="matched fixture")
    if diff_path.exists():
        diff_path.unlink()
    return dict(**paths, diff_path=None, **result)
