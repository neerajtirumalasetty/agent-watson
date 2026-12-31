import json
import sqlite3
from pathlib import Path

DB_PATH = Path(__file__).resolve().parent.parent / "data" / "reports.db"


def _connect() -> sqlite3.Connection:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS reports (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            created_at TEXT NOT NULL DEFAULT (datetime('now')),
            question TEXT NOT NULL,
            scope TEXT,
            synthesis_source TEXT,
            num_sources INTEGER,
            report_json TEXT NOT NULL
        )
        """
    )
    return conn


def save_report(question: str, scope: str | None, report: dict) -> dict:
    conn = _connect()
    try:
        cursor = conn.execute(
            "INSERT INTO reports (question, scope, synthesis_source, num_sources, report_json) VALUES (?, ?, ?, ?, ?)",
            (
                question,
                scope,
                report.get("synthesis_source"),
                len(report.get("sources", [])),
                json.dumps(report, ensure_ascii=False),
            ),
        )
        conn.commit()
        return get_report(cursor.lastrowid)
    finally:
        conn.close()


def get_report(report_id: int) -> dict | None:
    conn = _connect()
    try:
        row = conn.execute("SELECT * FROM reports WHERE id = ?", (report_id,)).fetchone()
        if row is None:
            return None
        report = json.loads(row["report_json"])
        report["id"] = row["id"]
        report["created_at"] = row["created_at"]
        return report
    finally:
        conn.close()


def list_reports(limit: int = 50) -> list[dict]:
    conn = _connect()
    try:
        rows = conn.execute(
            "SELECT id, created_at, question, scope, synthesis_source, num_sources FROM reports ORDER BY id DESC LIMIT ?",
            (limit,),
        ).fetchall()
        return [dict(row) for row in rows]
    finally:
        conn.close()