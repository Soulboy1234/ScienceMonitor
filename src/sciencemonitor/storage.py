from __future__ import annotations

import json
import sqlite3
from datetime import date
from pathlib import Path

from .models import Paper
from .utils import canonical_doi


CREATE_PAPERS_SQL = """
CREATE TABLE IF NOT EXISTS papers (
    fingerprint TEXT PRIMARY KEY,
    source_id TEXT NOT NULL,
    source_name TEXT NOT NULL,
    journal_title TEXT NOT NULL,
    title TEXT NOT NULL,
    abstract TEXT NOT NULL,
    published_date TEXT NOT NULL,
    doi TEXT NOT NULL,
    url TEXT NOT NULL,
    authors TEXT NOT NULL,
    topics TEXT NOT NULL,
    topic_labels TEXT NOT NULL,
    relevance_score REAL NOT NULL,
    tier TEXT NOT NULL,
    mode TEXT NOT NULL,
    raw_container_title TEXT NOT NULL,
    fetched_at TEXT NOT NULL,
    notes TEXT NOT NULL
)
"""

CREATE_REPORTS_SQL = """
CREATE TABLE IF NOT EXISTS reports (
    report_date TEXT PRIMARY KEY,
    path TEXT NOT NULL,
    markdown TEXT NOT NULL,
    stats_json TEXT NOT NULL,
    created_at TEXT NOT NULL
)
"""


class Storage:
    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(str(self.db_path))
        self.conn.create_function("canonical_doi", 1, canonical_doi, deterministic=True)
        self.conn.row_factory = sqlite3.Row
        self._initialize()

    def close(self) -> None:
        self.conn.close()

    def _initialize(self) -> None:
        with self.conn:
            self.conn.execute(CREATE_PAPERS_SQL)
            self.conn.execute(CREATE_REPORTS_SQL)
            self.conn.execute("CREATE TABLE IF NOT EXISTS paper_conflicts (fingerprint TEXT, incoming TEXT, PRIMARY KEY(fingerprint,incoming))")
            self.conn.execute("CREATE TABLE IF NOT EXISTS paper_history (identity TEXT, snapshot TEXT, saved_at TEXT DEFAULT CURRENT_TIMESTAMP)")

    def upsert_papers(self, papers: list[Paper]) -> int:
        if not papers:
            return 0
        columns = [r[1] for r in self.conn.execute('PRAGMA table_info(papers)')]
        accepted = 0
        with self.conn:
            if not self.conn.in_transaction:
                self.conn.execute("BEGIN IMMEDIATE")
            for paper in papers:
                current = dict(zip(columns, paper.as_db_tuple(), strict=True))
                identity = current["doi"] = canonical_doi(paper.doi)
                if identity:
                    previous = self.get_paper_by_doi(identity)
                else:
                    previous = self.conn.execute(
                        "SELECT * FROM papers WHERE doi='' AND lower(title)=lower(?) AND authors=? "
                        "AND substr(published_date,1,4)=? AND authors<>'' ORDER BY fetched_at DESC LIMIT 1",
                        (paper.title, current['authors'], str(paper.published_date.year))).fetchone()
                    if not previous and current['authors']:
                        from hashlib import sha256
                        current['fingerprint'] = sha256((paper.fingerprint+current['authors']).encode()).hexdigest()
                collision = self.conn.execute("SELECT * FROM papers WHERE fingerprint=?", (current['fingerprint'],)).fetchone()
                if not previous and collision:
                    if (identity != canonical_doi(collision["doi"]) or current["authors"] != collision["authors"]
                            or current["title"] != collision["title"] or current["published_date"] != collision["published_date"]):
                        self.conn.execute("INSERT OR IGNORE INTO paper_conflicts VALUES(?,?)",
                                          (current["fingerprint"], json.dumps(current,ensure_ascii=False)))
                        continue
                    previous = collision
                if previous:
                    current['fingerprint'] = previous['fingerprint']
                    for key in ('abstract', 'authors', 'url'):
                        current[key] = current[key] or previous[key]
                    if any(previous[k] != current[k] for k in columns if k != 'fetched_at'):
                        self.conn.execute("INSERT INTO paper_history(identity,snapshot) VALUES(?,?)",
                                          (identity or current['fingerprint'],json.dumps(dict(previous),ensure_ascii=False)))
                self.conn.execute("INSERT OR REPLACE INTO papers VALUES (" + ",".join("?" for _ in columns) + ")",
                                  tuple(current.values()))
                accepted += 1
        return accepted

    def get_papers_for_date(self, report_date: date) -> list[sqlite3.Row]:
        return sorted(self.get_recent_papers(report_date, report_date),
                      key=lambda row: (-row["relevance_score"], row["source_name"], row["title"]))

    def get_recent_papers(self, start_date: date, end_date: date) -> list[sqlite3.Row]:
        sql = """
        SELECT *
        FROM papers
        WHERE published_date BETWEEN ? AND ? AND rowid IN (
           SELECT rowid FROM (SELECT rowid, row_number() OVER (
             PARTITION BY coalesce(nullif(canonical_doi(doi),''), fingerprint)
             ORDER BY fetched_at DESC, published_date DESC, rowid DESC) AS pos FROM papers) WHERE pos=1)
        ORDER BY published_date DESC, relevance_score DESC
        """
        return list(self.conn.execute(sql, (start_date.isoformat(), end_date.isoformat())))

    def get_paper_by_doi(self, doi: str) -> sqlite3.Row | None:
        sql = """
        SELECT *
        FROM papers
        WHERE canonical_doi(doi) = canonical_doi(?)
        ORDER BY fetched_at DESC, published_date DESC, rowid DESC
        LIMIT 1
        """
        return self.conn.execute(sql, (doi,)).fetchone()

    def search_paper_by_title(self, title: str) -> sqlite3.Row | None:
        sql = """
        SELECT *
        FROM papers
        WHERE lower(title) = lower(?)
        ORDER BY published_date DESC, relevance_score DESC
        LIMIT 1
        """
        row = self.conn.execute(sql, (title,)).fetchone()
        if row:
            return row
        sql_like = """
        SELECT *
        FROM papers
        WHERE lower(title) LIKE lower(?)
        ORDER BY published_date DESC, relevance_score DESC
        LIMIT 1
        """
        return self.conn.execute(sql_like, (f"%{title}%",)).fetchone()

    def save_report(self, report_date: date, path: Path, markdown: str, stats: dict, created_at: str) -> None:
        sql = """
        INSERT INTO reports (report_date, path, markdown, stats_json, created_at)
        VALUES (?, ?, ?, ?, ?)
        ON CONFLICT(report_date) DO UPDATE SET
            path = excluded.path,
            markdown = excluded.markdown,
            stats_json = excluded.stats_json,
            created_at = excluded.created_at
        """
        with self.conn:
            self.conn.execute(
                sql,
                (
                    report_date.isoformat(),
                    str(path),
                    markdown,
                    json.dumps(stats, ensure_ascii=False, sort_keys=True),
                    created_at,
                ),
            )
