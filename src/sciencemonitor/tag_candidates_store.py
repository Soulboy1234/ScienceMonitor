"""Local candidate observations. Never copy source text to the shared vocabulary."""
from __future__ import annotations

import hashlib
import json
import re
import sqlite3
from contextlib import closing
from pathlib import Path

from .config import data_root

_SCHEMA = """
CREATE TABLE IF NOT EXISTS observations(
    tag TEXT NOT NULL, paper_id TEXT NOT NULL, context TEXT NOT NULL, doi TEXT NOT NULL,
    title TEXT NOT NULL, evidence TEXT NOT NULL, matched INTEGER NOT NULL,
    first_seen TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, last_seen TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    reviewed INTEGER NOT NULL DEFAULT 0, PRIMARY KEY(tag, paper_id, context)
)
"""


def _path(root: Path) -> Path:
    return data_root(root) / "tag_candidates.sqlite3"


def _excerpt(tag: str, source: str) -> tuple[str, bool]:
    leaf = tag.rsplit("/", 1)[-1]
    pattern = re.escape(leaf)
    if leaf.isascii():
        pattern = r"(?<![a-z0-9])" + pattern + r"(?![a-z0-9])"
    hit = re.search(pattern, source, re.I)
    if hit:
        return source[max(0, hit.start() - 100):hit.end() + 100], True
    # A translated concept may be absent from the English source. Preserve
    # local context for verification without representing it as a match.
    return source[:200], False


def record_candidates(root: Path, tags: list[str], *, doi: str, title: str, source: str, context: str) -> None:
    if not tags:
        return
    path = _path(root)
    path.parent.mkdir(exist_ok=True, parents=True)
    doi = re.sub(r"^(?:https?://(?:dx\.)?doi\.org/|doi:\s*)", "", str(doi or "").strip().casefold())
    paper_id = doi or "title:" + hashlib.sha256((title or source).casefold().encode()).hexdigest()
    source = (title + "\n" + source).strip()
    with closing(sqlite3.connect(path, timeout=10)) as conn, conn:
        conn.execute(_SCHEMA)
        conn.executemany("""
            INSERT INTO observations(tag,paper_id,context,doi,title,evidence,matched) VALUES(?,?,?,?,?,?,?)
            ON CONFLICT(tag,paper_id,context) DO UPDATE SET title=excluded.title, evidence=excluded.evidence,
                matched=excluded.matched, last_seen=CURRENT_TIMESTAMP
            WHERE NOT reviewed AND (title != excluded.title OR evidence != excluded.evidence)
                AND matched <= excluded.matched
            """, [(tag, paper_id, context, doi, title, *_excerpt(tag, source)) for tag in set(tags)])


def candidate_evidence(root: Path, tag: str = "") -> list[dict]:
    path = _path(root)
    if not path.is_file():
        return []
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as conn:
        conn.row_factory = sqlite3.Row
        return [dict(row) for row in conn.execute("""
            SELECT * FROM observations WHERE NOT reviewed AND (?='' OR tag=?)
            ORDER BY tag, paper_id, context
            """, (tag, tag))]


def review_candidates(root: Path, tags: set[str]) -> None:
    path = _path(root)
    if tags and path.is_file():
        with closing(sqlite3.connect(path)) as conn, conn:
            conn.executemany("UPDATE observations SET reviewed=1 WHERE tag=?", [(tag,) for tag in tags])


def candidate_counts(root: Path) -> dict[str, dict]:
    """Count papers once across workflows. Retrying a paper never inflates its frequency."""
    result = {}
    if not _path(root).is_file():
        return result
    with closing(sqlite3.connect(_path(root).resolve().as_uri() + "?mode=ro", uri=True)) as conn:
        for tag, count, first, last in conn.execute("""
            SELECT tag, COUNT(DISTINCT paper_id), MIN(first_seen), MAX(last_seen)
            FROM observations WHERE NOT reviewed GROUP BY tag
            """):
            result[tag] = dict(count=count, first_seen=first, last_seen=last, contexts={})
        for tag, context, count in conn.execute("""
            SELECT tag, context, COUNT(*) FROM observations WHERE NOT reviewed GROUP BY tag,context
            """):
            result[tag]['contexts'][context] = count
    return result


def export_evidence(root: Path) -> Path:
    path = data_root(root) / "tag_candidate_evidence.json"
    rows = candidate_evidence(root)
    path.parent.mkdir(exist_ok=True, parents=True)
    text = json.dumps(rows, ensure_ascii=False, indent=2) + "\n"
    if not path.exists() or path.read_text(encoding="utf-8") != text:
        path.write_text(text, encoding="utf-8")
    return path
