"""Per-request durable storage for ResourceFlow approval entries."""

import hashlib
import json
from contextlib import closing
from pathlib import Path
import sqlite3
import threading


class IncrementalClaimStore:
    """Migrate a legacy mapping once, then persist only changed request IDs."""

    def __init__(self, path, legacy=None):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._initialize(legacy or {})
        with closing(self._connect()) as db, db:
            self._known = {
                row["request_id"]: row["digest"]
                for row in db.execute("SELECT request_id,digest FROM claims")
            }
        self.path.chmod(0o600)

    @staticmethod
    def _encode(value):
        return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"),
                          allow_nan=False)

    @staticmethod
    def _digest(payload):
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()

    def _connect(self):
        db = sqlite3.connect(self.path, timeout=30)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA busy_timeout=30000")
        db.execute("PRAGMA journal_mode=WAL")
        return db

    @classmethod
    def is_migrated(cls, path):
        path = Path(path)
        if not path.is_file():
            return False
        with closing(sqlite3.connect(path, timeout=30)) as db, db:
            row = db.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='meta'"
            ).fetchone()
            return bool(row and db.execute(
                "SELECT 1 FROM meta WHERE key='migration_complete'"
            ).fetchone())

    def _initialize(self, legacy):
        with self._lock, closing(self._connect()) as db, db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS meta (
                    key TEXT PRIMARY KEY, value TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS claims (
                    request_id TEXT PRIMARY KEY, value TEXT NOT NULL, digest TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS legacy_backup (
                    request_id TEXT PRIMARY KEY, value TEXT NOT NULL, digest TEXT NOT NULL);
            """)
            db.execute("BEGIN IMMEDIATE")
            migrated = db.execute(
                "SELECT value FROM meta WHERE key='migration_complete'"
            ).fetchone()
            if migrated:
                return

            rows = []
            for request_id, value in legacy.items():
                key = str(request_id)
                payload = self._encode(value)
                rows.append((key, payload, self._digest(payload)))

            db.executemany(
                "INSERT INTO claims(request_id,value,digest) VALUES(?,?,?)", rows,
            )
            db.executemany(
                "INSERT INTO legacy_backup(request_id,value,digest) VALUES(?,?,?)", rows,
            )
            count, checksum = self._verify_table(db, "claims")
            backup_count, backup_checksum = self._verify_table(db, "legacy_backup")
            expected = self._verify_rows(rows)
            if (count, checksum) != expected or (backup_count, backup_checksum) != expected:
                raise RuntimeError("claim migration verification failed")
            db.execute("INSERT INTO meta(key,value) VALUES('migration_complete',?)",
                       (f"{count}:{checksum}",))

    @staticmethod
    def _verify_rows(rows):
        checksum = hashlib.sha256()
        for request_id, _payload, digest in sorted(rows):
            checksum.update(request_id.encode("utf-8"))
            checksum.update(b"\0")
            checksum.update(digest.encode("ascii"))
            checksum.update(b"\n")
        return len(rows), checksum.hexdigest()

    @staticmethod
    def _verify_table(db, table):
        checksum = hashlib.sha256()
        rows = db.execute(f"SELECT request_id,value,digest FROM {table} ORDER BY request_id")
        count = 0
        for row in rows:
            if hashlib.sha256(row["value"].encode("utf-8")).hexdigest() != row["digest"]:
                raise RuntimeError(f"claim digest mismatch in {table}: {row['request_id']}")
            checksum.update(row["request_id"].encode("utf-8"))
            checksum.update(b"\0")
            checksum.update(row["digest"].encode("ascii"))
            checksum.update(b"\n")
            count += 1
        return count, checksum.hexdigest()

    def load(self):
        with self._lock, closing(self._connect()) as db, db:
            rows = db.execute("SELECT request_id,value FROM claims ORDER BY request_id")
            return {row["request_id"]: json.loads(row["value"]) for row in rows}

    def save(self, entries, delete_ids=()):
        """Upsert changed entries; deletion must be explicitly requested by ID."""
        rows = []
        for request_id, value in entries.items():
            key = str(request_id)
            payload = self._encode(value)
            rows.append((key, payload, self._digest(payload)))
        deletions = {str(request_id) for request_id in delete_ids}
        with self._lock:
            updates = [row for row in rows if self._known.get(row[0]) != row[2]]
            if not updates and not deletions:
                return {"changed": 0, "deleted": 0}
            with closing(self._connect()) as db, db:
                db.execute("BEGIN IMMEDIATE")
                current = {}
                for row in updates:
                    found = db.execute(
                        "SELECT digest FROM claims WHERE request_id=?", (row[0],)
                    ).fetchone()
                    current[row[0]] = found["digest"] if found else None
                applicable = [
                    row for row in updates
                    if current[row[0]] == self._known.get(row[0])
                ]
                db.executemany(
                    "INSERT INTO claims(request_id,value,digest) VALUES(?,?,?) "
                    "ON CONFLICT(request_id) DO UPDATE SET value=excluded.value,digest=excluded.digest",
                    applicable,
                )
                removed = []
                for key in deletions:
                    found = db.execute(
                        "SELECT digest FROM claims WHERE request_id=?", (key,)
                    ).fetchone()
                    if found and found["digest"] == self._known.get(key):
                        db.execute("DELETE FROM claims WHERE request_id=?", (key,))
                        removed.append(key)
            for key, _payload, digest in applicable:
                self._known[key] = digest
            for key in removed:
                self._known.pop(key, None)
            return {"changed": len(applicable), "deleted": len(removed)}

    def export_for_rollback(self):
        """Return current records in the legacy mapping shape for explicit rollback."""
        return self.load()

    def backup_to(self, destination):
        """Create a consistent SQLite snapshot, including committed WAL contents."""
        destination = Path(destination)
        destination.parent.mkdir(parents=True, exist_ok=True)
        if destination.resolve() == self.path.resolve():
            raise ValueError("backup destination must differ from the claim database")
        with self._lock, closing(self._connect()) as source, source:
            with closing(sqlite3.connect(destination)) as target:
                source.backup(target)
        destination.chmod(0o600)
        return destination

    def verify(self):
        with self._lock, closing(self._connect()) as db, db:
            current = self._verify_table(db, "claims")
            backup = self._verify_table(db, "legacy_backup")
            marker = db.execute(
                "SELECT value FROM meta WHERE key='migration_complete'"
            ).fetchone()
            return {
                "claims": current[0], "claims_digest": current[1],
                "backup": backup[0], "backup_digest": backup[1],
                "migration_marker": marker["value"] if marker else None,
            }
