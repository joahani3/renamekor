"""SQLite database for anonymization run history."""
import sqlite3
import json
from datetime import datetime
from pathlib import Path

DB_PATH = Path.home() / ".renamekor" / "history.db"


def get_connection():
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    with get_connection() as conn:
        conn.executescript("""
            CREATE TABLE IF NOT EXISTS runs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                started_at TEXT NOT NULL,
                finished_at TEXT,
                input_folder TEXT NOT NULL,
                output_folder TEXT NOT NULL,
                total_files INTEGER DEFAULT 0,
                processed_files INTEGER DEFAULT 0,
                total_replacements INTEGER DEFAULT 0,
                options TEXT,
                status TEXT DEFAULT 'running'
            );

            CREATE TABLE IF NOT EXISTS file_results (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                run_id INTEGER NOT NULL REFERENCES runs(id),
                filename TEXT NOT NULL,
                file_path TEXT NOT NULL,
                status TEXT NOT NULL,
                error_msg TEXT,
                replacements TEXT
            );

            CREATE TABLE IF NOT EXISTS mapping (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                run_id INTEGER NOT NULL REFERENCES runs(id),
                entity_type TEXT NOT NULL,
                original TEXT NOT NULL,
                anonymized TEXT NOT NULL,
                UNIQUE(run_id, original)
            );

            CREATE TABLE IF NOT EXISTS cancellations (
                run_id INTEGER NOT NULL REFERENCES runs(id),
                file_path TEXT NOT NULL,
                original TEXT NOT NULL,
                UNIQUE(run_id, file_path, original)
            );
        """)


def create_run(input_folder: str, output_folder: str, options: dict) -> int:
    with get_connection() as conn:
        cur = conn.execute(
            "INSERT INTO runs (started_at, input_folder, output_folder, options, status) VALUES (?,?,?,?,?)",
            (datetime.now().isoformat(), input_folder, output_folder, json.dumps(options, ensure_ascii=False), 'running')
        )
        return cur.lastrowid


def finish_run(run_id: int, total_files: int, processed_files: int, total_replacements: int):
    with get_connection() as conn:
        conn.execute(
            "UPDATE runs SET finished_at=?, total_files=?, processed_files=?, total_replacements=?, status=? WHERE id=?",
            (datetime.now().isoformat(), total_files, processed_files, total_replacements, 'done', run_id)
        )


def save_file_result(run_id: int, filename: str, file_path: str, status: str,
                     error_msg: str = None, replacements: list = None):
    with get_connection() as conn:
        conn.execute(
            "INSERT INTO file_results (run_id, filename, file_path, status, error_msg, replacements) VALUES (?,?,?,?,?,?)",
            (run_id, filename, file_path, status, error_msg,
             json.dumps(replacements or [], ensure_ascii=False))
        )


def save_mapping(run_id: int, entity_type: str, original: str, anonymized: str):
    with get_connection() as conn:
        conn.execute(
            "INSERT OR IGNORE INTO mapping (run_id, entity_type, original, anonymized) VALUES (?,?,?,?)",
            (run_id, entity_type, original, anonymized)
        )


def get_runs(limit: int = 50):
    with get_connection() as conn:
        return conn.execute(
            "SELECT * FROM runs ORDER BY id DESC LIMIT ?", (limit,)
        ).fetchall()


def get_run_detail(run_id: int):
    with get_connection() as conn:
        run = conn.execute("SELECT * FROM runs WHERE id=?", (run_id,)).fetchone()
        files = conn.execute(
            "SELECT * FROM file_results WHERE run_id=? ORDER BY id", (run_id,)
        ).fetchall()
        mapping = conn.execute(
            "SELECT * FROM mapping WHERE run_id=? ORDER BY entity_type, anonymized", (run_id,)
        ).fetchall()
        return run, files, mapping


def get_cancellations(run_id: int) -> set:
    """원복(치환 취소)된 (파일 상대경로, 원문) 쌍."""
    with get_connection() as conn:
        rows = conn.execute(
            "SELECT file_path, original FROM cancellations WHERE run_id=?", (run_id,)
        ).fetchall()
        return {(r['file_path'], r['original']) for r in rows}


def set_cancellations(run_id: int, pairs: set):
    with get_connection() as conn:
        conn.execute("DELETE FROM cancellations WHERE run_id=?", (run_id,))
        conn.executemany(
            "INSERT OR IGNORE INTO cancellations (run_id, file_path, original) VALUES (?,?,?)",
            [(run_id, p, o) for p, o in pairs],
        )
