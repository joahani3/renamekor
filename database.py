"""SQLite database for anonymization run history."""
import sqlite3
import json
from datetime import datetime
from pathlib import Path

# [보안] 이 DB에는 원문 개인정보가 평문으로 저장된다. 위치: 사용자폴더/.renamekor/history.db
# [테이블] runs(실행) · file_results(파일별 결과) · mapping(원문↔가명) · cancellations(원복한 항목)
DB_PATH = Path.home() / ".renamekor" / "history.db"


def get_connection():
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


# [주의] 열을 추가해도 기존 DB에는 반영되지 않는다(IF NOT EXISTS). ALTER TABLE 처리가 필요하다.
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


# 실행 시작 기록. 돌려주는 값은 실행번호.
def create_run(input_folder: str, output_folder: str, options: dict) -> int:
    with get_connection() as conn:
        cur = conn.execute(
            "INSERT INTO runs (started_at, input_folder, output_folder, options, status) VALUES (?,?,?,?,?)",
            (datetime.now().isoformat(), input_folder, output_folder, json.dumps(options, ensure_ascii=False), 'running')
        )
        return cur.lastrowid


# 실행 완료 기록
def finish_run(run_id: int, total_files: int, processed_files: int, total_replacements: int):
    with get_connection() as conn:
        conn.execute(
            "UPDATE runs SET finished_at=?, total_files=?, processed_files=?, total_replacements=?, status=? WHERE id=?",
            (datetime.now().isoformat(), total_files, processed_files, total_replacements, 'done', run_id)
        )


# replacements 는 JSON 글자열로 저장한다.
def save_file_result(run_id: int, filename: str, file_path: str, status: str,
                     error_msg: str = None, replacements: list = None):
    with get_connection() as conn:
        conn.execute(
            "INSERT INTO file_results (run_id, filename, file_path, status, error_msg, replacements) VALUES (?,?,?,?,?,?)",
            (run_id, filename, file_path, status, error_msg,
             json.dumps(replacements or [], ensure_ascii=False))
        )


# 같은 실행의 같은 원문은 한 번만 저장
def save_mapping(run_id: int, entity_type: str, original: str, anonymized: str):
    with get_connection() as conn:
        conn.execute(
            "INSERT OR IGNORE INTO mapping (run_id, entity_type, original, anonymized) VALUES (?,?,?,?)",
            (run_id, entity_type, original, anonymized)
        )


# 최근 실행부터
def get_runs(limit: int = 50):
    with get_connection() as conn:
        return conn.execute(
            "SELECT * FROM runs ORDER BY id DESC LIMIT ?", (limit,)
        ).fetchall()


# (실행, 파일목록, 대응표)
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


# 해당 실행의 원복 목록을 통째로 바꿔 쓴다.
def set_cancellations(run_id: int, pairs: set):
    with get_connection() as conn:
        conn.execute("DELETE FROM cancellations WHERE run_id=?", (run_id,))
        conn.executemany(
            "INSERT OR IGNORE INTO cancellations (run_id, file_path, original) VALUES (?,?,?)",
            [(run_id, p, o) for p, o in pairs],
        )
