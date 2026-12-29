"""Durable storage for site candidates waiting for ResourceFlow evaluation."""

from contextlib import closing
import json
from pathlib import Path
import sqlite3
import threading
import time


def normalize_candidate(value, model):
    if isinstance(value, model):
        return value
    if isinstance(value, dict):
        payload = value
    else:
        dump = getattr(value, "model_dump", None)
        if callable(dump):
            try:
                payload = dump(mode="python")
            except TypeError:
                payload = dump()
        else:
            dump = getattr(value, "dict", None)
            if callable(dump):
                payload = dump()
            else:
                fields = getattr(model, "model_fields", None) or getattr(model, "__fields__", {})
                payload = {
                    name: getattr(value, name)
                    for name in fields
                    if hasattr(value, name)
                }
                if not payload:
                    try:
                        payload = vars(value)
                    except TypeError:
                        return None
    if not isinstance(payload, dict):
        return None
    try:
        validator = getattr(model, "model_validate", None)
        if callable(validator):
            return validator(payload)
        return model(**payload)
    except Exception:
        return None


class BrushCandidateStore:
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        with closing(self._connect()) as db, db:
            db.execute("""
                CREATE TABLE IF NOT EXISTS brush_candidates (
                    task_id TEXT NOT NULL,
                    candidate_key TEXT NOT NULL,
                    payload TEXT NOT NULL,
                    discovered_at REAL NOT NULL,
                    updated_at REAL NOT NULL,
                    PRIMARY KEY (task_id, candidate_key)
                )
            """)
            db.execute("""
                CREATE INDEX IF NOT EXISTS idx_brush_candidates_task_age
                ON brush_candidates(task_id, discovered_at)
            """)
            db.execute("""
                CREATE TABLE IF NOT EXISTS brush_rss_state (
                    site_key TEXT PRIMARY KEY,
                    state TEXT NOT NULL,
                    updated_at REAL NOT NULL
                )
            """)
        self.path.chmod(0o600)

    def _connect(self):
        db = sqlite3.connect(self.path, timeout=30)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA busy_timeout=30000")
        db.execute("PRAGMA journal_mode=WAL")
        return db

    @staticmethod
    def encode(value):
        return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)

    def upsert(self, task_id, rows, max_rows=4096):
        if not rows:
            return 0
        now = time.time()
        values = [
            (str(task_id), str(key), self.encode(payload), float(discovered_at or now), now)
            for key, payload, discovered_at in rows
        ]
        with self._lock, closing(self._connect()) as db, db:
            db.executemany("""
                INSERT INTO brush_candidates(task_id,candidate_key,payload,discovered_at,updated_at)
                VALUES(?,?,?,?,?)
                ON CONFLICT(task_id,candidate_key) DO UPDATE SET
                    payload=excluded.payload,
                    updated_at=excluded.updated_at
            """, values)
            keys = [
                row["candidate_key"]
                for row in db.execute("""
                    SELECT candidate_key FROM brush_candidates
                    WHERE task_id=? ORDER BY discovered_at,candidate_key
                """, (str(task_id),))
            ]
            overflow = max(0, len(keys) - max_rows)
            if overflow:
                keep_count = max_rows // 2
                keep = set(keys[:keep_count] + keys[-(max_rows - keep_count):])
                db.executemany(
                    "DELETE FROM brush_candidates WHERE task_id=? AND candidate_key=?",
                    [(str(task_id), key) for key in keys if key not in keep],
                )
            else:
                overflow = 0
        return overflow

    def load(self, task_id):
        with self._lock, closing(self._connect()) as db:
            rows = db.execute("""
                SELECT candidate_key,payload,discovered_at
                FROM brush_candidates WHERE task_id=?
                ORDER BY discovered_at,candidate_key
            """, (str(task_id),)).fetchall()
        return [
            (row["candidate_key"], json.loads(row["payload"]), float(row["discovered_at"]))
            for row in rows
        ]

    def count(self, task_id):
        with self._lock, closing(self._connect()) as db:
            row = db.execute(
                "SELECT COUNT(*) AS count FROM brush_candidates WHERE task_id=?",
                (str(task_id),),
            ).fetchone()
        return int(row["count"])

    def retain(self, task_id, rows):
        """Keep only deferred candidates while preserving their first discovery time."""
        now = time.time()
        values = [
            (str(task_id), str(key), self.encode(payload), float(discovered_at or now), now)
            for key, payload, discovered_at in rows
        ]
        with self._lock, closing(self._connect()) as db, db:
            db.execute("DELETE FROM brush_candidates WHERE task_id=?", (str(task_id),))
            if values:
                db.executemany("""
                    INSERT INTO brush_candidates(task_id,candidate_key,payload,discovered_at,updated_at)
                    VALUES(?,?,?,?,?)
                """, values)

    def clear_task(self, task_id):
        with self._lock, closing(self._connect()) as db, db:
            db.execute("DELETE FROM brush_candidates WHERE task_id=?", (str(task_id),))

    def load_rss_state(self, site_key):
        with self._lock, closing(self._connect()) as db:
            row = db.execute(
                "SELECT state FROM brush_rss_state WHERE site_key=?",
                (str(site_key),),
            ).fetchone()
        if not row:
            return {}
        try:
            value = json.loads(row["state"])
        except (TypeError, ValueError):
            return {}
        return value if isinstance(value, dict) else {}

    def save_rss_state(self, site_key, state):
        payload = self.encode(state if isinstance(state, dict) else {})
        now = time.time()
        with self._lock, closing(self._connect()) as db, db:
            db.execute("""
                INSERT INTO brush_rss_state(site_key,state,updated_at)
                VALUES(?,?,?)
                ON CONFLICT(site_key) DO UPDATE SET
                    state=excluded.state,
                    updated_at=excluded.updated_at
            """, (str(site_key), payload, now))
