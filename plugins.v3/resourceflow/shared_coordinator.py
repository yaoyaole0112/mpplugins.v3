"""Single-authority, durable resource arbitration. No downloader or public HTTP listener."""

import json
import math
import os
from contextlib import contextmanager
from pathlib import Path
import re
import sqlite3
import threading
import time
import uuid

from app.sdk.logging import logger

from .channel_dedup import normalize_specs, specs_match
from .record_search import (
    CATEGORY_FILTER_VERSION, aggregate_shared_records, localized_record_titles,
    matches_media_category, matches_media_type, matches_owner, matches_record, matches_shared_status,
    matches_site_name, media_categories, record_owners,
    record_display_title, record_page,
)
from .shared_cache import (
    HIGH_RESOLUTION_PACK_WAIT, HIGH_RESOLUTION_WAIT,
    RECORD_COLUMNS, SYNC_BATCH, SYNC_MAX_PARTS, SYNC_VERSION, display_record, filter_records,
    find_resource_conflict, same_media_file, same_resource, _identity_query_keys,
)
from .shared_history import (
    AUTHORITY_VERSION, HISTORY_RETENTION_DAYS, SITE_METADATA_VERSION, site_label,
)
from .shared_protocol import (
    MAX_PARTS, SharedError, canonical, decode, digest, encode, parse_part, policy,
)
from .priority_rules import evaluate_context as evaluate_priority_context

RPC_RETENTION_SECONDS = 7 * 24 * 60 * 60
RPC_CLEANUP_INTERVAL = 60
RPC_CLEANUP_BATCH = 500
STALE_TERMINAL_RELEASE_ERROR = "不能回退已完成或已释放的占位"
HISTORY_DISPLAY_DAYS = 5
HISTORY_CLEANUP_BATCH = 500
PRIORITY_REFRESH_INTERVAL = 15
PRIORITY_RECHECK_LIMIT = 20
PRIORITY_RECHECK_SECONDS = 0.5
PRIORITY_RELATED_LIMIT = 200

_DATABASE_INIT_LOCKS_GUARD = threading.Lock()
_DATABASE_INIT_LOCKS = {}


def _database_init_lock(path):
    key = str(Path(path).resolve())
    with _DATABASE_INIT_LOCKS_GUARD:
        return _DATABASE_INIT_LOCKS.setdefault(key, threading.Lock())


class CoordinatorStore:
    def __init__(self, path, group, attributes, tolerance, rules=None,
                 identity_aliases=None, movie_identity_aliases=None, priority_groups=None,
                 priority_group_fingerprints=None, priority_modes=None, *,
                 priority_loader=None, priority_evidence_loader=None):
        with _database_init_lock(path):
            self._initialize(
                path, group, attributes, tolerance, rules, identity_aliases,
                movie_identity_aliases, priority_groups, priority_group_fingerprints,
                priority_modes, priority_loader=priority_loader,
                priority_evidence_loader=priority_evidence_loader,
            )

    def _initialize(self, path, group, attributes, tolerance, rules=None,
                    identity_aliases=None, movie_identity_aliases=None, priority_groups=None,
                    priority_group_fingerprints=None, priority_modes=None, *,
                    priority_loader=None, priority_evidence_loader=None):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.group = group
        self.policy = policy(attributes, tolerance, rules, identity_aliases, movie_identity_aliases,
                             priority_groups, priority_group_fingerprints, priority_modes)
        self._rpc_cleanup_at = 0
        self._policy_lock = threading.RLock()
        self._priority_loader = priority_loader
        self._priority_evidence_loader = priority_evidence_loader
        self._priority_snapshot = None
        self._priority_checked_at = 0
        self._priority_error = ""
        with self.connect(configure_wal=True) as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS priority_evidence (
                    claim_id TEXT PRIMARY KEY, body TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS priority_rechecks (
                    claim_id TEXT PRIMARY KEY, revision TEXT NOT NULL,
                    evidence_hash TEXT NOT NULL, result TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS rpc (
                    sender INTEGER NOT NULL, request_id TEXT NOT NULL, fingerprint TEXT NOT NULL,
                    response TEXT NOT NULL, created REAL NOT NULL,
                    PRIMARY KEY(sender, request_id));
                CREATE INDEX IF NOT EXISTS rpc_created ON rpc(created);
                CREATE TABLE IF NOT EXISTS owners (
                    instance TEXT PRIMARY KEY, sender INTEGER NOT NULL);
                CREATE TABLE IF NOT EXISTS peer_activity (
                    instance TEXT PRIMARY KEY, sender INTEGER NOT NULL, label TEXT NOT NULL DEFAULT '',
                    last_seen REAL NOT NULL, last_op TEXT NOT NULL DEFAULT '');
                CREATE TABLE IF NOT EXISTS claims (
                    id TEXT PRIMARY KEY, group_id TEXT NOT NULL, sender INTEGER NOT NULL,
                    instance TEXT NOT NULL, label TEXT NOT NULL, request_id TEXT NOT NULL,
                    file_id TEXT NOT NULL, media_type TEXT NOT NULL, tmdb_id INTEGER NOT NULL,
                    media_source TEXT NOT NULL DEFAULT 'themoviedb', media_id TEXT NOT NULL DEFAULT '',
                    season INTEGER, episodes TEXT NOT NULL, specs TEXT NOT NULL,
                    title TEXT NOT NULL, media_title TEXT NOT NULL DEFAULT '', site_name TEXT NOT NULL DEFAULT '',
                    media_category TEXT NOT NULL DEFAULT '',
                    priority_group TEXT NOT NULL DEFAULT '', priority_order INTEGER,
                    priority_fingerprint TEXT NOT NULL DEFAULT '',
                    arbitration_mode TEXT NOT NULL DEFAULT 'strict_upgrade',
                    upgrade_parent_claim TEXT NOT NULL DEFAULT '',
                    state TEXT NOT NULL, created REAL NOT NULL, updated REAL NOT NULL);
                CREATE INDEX IF NOT EXISTS claims_identity
                    ON claims(group_id, media_type, tmdb_id, season, state);
                CREATE INDEX IF NOT EXISTS claims_records_created
                    ON claims(group_id, created DESC, id);
                CREATE INDEX IF NOT EXISTS claims_records_state
                    ON claims(group_id, state, created DESC, request_id);
                CREATE INDEX IF NOT EXISTS claims_records_type
                    ON claims(group_id, media_type, created DESC, request_id);
                CREATE INDEX IF NOT EXISTS claims_records_owner_filter
                    ON claims(group_id, label, created, request_id);
                CREATE INDEX IF NOT EXISTS claims_scope
                    ON claims(group_id, media_type, season, state);
                CREATE INDEX IF NOT EXISTS claims_unbound_owner
                    ON claims(group_id, instance) WHERE sender=0;
                CREATE TABLE IF NOT EXISTS fragments (
                    sender INTEGER NOT NULL, request_id TEXT NOT NULL, part INTEGER NOT NULL,
                    total INTEGER NOT NULL, body TEXT NOT NULL, created REAL NOT NULL,
                    PRIMARY KEY(sender, request_id, part));
                CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS completion_imports (
                    group_id TEXT NOT NULL, instance TEXT NOT NULL, evidence_id TEXT NOT NULL,
                    revision TEXT NOT NULL, claim_id TEXT NOT NULL,
                    PRIMARY KEY(group_id, instance, evidence_id, revision));
                CREATE TABLE IF NOT EXISTS upgrade_commands (
                    id TEXT PRIMARY KEY, group_id TEXT NOT NULL,
                    lower_claim TEXT NOT NULL, high_claim TEXT NOT NULL,
                    lower_instance TEXT NOT NULL, lower_sender INTEGER NOT NULL,
                    high_instance TEXT NOT NULL, high_sender INTEGER NOT NULL,
                    state TEXT NOT NULL, lower_was_running INTEGER,
                    lower_ack TEXT NOT NULL DEFAULT '', high_result TEXT NOT NULL DEFAULT '',
                    error TEXT NOT NULL DEFAULT '', created REAL NOT NULL, updated REAL NOT NULL,
                    expires REAL NOT NULL);
                CREATE INDEX IF NOT EXISTS upgrade_commands_lower
                    ON upgrade_commands(group_id, lower_instance, state, updated);
                CREATE INDEX IF NOT EXISTS upgrade_commands_high
                    ON upgrade_commands(group_id, high_instance, state, updated);
            """)
            rpc_columns = {row["name"] for row in db.execute("PRAGMA table_info(rpc)")}
            if "op" not in rpc_columns:
                db.execute("ALTER TABLE rpc ADD COLUMN op TEXT NOT NULL DEFAULT ''")
            columns = {row["name"] for row in db.execute("PRAGMA table_info(claims)")}
            if "media_title" not in columns:
                db.execute("ALTER TABLE claims ADD COLUMN media_title TEXT NOT NULL DEFAULT ''")
            if "site_name" not in columns:
                db.execute("ALTER TABLE claims ADD COLUMN site_name TEXT NOT NULL DEFAULT ''")
            if "media_category" not in columns:
                db.execute("ALTER TABLE claims ADD COLUMN media_category TEXT NOT NULL DEFAULT ''")
            if "media_source" not in columns:
                db.execute("ALTER TABLE claims ADD COLUMN media_source TEXT NOT NULL DEFAULT 'themoviedb'")
            if "media_id" not in columns:
                db.execute("ALTER TABLE claims ADD COLUMN media_id TEXT NOT NULL DEFAULT ''")
            if "priority_group" not in columns:
                db.execute("ALTER TABLE claims ADD COLUMN priority_group TEXT NOT NULL DEFAULT ''")
            if "priority_order" not in columns:
                db.execute("ALTER TABLE claims ADD COLUMN priority_order INTEGER")
            if "priority_fingerprint" not in columns:
                db.execute("ALTER TABLE claims ADD COLUMN priority_fingerprint TEXT NOT NULL DEFAULT ''")
            if "arbitration_mode" not in columns:
                db.execute("ALTER TABLE claims ADD COLUMN arbitration_mode TEXT NOT NULL DEFAULT 'strict_upgrade'")
            if "upgrade_parent_claim" not in columns:
                db.execute("ALTER TABLE claims ADD COLUMN upgrade_parent_claim TEXT NOT NULL DEFAULT ''")
            db.execute("UPDATE claims SET media_id=CAST(tmdb_id AS TEXT) WHERE media_id=''")
            db.execute("CREATE INDEX IF NOT EXISTS claims_media_identity "
                       "ON claims(group_id,media_type,media_source,media_id,season,state)")
            db.execute("CREATE INDEX IF NOT EXISTS claims_records_category_filter "
                       "ON claims(group_id,media_category,created,request_id)")
            db.execute("CREATE INDEX IF NOT EXISTS claims_records_site_filter "
                       "ON claims(group_id,site_name,created,request_id)")
            db.execute("INSERT OR IGNORE INTO meta VALUES ('authority_id', ?)", (canonical(uuid.uuid4().hex),))
            db.executescript("""
                BEGIN IMMEDIATE;
                CREATE TABLE IF NOT EXISTS claim_changes (
                    seq INTEGER PRIMARY KEY AUTOINCREMENT, group_id TEXT NOT NULL, claim_id TEXT NOT NULL,
                    UNIQUE(group_id, claim_id));
                CREATE INDEX IF NOT EXISTS claim_changes_cursor ON claim_changes(group_id, seq);
                CREATE TRIGGER IF NOT EXISTS claim_changes_insert AFTER INSERT ON claims BEGIN
                    INSERT OR REPLACE INTO claim_changes(group_id,claim_id) VALUES (NEW.group_id,NEW.id);
                END;
                DROP TRIGGER IF EXISTS claim_changes_update;
                CREATE TRIGGER claim_changes_update AFTER UPDATE OF
                    id,group_id,label,title,media_title,site_name,media_category,media_type,tmdb_id,media_source,media_id,
                    season,episodes,specs,priority_group,priority_order,priority_fingerprint,
                    arbitration_mode,upgrade_parent_claim,state,created,updated,request_id,file_id ON claims BEGIN
                    INSERT OR REPLACE INTO claim_changes(group_id,claim_id)
                        SELECT OLD.group_id,OLD.id WHERE OLD.group_id!=NEW.group_id OR OLD.id!=NEW.id;
                    INSERT OR REPLACE INTO claim_changes(group_id,claim_id) VALUES (NEW.group_id,NEW.id);
                END;
                CREATE TRIGGER IF NOT EXISTS claim_changes_delete AFTER DELETE ON claims BEGIN
                    INSERT OR REPLACE INTO claim_changes(group_id,claim_id) VALUES (OLD.group_id,OLD.id);
                END;
                INSERT INTO claim_changes(group_id,claim_id)
                    SELECT claims.group_id,claims.id FROM claims WHERE NOT EXISTS (
                        SELECT 1 FROM claim_changes WHERE group_id=claims.group_id AND claim_id=claims.id);
                COMMIT;
            """)
        self.path.chmod(0o600)
        if priority_loader:
            self.refresh_priority_policy(force=True)

    def refresh_priority_policy(self, *, force=False):
        """Publish a validated MP snapshot without migrating claims or stopping the listener."""
        with self._policy_lock:
            if not self._priority_loader or not self.policy.get("priority_groups"):
                return self.policy
            now = time.monotonic()
            if force or now - self._priority_checked_at >= PRIORITY_REFRESH_INTERVAL:
                try:
                    snapshot = self._priority_loader(self.policy["priority_groups"])
                    previous = self.policy
                    updated = policy(
                        previous["attributes"], previous["size_tolerance_pct"], previous["rules"],
                        previous["identity_aliases"], previous["movie_identity_aliases"],
                        previous["priority_groups"], snapshot.fingerprints, previous["priority_modes"],
                        getattr(snapshot, "detail_fields", []),
                    )
                except Exception as error:
                    detail = str(error).replace("\n", " ")[:200]
                    self._priority_error = f"协调端优先级规则暂不可用：{type(error).__name__}：{detail}"
                else:
                    self._priority_snapshot, self.policy = snapshot, updated
                    self._priority_error = ""
                    if previous != updated:
                        names = [
                            name for name, fingerprint in snapshot.fingerprints.items()
                            if previous["priority_group_fingerprints"].get(name) != fingerprint
                        ]
                        logger.info(
                            f"协调端规则自动更新：{'、'.join(names)}；版本 {updated['revision'][:12]}；"
                            "已有下载保持运行，同集历史按需重评"
                        )
                self._priority_checked_at = now
            if self._priority_error:
                error = SharedError(self._priority_error)
                error.policy_unavailable = True
                raise error
            return self.policy

    @contextmanager
    def _policy_guard(self, timeout):
        if not self._policy_lock.acquire(timeout=timeout):
            error = sqlite3.OperationalError("coordinator policy busy")
            error.sqlite_errorcode = sqlite3.SQLITE_BUSY
            raise error
        try:
            yield
        finally:
            self._policy_lock.release()

    @contextmanager
    def connect(self, *, timeout=30, configure_wal=False):
        db = sqlite3.connect(self.path, timeout=timeout)
        db.row_factory = sqlite3.Row
        try:
            db.execute("PRAGMA busy_timeout=30000")
            if configure_wal:
                db.execute("PRAGMA journal_mode=WAL")
            db.execute("PRAGMA synchronous=FULL")
            with db:
                yield db
        finally:
            db.close()

    def meta(self, key, default=None):
        with self.connect() as db:
            row = db.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
        return json.loads(row["value"]) if row else default

    def set_meta(self, key, value):
        with self.connect() as db:
            db.execute("INSERT OR REPLACE INTO meta VALUES (?,?)", (key, canonical(value)))

    def accept_part(self, sender, text):
        request_id, index, count, body = parse_part(text)
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("DELETE FROM fragments WHERE created < ?", (time.time() - 3600,))
            rows = db.execute("SELECT * FROM fragments WHERE sender=? AND request_id=?",
                              (sender, request_id)).fetchall()
            if any(row["total"] != count or row["part"] == index and row["body"] != body for row in rows):
                raise SharedError("请求分片冲突")
            pending = db.execute("SELECT COUNT(*) FROM fragments WHERE sender=?", (sender,)).fetchone()[0]
            if pending >= MAX_PARTS * 8 and not any(row["part"] == index for row in rows):
                raise SharedError("未完成分片过多，请等待重试")
            db.execute("INSERT OR IGNORE INTO fragments VALUES (?,?,?,?,?,?)",
                       (sender, request_id, index, count, body, time.time()))
            rows = db.execute("SELECT * FROM fragments WHERE sender=? AND request_id=? ORDER BY part",
                              (sender, request_id)).fetchall()
            if len(rows) != count:
                return None
            value = decode([row["body"] for row in rows])
        response = self.handle(sender, request_id, value)
        return encode(response, request_id, response=True)

    def handle(self, sender, request_id, body, *, timeout=30):
        fingerprint = digest(body)
        with self._policy_guard(timeout), self.connect(timeout=timeout) as db:
            db.execute("BEGIN IMMEDIATE")
            self._prune_rpc(db)
            old = db.execute("SELECT * FROM rpc WHERE sender=? AND request_id=?",
                             (sender, request_id)).fetchone()
            if old:
                if old["fingerprint"] != fingerprint:
                    raise SharedError("同一请求编号不能更换申请内容")
                self._touch_peer(db, sender, body)
                cached_response = json.loads(old["response"])
                updates = body.get("updates")
                retry_stale_release = (
                    body.get("op") == "update"
                    and body.get("confirmed_absent") is True
                    and isinstance(updates, list)
                    and bool(updates)
                    and all(isinstance(item, dict) and item.get("state") == "released"
                            for item in updates)
                    and cached_response.get("ok") is False
                    and cached_response.get("error") == STALE_TERMINAL_RELEASE_ERROR
                )
                if not retry_stale_release:
                    return cached_response
                # Older coordinators cached this terminal-state rejection under the
                # client's stable action ID. Re-evaluate only confirmed release batches
                # so the now-idempotent handler can acknowledge the existing action.
                db.execute("DELETE FROM rpc WHERE sender=? AND request_id=?", (sender, request_id))
            db.execute("SAVEPOINT application")
            try:
                if body.get("op") in {"policy", "reserve", "sync_records"}:
                    self.refresh_priority_policy()
                response = self._handle(db, int(sender), request_id, body)
            except (SharedError, ValueError, TypeError, KeyError) as error:
                db.execute("ROLLBACK TO application")
                response = {"ok": False, "error": str(error) if isinstance(error, SharedError)
                            else "申请字段无效", "policy": self.policy}
                if getattr(error, "policy_changed", False):
                    response["policy_changed"] = True
                if getattr(error, "policy_unavailable", False):
                    response["policy_unavailable"] = True
            db.execute("RELEASE application")
            self._touch_peer(db, sender, body)
            db.execute("INSERT INTO rpc (sender,request_id,fingerprint,response,created,op) VALUES (?,?,?,?,?,?)",
                       (sender, request_id, fingerprint, canonical(response), time.time(), body.get("op", "")))
            return response

    @staticmethod
    def _touch_peer(db, sender, body):
        instance = str(body.get("instance", ""))
        if not re.fullmatch(r"[a-f0-9]{32}", instance):
            return
        owner = db.execute("SELECT sender FROM owners WHERE instance=?", (instance,)).fetchone()
        if not owner or owner["sender"] != sender:
            return
        label = str(body.get("label", "")).strip()[:80]
        op = str(body.get("op", "")).strip()[:40]
        db.execute(
            "INSERT INTO peer_activity(instance,sender,label,last_seen,last_op) VALUES (?,?,?,?,?) "
            "ON CONFLICT(instance) DO UPDATE SET sender=excluded.sender,label=excluded.label,"
            "last_seen=excluded.last_seen,last_op=excluded.last_op",
            (instance, sender, label, time.time(), op),
        )

    def peer_activity(self, peers):
        instances = [peer.instance_id for peer in peers]
        if not instances:
            return {}
        placeholders = ",".join("?" for _ in instances)
        with self.connect() as db:
            rows = db.execute(
                f"SELECT instance,sender,label,last_seen,last_op FROM peer_activity "
                f"WHERE instance IN ({placeholders})", instances,
            ).fetchall()
            activity = {row["instance"]: dict(row) for row in rows}
            sender_peers = {}
            for peer in peers:
                sender_peers.setdefault(peer.sender, []).append(peer)
            for sender, sender_rows in sender_peers.items():
                if len(sender_rows) != 1:
                    continue
                peer = sender_rows[0]
                if peer.instance_id in activity:
                    continue
                row = db.execute(
                    "SELECT created,op FROM rpc WHERE sender=? ORDER BY created DESC LIMIT 1",
                    (sender,),
                ).fetchone()
                if row:
                    activity[peer.instance_id] = {
                        "instance": peer.instance_id, "sender": sender,
                        "label": "", "last_seen": row["created"],
                        "last_op": row["op"] or "",
                    }
        return activity

    def _prune_rpc(self, db):
        now = time.monotonic()
        if now < self._rpc_cleanup_at:
            return
        cursor = db.execute(
            "DELETE FROM rpc WHERE rowid IN (SELECT rowid FROM rpc WHERE created<? ORDER BY created LIMIT ?)",
            (time.time() - RPC_RETENTION_SECONDS, RPC_CLEANUP_BATCH),
        )
        if cursor.rowcount:
            logger.info(f"清理过期共享审批幂等回执：{cursor.rowcount} 条（保留 {RPC_RETENTION_SECONDS // 86400} 天）")
        cutoff = time.time() - HISTORY_RETENTION_DAYS * 24 * 60 * 60
        cursor = db.execute(
            "DELETE FROM claims WHERE rowid IN ("
            "SELECT rowid FROM claims WHERE group_id=? AND state IN ('completed','released') "
            "AND updated<? ORDER BY updated LIMIT ?)",
            (self.group, cutoff, HISTORY_CLEANUP_BATCH),
        )
        if cursor.rowcount:
            db.execute(
                "DELETE FROM completion_imports WHERE group_id=? AND NOT EXISTS "
                "(SELECT 1 FROM claims WHERE claims.id=completion_imports.claim_id)",
                (self.group,),
            )
            logger.info(
                f"清理超过 {HISTORY_RETENTION_DAYS} 天的共享终态记录：{cursor.rowcount} 条"
            )
            for table in ("priority_evidence", "priority_rechecks"):
                db.execute(
                    f"DELETE FROM {table} WHERE claim_id IN (SELECT claim_id FROM {table} "
                    "WHERE NOT EXISTS (SELECT 1 FROM claims WHERE claims.id=claim_id) LIMIT ?)",
                    (HISTORY_CLEANUP_BATCH,),
                )
        self._rpc_cleanup_at = now + RPC_CLEANUP_INTERVAL

    def _handle(self, db, sender, request_id, body):
        if body.get("v") != 1 or body.get("group") != self.group:
            raise SharedError("协议版本或共享组不匹配")
        instance = str(body.get("instance", ""))
        if not re.fullmatch(r"[a-f0-9]{32}", instance):
            raise SharedError("实例标识无效")
        owner = db.execute("SELECT sender FROM owners WHERE instance=?", (instance,)).fetchone()
        if owner and owner["sender"] != sender:
            raise SharedError("实例已经绑定其他 Telegram 账号")
        db.execute("INSERT OR IGNORE INTO owners VALUES (?,?)", (instance, sender))
        db.execute("UPDATE claims SET sender=? WHERE group_id=? AND instance=? AND sender=0",
                   (sender, self.group, instance))
        op = body.get("op")
        if op == "policy":
            return {"ok": True, "policy": self.policy, "user_id": sender, **self.authority(db=db)}
        if op == "sync_records":
            return self._sync_records(db, request_id, body)
        if op == "records":
            return {"ok": True, **self.authority(db=db), "records": self.search_records(
                str(body.get("query", ""))[:200], str(body.get("status", "")),
                body.get("page", 1), min(int(body.get("page_size", 20)), 20),
                str(body.get("media_type", "")), str(body.get("owner", ""))[:80],
                str(body.get("media_category", ""))[:120], str(body.get("site_name", ""))[:80],
                body.get("grouped") is True)}
        if op == "inspect":
            return self._inspect(db, sender, instance, body)
        if op == "update":
            return self._update(db, sender, instance, body)
        if op == "import_completed":
            return self._import_completed(db, sender, instance, request_id, body)
        if op == "upgrade_commands":
            return self._upgrade_commands(db, sender, instance)
        if op == "upgrade_status":
            return self._upgrade_status(db, sender, instance, body)
        if op == "upgrade_ack":
            return self._upgrade_ack(db, sender, instance, body)
        if op == "upgrade_result":
            return self._upgrade_result(db, sender, instance, body)
        if op != "reserve":
            raise SharedError("共享规则版本不一致，请同步协调端规格设置")
        if body.get("revision") != self.policy["revision"]:
            error = SharedError("协调端规则已更新，请同步后重新申请")
            error.policy_changed = True
            raise error
        files = body.get("files")
        if not isinstance(files, list) or not 1 <= len(files) <= 500:
            raise SharedError("每批申请须包含 1 至 500 个视频文件")
        validated = [self._file(row) for row in files]
        ids = [row["id"] for row in validated]
        if len(set(ids)) != len(ids):
            raise SharedError("申请中的文件编号重复")
        if body.get("pack_policy") not in {"partial", "exclude"}:
            raise SharedError("整包处理策略无效")
        if self.policy.get("rules") and body["pack_policy"] != self.policy["rules"]["pack_policy"]:
            raise SharedError("整包处理策略与协调端不一致")
        reserve_started = time.monotonic()
        priority_seconds = 0.0
        batch_seconds = 0.0
        history_seconds = 0.0
        conflict_seconds = 0.0
        persist_seconds = 0.0
        history_queries = 0
        history_rows = 0

        def log_reserve_timing(outcome):
            elapsed = time.monotonic() - reserve_started
            if elapsed >= 0.5:
                logger.info(
                    f"共享审批 reserve 耗时：{elapsed:.2f} 秒；候选 {len(files)}，"
                    f"优先级评估 {priority_seconds:.2f} 秒，批内比较 {batch_seconds:.2f} 秒，"
                    f"历史查询/重评 {history_seconds:.2f} 秒（候选查找 {history_queries} 次，"
                    f"SQL {len(priority_rows_cache)} 次，关联记录 {history_rows} 条），"
                    f"冲突比较 {conflict_seconds:.2f} 秒，"
                    f"写入 {persist_seconds:.2f} 秒；结果 {outcome}"
                )

        site_name = site_label(body.get("site_name"))
        priority_torrent = body.get("priority_torrent")
        rejected = []
        if self.policy.get("priority_groups"):
            priority_torrent = self._priority_torrent(priority_torrent)
        priority_group_cache = {}
        if self.policy.get("priority_groups"):
            phase_started = time.monotonic()
            evaluated = []
            for item in validated:
                result = evaluate_priority_context(
                    selected_groups=self.policy["priority_groups"],
                    media_context=item.get("priority_context"),
                    torrent_fields={
                        **priority_torrent,
                        "title": item.get("priority_title") or priority_torrent["title"],
                        "size": item["specs"].get("size") or priority_torrent["size"],
                    },
                    group_cache=priority_group_cache,
                    rule_snapshot=self._priority_snapshot,
                )
                expected_fingerprint = self.policy["priority_group_fingerprints"].get(
                    (result or {}).get("group")
                )
                if not result or not result.get("matched"):
                    rejected.append({
                        "id": item["id"],
                        "reason": (result or {}).get("reason", "协调端未能评估 MoviePilot 优先级"),
                    })
                    continue
                if result.get("media_type") != item["media_type"]:
                    rejected.append({"id": item["id"], "reason": "协调端 MoviePilot 媒体类型与候选身份不一致"})
                    continue
                if (type(result.get("order")) is not int or not 1 <= result["order"] <= 100
                        or result.get("priority") != 101 - result["order"]
                        or result.get("fingerprint") != expected_fingerprint):
                    rejected.append({"id": item["id"], "reason": "协调端返回的 MoviePilot 优先级证据无效"})
                    continue
                item.update(
                    priority_group=result["group"],
                    priority_order=result["order"],
                    priority_fingerprint=result["fingerprint"],
                    priority_level=result["priority"],
                    media_category=item.get("media_category") or result.get("category", ""),
                    arbitration_mode=self.policy["priority_modes"].get(result["group"], "strict_upgrade"),
                )
                evaluated.append(item)

            priority_seconds = time.monotonic() - phase_started
            # The reserve request is an atomic candidate batch. In strict mode retain only
            # the best tier per normalized episode; parallel mode keeps one candidate per tier.
            phase_started = time.monotonic()
            selected = []
            for item in sorted(evaluated, key=lambda row: row["priority_order"], reverse=True):
                conflict = next((row for row in selected if same_media_file(
                                     item, row, overlap=True, identity_rules=self.policy,
                                 )
                                 and row.get("priority_group") == item.get("priority_group")
                                 and row.get("priority_fingerprint") == item.get("priority_fingerprint")
                                 and (item["arbitration_mode"] == "strict_upgrade"
                                      or row.get("priority_order") == item["priority_order"])), None)
                if conflict:
                    rejected.append({
                        "id": item["id"],
                        "reason": (
                            f"本批同集仅保留最高优先级 P{101 - conflict['priority_order']}"
                            if item["arbitration_mode"] == "strict_upgrade"
                            else f"本批同集同档 P{101 - item['priority_order']} 已有候选"
                        ),
                    })
                else:
                    selected.append(item)
            validated = selected
            batch_seconds = time.monotonic() - phase_started
        approved, pending = [], []
        upgrade_of = {}
        remote_upgrades = {}
        now = time.time()
        wait_for_2160p = False
        rows_by_scope = {}
        priority_rows_cache = {}
        priority_rechecked_cache = {}
        recheck_budget = {"remaining": PRIORITY_RECHECK_LIMIT,
                          "deadline": time.monotonic() + PRIORITY_RECHECK_SECONDS}
        for item in validated:
            scope = (item["media_type"], item["season"])
            if self.policy.get("priority_groups"):
                phase_started = time.monotonic()
                records = self._priority_records(
                    db, item, priority_group_cache, recheck_budget,
                    rows_cache=priority_rows_cache, rechecked_cache=priority_rechecked_cache,
                )
                history_seconds += time.monotonic() - phase_started
                history_queries += 1
                history_rows += len(records)
            elif scope not in rows_by_scope:
                rows_by_scope[scope] = db.execute(
                    "SELECT * FROM claims WHERE group_id=? AND media_type=? "
                    "AND season IS ? AND state != 'released'",
                    (self.group, *scope),
                ).fetchall()
            if not self.policy.get("priority_groups"):
                records = map(display_record, rows_by_scope[scope])
            phase_started = time.monotonic()
            conflict = find_resource_conflict(item, records, self.policy)
            conflict_seconds += time.monotonic() - phase_started
            if not conflict:
                phase_started = time.monotonic()
                conflict = next((
                    row for row in pending
                    if self._same_identity_file(item, row, overlap=True)
                    and row.get("priority_group") == item.get("priority_group")
                    and row.get("priority_fingerprint") == item.get("priority_fingerprint")
                    and (
                        item.get("arbitration_mode", "strict_upgrade") != "parallel_tiers"
                        or row.get("priority_order") == item.get("priority_order")
                    )
                ), None)
                conflict_seconds += time.monotonic() - phase_started
            if conflict:
                if conflict.get("_upgrade"):
                    upgrade_of[item["id"]] = conflict["id"]
                    if conflict.get("instance") != instance:
                        remote_upgrades[item["id"]] = conflict
                else:
                    wait_for_2160p |= conflict.get("_match_reason") == HIGH_RESOLUTION_WAIT
                    rejected.append({"id": item["id"], "reason": conflict.get("_match_reason", "同规格已占位或已完成"),
                                     "owner": conflict["label"], "state": conflict["state"],
                                     "claim": conflict["id"], "created": conflict["created"],
                                     "updated": conflict["updated"]})
                    continue
            claim = uuid.uuid4().hex
            row = dict(
                id=claim, group_id=self.group, sender=sender, instance=instance,
                label=str(body.get("label") or instance[:8])[:80], request_id=request_id,
                file_id=item["id"], media_type=item["media_type"], tmdb_id=item["tmdb_id"] or 0,
                media_source=item["media_source"], media_id=item["media_id"],
                season=item["season"], episodes=canonical(item["episodes"]), specs=canonical(item["specs"]),
                title=item["title"], media_title=item["media_title"], site_name=site_name,
                media_category=item.get("media_category", ""),
                priority_group=item.get("priority_group", ""),
                priority_order=item.get("priority_order"),
                priority_fingerprint=item.get("priority_fingerprint", ""),
                arbitration_mode=item.get(
                    "arbitration_mode",
                    self.policy.get("priority_modes", {}).get(item.get("priority_group"), "strict_upgrade"),
                ),
                upgrade_parent_claim=upgrade_of.get(item["id"], ""),
                state="reserved", created=now, updated=now,
            )
            pending.append(row)
            approved_row = {"id": item["id"], "claim": claim}
            if upgrade_of.get(item["id"]):
                approved_row["upgrade_parent_claim"] = upgrade_of[item["id"]]
            if item["id"] in remote_upgrades:
                command_id = uuid.uuid4().hex
                approved_row.update({
                    "upgrade_command_id": command_id,
                    "upgrade_state": "high_starting",
                })
                row["_upgrade_command_id"] = command_id
            if item.get("priority_group"):
                approved_row.update(
                    priority_group=item["priority_group"],
                    priority_order=item["priority_order"],
                    priority_level=item["priority_level"],
                    priority_fingerprint=item["priority_fingerprint"],
                    arbitration_mode=item["arbitration_mode"],
                    media_category=item.get("media_category", ""),
                )
            approved.append(approved_row)
        if wait_for_2160p:
            # A partial add would prevent a later retry of the same torrent hash.
            rejected.extend({"id": item["id"], "reason": HIGH_RESOLUTION_PACK_WAIT} for item in approved)
            log_reserve_timing("高分辨率占位暂缓")
            return {"ok": True, "approved": [], "rejected": rejected,
                    "pack_rejected": False, "policy": self.policy, **self.authority(db=db)}
        if rejected and body["pack_policy"] == "exclude":
            log_reserve_timing("整包排除")
            return {"ok": True, "approved": [], "rejected": rejected,
                    "pack_rejected": True, "policy": self.policy, **self.authority(db=db)}
        phase_started = time.monotonic()
        for row in pending:
            db.execute(
                "INSERT INTO claims "
                "(id,group_id,sender,instance,label,request_id,file_id,media_type,tmdb_id,media_source,media_id,"
                "season,episodes,specs,title,media_title,site_name,media_category,priority_group,priority_order,"
                "priority_fingerprint,arbitration_mode,upgrade_parent_claim,state,created,updated) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                tuple(row[key] for key in (
                    "id", "group_id", "sender", "instance", "label", "request_id", "file_id", "media_type",
                    "tmdb_id", "media_source", "media_id", "season", "episodes", "specs", "title",
                    "media_title", "site_name", "media_category", "priority_group", "priority_order",
                    "priority_fingerprint", "arbitration_mode", "upgrade_parent_claim", "state", "created", "updated",
                )),
            )
            item = next(item for item in validated if item["id"] == row["file_id"])
            if self.policy.get("priority_groups") and item.get("priority_context"):
                self._save_priority_evidence(db, row["id"], item, priority_torrent)
            command_id = row.get("_upgrade_command_id")
            parent_claim = row.get("upgrade_parent_claim")
            if command_id and parent_claim:
                lower = next((item for item in rows_by_scope.get((row["media_type"], row["season"]), [])
                              if item["id"] == parent_claim), None)
                if lower is None:
                    lower = db.execute("SELECT * FROM claims WHERE id=?", (parent_claim,)).fetchone()
                if lower is None:
                    raise SharedError("升级目标低档占位不存在")
                db.execute(
                    "INSERT INTO upgrade_commands "
                    "(id,group_id,lower_claim,high_claim,lower_instance,lower_sender,"
                    "high_instance,high_sender,state,created,updated,expires) "
                    "VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                    (command_id, self.group, parent_claim, row["id"], lower["instance"],
                     lower["sender"], row["instance"], row["sender"], "high_starting",
                     now, now, now + 24 * 60 * 60),
                )
        persist_seconds = time.monotonic() - phase_started
        log_reserve_timing(f"批准 {len(approved)} / 排除 {len(rejected)}")
        return {"ok": True, "approved": approved, "rejected": rejected,
                "pack_rejected": False, "policy": self.policy, **self.authority(db=db)}

    def _save_priority_evidence(self, db, claim, item, torrent, revision=None):
        body = {
            "media_context": item["priority_context"],
            "torrent_fields": {
                **torrent,
                "title": item.get("priority_title") or torrent["title"],
                "size": item["specs"].get("size") or torrent.get("size"),
            },
            "revision": revision or self.policy["revision"],
        }
        db.execute("INSERT OR IGNORE INTO priority_evidence VALUES (?,?)", (claim, canonical(body)))
        return body

    def _priority_records(self, db, candidate, group_cache, budget, *, rows_cache=None,
                          rechecked_cache=None):
        # A candidate has already passed its task's recent-air rules. Only its exact
        # media/season/episodes can trigger rechecks, regardless of record creation date.
        keys = _identity_query_keys(candidate, self.policy)
        query_key = (
            candidate["media_type"], candidate["season"],
            tuple(keys) if keys is not None else None,
        )
        identity_filter, params = "", []
        if keys is not None:
            identity_filter = " AND (" + " OR ".join("(media_source=? AND media_id=?)" for _ in keys) + ")"
            params = [value for key in keys for value in key]
        if rows_cache is not None and query_key in rows_cache:
            rows = rows_cache[query_key]
        else:
            rows = [
                display_record(row) for row in db.execute(
                    f"SELECT * FROM claims WHERE group_id=? AND media_type=?{identity_filter} AND season IS ? "
                    "AND state IN ('reserved','queued','completed')",
                    (self.group, candidate["media_type"], *params, candidate["season"]),
                )
            ]
            if rows_cache is not None:
                rows_cache[query_key] = rows
        related = []
        for row in rows:
            if not same_media_file(candidate, row, identity_rules=self.policy):
                continue
            if len(related) >= PRIORITY_RELATED_LIMIT:
                related.append({
                    **row, "_priority_recheck_reason": "同集历史记录较多，暂缓新增下载以避免重复",
                })
                break
            if rechecked_cache is not None and row["id"] in rechecked_cache:
                current = rechecked_cache[row["id"]]
            else:
                current = self._recheck_priority(db, row, group_cache, budget)
                if rechecked_cache is not None:
                    rechecked_cache[row["id"]] = current
            related.append(current)
        return related

    def _recheck_priority(self, db, row, group_cache, budget):
        source = db.execute("SELECT body FROM priority_evidence WHERE claim_id=?", (row["id"],)).fetchone()
        evidence = json.loads(source["body"]) if source else None
        same_fingerprint = (
            row.get("priority_group")
            and row.get("priority_fingerprint")
            == self.policy["priority_group_fingerprints"].get(row["priority_group"])
        )
        if ((evidence and evidence.get("revision") == self.policy["revision"])
                or (not evidence and same_fingerprint)):
            return row
        if not evidence and self._priority_evidence_loader:
            saved = self._priority_evidence_loader(row)
            if saved:
                try:
                    item = self._file(saved["file"])
                    torrent = self._priority_torrent(saved["torrent"])
                    evidence = self._save_priority_evidence(
                        db, row["id"], item, torrent, saved.get("revision"),
                    )
                except (SharedError, TypeError, KeyError, ValueError):
                    evidence = None
        evidence_hash = digest(evidence)
        cached = db.execute(
            "SELECT * FROM priority_rechecks WHERE claim_id=? AND revision=? AND evidence_hash=?",
            (row["id"], self.policy["revision"], evidence_hash),
        ).fetchone()
        if cached:
            result = json.loads(cached["result"])
        elif not evidence:
            result = {"state": "unavailable", "reason": "历史记录缺少原始规则评估资料，保留原占位"}
        else:
            if budget["remaining"] <= 0 or time.monotonic() >= budget["deadline"]:
                return {**row, "_priority_recheck_reason": "同集历史重评本轮预算已用尽，下轮继续"}
            budget["remaining"] -= 1
            evaluated = evaluate_priority_context(
                selected_groups=self.policy["priority_groups"],
                media_context=evidence["media_context"],
                torrent_fields=evidence["torrent_fields"],
                group_cache=group_cache,
                rule_snapshot=self._priority_snapshot,
            ) or {}
            if evaluated.get("evaluation_error"):
                return {**row, "_priority_recheck_reason": "历史资源按新规则评估失败，保留原占位"}
            if not evaluated.get("matched"):
                result = {"state": "unmatched", "reason": "历史资源在新规则下未命中，保留原占位"}
            elif (evaluated.get("media_type") != row["media_type"]
                  or type(evaluated.get("order")) is not int
                  or not 1 <= evaluated["order"] <= 100
                  or evaluated.get("priority") != 101 - evaluated["order"]
                  or evaluated.get("fingerprint") != self.policy["priority_group_fingerprints"].get(
                      evaluated.get("group"))):
                return {**row, "_priority_recheck_reason": "历史资源的新规则评估证据无效，保留原占位"}
            else:
                result = {"state": "matched", **evaluated}
        if not cached:
            db.execute("INSERT OR REPLACE INTO priority_rechecks VALUES (?,?,?,?)", (
                row["id"], self.policy["revision"], evidence_hash, canonical(result),
            ))
            logger.info(
                f"共享历史按需重评 {row['media_title'] or row['title']}："
                f"占位 {row['id']}；{result['state']}；规则 {self.policy['revision'][:12]}"
            )
        if result["state"] != "matched":
            return {**row, "_priority_recheck_reason": result["reason"]}
        return {
            **row, "priority_group": result["group"], "priority_order": result["order"],
            "priority_level": result["priority"], "priority_fingerprint": result["fingerprint"],
            # Re-evaluation changes comparison evidence, never the existing download mode/state.
        }

    @staticmethod
    def _priority_torrent(value):
        if not isinstance(value, dict):
            raise SharedError("缺少协调端优先级评估所需的种子元数据")
        fields = {
            "site", "site_name", "title", "description", "size", "seeders", "peers", "grabs",
            "pubdate", "freedate", "uploadvolumefactor", "downloadvolumefactor", "labels", "category",
        }
        result = {key: value.get(key) for key in fields}
        for field in ("title", "description", "site_name", "category", "pubdate", "freedate"):
            item = result.get(field)
            if item is not None and (not isinstance(item, str) or len(item) > (8000 if field == "description" else 500)):
                raise SharedError("优先级评估文本字段无效")
        for field in ("size", "uploadvolumefactor", "downloadvolumefactor"):
            item = result.get(field)
            if item is not None and (
                isinstance(item, bool) or not isinstance(item, (int, float))
                or not math.isfinite(item) or item < 0
            ):
                raise SharedError("优先级评估数值字段无效")
        for field in ("site", "seeders", "peers", "grabs"):
            item = result.get(field)
            if item is not None and (type(item) is not int or item < 0):
                raise SharedError("优先级评估计数字段无效")
        labels = result.get("labels") or []
        if not isinstance(labels, list) or len(labels) > 50 or any(
            not isinstance(item, str) or len(item) > 120 for item in labels
        ):
            raise SharedError("优先级评估标签无效")
        result["labels"] = labels
        if not result.get("title"):
            raise SharedError("优先级评估缺少种子标题")
        return result

    def verify_peer_owners(self, peers):
        with self.connect() as db:
            for peer in peers:
                row = db.execute("SELECT sender FROM owners WHERE instance=?", (peer.instance_id,)).fetchone()
                if row and row["sender"] != peer.sender:
                    raise SharedError(f"实例 {peer.instance_id} 的个人账号 ID 与原审批账本不一致")

    def authority(self, *, db=None, timeout=30):
        if db is None:
            with self.connect(timeout=timeout) as connection:
                return self.authority(db=connection)
        row = db.execute("SELECT value FROM meta WHERE key='authority_id'").fetchone()
        return {"authority_version": AUTHORITY_VERSION, "authority_id": json.loads(row["value"]) if row else None,
                "record_sync_version": SYNC_VERSION, "site_metadata_version": SITE_METADATA_VERSION}

    def _sync_records(self, db, request_id, body):
        cursor = body.get("cursor")
        if type(cursor) is not int or not 0 <= cursor < 2**63:
            raise SharedError("共享记录同步游标无效")
        authority = self.authority(db=db)
        head = db.execute("SELECT COALESCE(MAX(seq),0) FROM claim_changes WHERE group_id=?",
                          (self.group,)).fetchone()[0]
        reset = (body.get("authority_id") != authority["authority_id"]
                 or body.get("revision") != self.policy["revision"] or cursor > head)
        if reset:
            cursor = 0
        columns = ",".join(f"claims.{name}" for name in RECORD_COLUMNS)
        rows = db.execute(
            f"SELECT claim_changes.seq,claim_changes.claim_id,{columns} FROM claim_changes "
            "LEFT JOIN claims ON claims.id=claim_changes.claim_id AND claims.group_id=claim_changes.group_id "
            "WHERE claim_changes.group_id=? AND claim_changes.seq>? ORDER BY claim_changes.seq LIMIT ?",
            (self.group, cursor, SYNC_BATCH + 1),
        ).fetchall()
        changes = [{"seq": row["seq"], "id": row["claim_id"],
                    "record": display_record({key: row[key] for key in RECORD_COLUMNS}) if row["id"] else None}
                   for row in rows[:SYNC_BATCH]]
        while True:
            response = {**authority, "ok": True, "policy": self.policy, "changes": changes, "reset": reset,
                        "cursor": changes[-1]["seq"] if changes else cursor, "more": len(rows) > len(changes)}
            try:
                if len(encode(response, request_id, response=True)) <= SYNC_MAX_PARTS:
                    return response
            except SharedError:
                if len(changes) <= 1:
                    raise
            if len(changes) <= 1:
                raise SharedError("单条共享记录超过同步大小限制")
            changes = changes[:len(changes) // 2]

    def filter_duplicates(self, candidates):
        with self.connect() as db:
            db.execute("BEGIN")
            return filter_records(db, candidates, self.policy, group=self.group)

    def seed_completed(self, instance, label, files):
        """Import the coordinator's own verified legacy evidence before accepting requests."""
        with self._policy_lock, self.connect() as db:
            body = {"files": files, "label": label, "revision": self.policy["revision"]}
            db.execute("BEGIN IMMEDIATE")
            owner = db.execute("SELECT sender FROM owners WHERE instance=?", (instance,)).fetchone()
            return self._import_completed(db, owner["sender"] if owner else 0, instance,
                                          uuid.uuid4().hex, body)

    def _import_completed(self, db, sender, instance, request_id, body):
        if body.get("revision") != self.policy["revision"]:
            raise SharedError("历史完成证据规则已变更，请重新同步")
        files = body.get("files")
        if not isinstance(files, list) or not 1 <= len(files) <= 100:
            raise SharedError("每批历史完成证据须包含 1 至 100 个文件")
        imported, skipped = [], []
        for source in files:
            evidence_id = source.get("id") if isinstance(source, dict) else None
            if not re.fullmatch(r"[a-f0-9]{24}", str(evidence_id or "")):
                raise SharedError("历史完成证据缺少有效文件编号")
            db.execute("SAVEPOINT completion_evidence")
            try:
                claim = self._import_completed_item(db, sender, instance, request_id, body, source)
            except SharedError as error:
                db.execute("ROLLBACK TO completion_evidence")
                db.execute("RELEASE completion_evidence")
                skipped.append({
                    "id": evidence_id,
                    "reason": str(error),
                })
                continue
            except (ValueError, TypeError, KeyError, sqlite3.Error):
                db.execute("ROLLBACK TO completion_evidence")
                db.execute("RELEASE completion_evidence")
                raise
            db.execute("RELEASE completion_evidence")
            imported.append({"id": evidence_id, "claim": claim})
        if skipped:
            logger.warning(f"跳过无法核验的历史完成证据：{len(skipped)} 条；有效历史证据仍继续导入")
        return {"ok": True, "imported": imported, "skipped": skipped, **self.authority(db=db)}

    def _import_completed_item(self, db, sender, instance, request_id, body, source):
            original = source.get("original_claim") if isinstance(source, dict) else None
            allow_missing = bool(
                original and self.policy.get("rules", {}).get("unknown_policy") == "allow"
                or isinstance(source, dict) and source.get("priority_group")
            )
            # Historical completion evidence may predate priority-group metadata.
            # It is used for duplicate blocking, not for evaluating a new tier.
            item = self._file(
                source, allow_missing=allow_missing, require_priority_context=False,
            )
            completed_at = source.get("completed_at")
            if (type(completed_at) not in {int, float} or not math.isfinite(completed_at)
                    or not 0 < completed_at <= time.time() + 300
                    or item["media_type"] == "tv" and len(item["episodes"]) != 1
                    and not source.get("original_claim")):
                raise SharedError("历史完成证据的时间或逐集信息无法核验")
            old = db.execute(
                "SELECT claim_id FROM completion_imports WHERE group_id=? AND instance=? AND evidence_id=? AND revision=?",
                (self.group, instance, item["id"], self.policy["revision"])).fetchone()
            linked = db.execute("SELECT * FROM claims WHERE id=?", (original,)).fetchone() if original else None
            linked_specs = normalize_specs(json.loads(linked["specs"])) if linked else {}
            linked_resolution = linked_specs.get("resolution")
            item_resolution = item["specs"].get("resolution")
            if linked and (linked["group_id"] != self.group or linked["instance"] != instance
                           or linked["request_id"] != source.get("original_request")
                           or linked["file_id"] != source.get("original_file")
                           or linked["state"] == "released"
                           or not self._same_linked_evidence(item, linked, linked_specs, allow_missing)
                           or self.policy.get("rules", {}).get("prefer_2160p", True)
                           and linked_resolution and item_resolution and linked_resolution != item_resolution
                           or set(item["episodes"]) != set(json.loads(linked["episodes"]))):
                raise SharedError("历史完成证据与原占位身份或归属不一致")
            if linked:
                claim = linked["id"]
                specs = dict(linked_specs)
                for key, value in item["specs"].items():
                    if value not in (None, "") or key not in specs:
                        specs[key] = value
                specs = canonical(specs)
                if linked["state"] != "completed" or linked["specs"] != specs:
                    db.execute("UPDATE claims SET state='completed',specs=?,updated=? WHERE id=?",
                               (specs, time.time(), claim))
            elif old and db.execute("SELECT 1 FROM claims WHERE id=? AND state='completed'",
                                    (old["claim_id"],)).fetchone():
                claim = old["claim_id"]
            else:
                matches = db.execute(
                    "SELECT * FROM claims WHERE group_id=? AND media_type=? "
                    "AND season IS ? AND state='completed'",
                    (self.group, item["media_type"], item["season"])).fetchall()
                match = next((row for row in matches if self._same_completed_evidence(item, row)), None)
                # An original request must retain its original claim link, even after DB recovery.
                claim = original or (match["id"] if match else uuid.uuid4().hex)
                if original or not match:
                    if original and (not re.fullmatch(r"[a-f0-9]{32}", str(original))
                                     or not re.fullmatch(r"[a-f0-9]{32}", str(source.get("original_request", "")))
                                     or not re.fullmatch(r"[a-f0-9]{24}", str(source.get("original_file", "")))):
                        raise SharedError("原占位关联字段无效")
                    db.execute(
                        "INSERT INTO claims "
                        "(id,group_id,sender,instance,label,request_id,file_id,media_type,tmdb_id,media_source,media_id,"
                        "season,episodes,specs,title,media_title,site_name,media_category,priority_group,priority_order,"
                        "priority_fingerprint,arbitration_mode,upgrade_parent_claim,state,created,updated) "
                        "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                        (claim, self.group, sender, instance, str(body.get("label") or instance[:8])[:80],
                         source.get("original_request") or request_id, source.get("original_file") or item["id"],
                         item["media_type"], item["tmdb_id"] or 0, item["media_source"], item["media_id"],
                         item["season"], canonical(item["episodes"]),
                         canonical(item["specs"]), item["title"], item["media_title"],
                         site_label(source.get("site_name")), item.get("media_category", ""),
                         item.get("priority_group", ""),
                         item.get("priority_order"), item.get("priority_fingerprint", ""),
                         item.get("arbitration_mode", "strict_upgrade"), "", "completed",
                         completed_at, time.time()))
            if name := site_label(source.get("site_name")):
                db.execute("UPDATE claims SET site_name=? WHERE id=? AND group_id=? "
                           "AND instance=? AND sender IN (?,0) AND state='completed' AND site_name='' AND file_id=?",
                           (name, claim, self.group, instance, sender,
                            source.get("original_file") if linked else item["id"]))
            db.execute("INSERT OR REPLACE INTO completion_imports VALUES (?,?,?,?,?)",
                       (self.group, instance, item["id"], self.policy["revision"], claim))
            return claim

    def _same_identity_file(self, item, row, overlap=False):
        stored = dict(row)
        stored["episodes"] = (json.loads(stored["episodes"])
                              if isinstance(stored.get("episodes"), str) else stored.get("episodes") or [])
        stored["specs"] = (json.loads(stored["specs"])
                           if isinstance(stored.get("specs"), str) else stored.get("specs") or {})
        return same_resource(item, stored, self.policy["attributes"],
                             self.policy["size_tolerance_pct"], overlap=overlap, identity_rules=self.policy)

    def _same_linked_evidence(self, item, row, stored_specs, allow_missing):
        if not allow_missing:
            return self._same_identity_file(item, row)
        stored = {**dict(row), "episodes": json.loads(row["episodes"]), "specs": stored_specs}
        if not same_media_file(item, stored, overlap=False, identity_rules=self.policy):
            return False
        known = [key for key in self.policy["attributes"]
                 if item["specs"].get(key) is not None and stored_specs.get(key) is not None]
        return not known or specs_match(item, stored, known, self.policy["size_tolerance_pct"])

    def _same_completed_evidence(self, item, row):
        if not self._same_identity_file(item, row):
            return False
        if not self.policy.get("rules", {}).get("prefer_2160p", True):
            return True
        stored = normalize_specs(json.loads(row["specs"])).get("resolution")
        incoming = item["specs"].get("resolution")
        return stored == incoming

    def _inspect(self, db, sender, instance, body):
        requested = body.get("claims")
        if not isinstance(requested, list) or not 1 <= len(requested) <= 100:
            raise SharedError("无效的占位核验清单")
        results = []
        for item in requested:
            if not isinstance(item, dict):
                raise SharedError("无效的占位核验项")
            row = db.execute(
                "SELECT * FROM claims WHERE id=? AND group_id=? AND sender=? AND instance=? "
                "AND request_id=? AND file_id=?",
                (item.get("claim"), self.group, sender, instance,
                 item.get("request_id"), item.get("file_id"))).fetchone()
            results.append({"claim": item.get("claim"), "state": row["state"] if row else "missing"})
        return {"ok": True, "claims": results, **self.authority(db=db)}

    def _file(self, row, *, allow_missing=None, require_priority_context=True):
        if not isinstance(row, dict) or not re.fullmatch(r"[a-f0-9]{24}", str(row.get("id", ""))):
            raise SharedError("文件编号无效")
        media_type = row.get("media_type")
        tmdb_id = row.get("tmdb_id")
        media_source = str(row.get("media_source") or ("themoviedb" if tmdb_id else "")).lower()
        if media_source in {"tmdb", "themoviedb"}:
            media_source = "themoviedb"
        media_id = str(row.get("media_id") or (tmdb_id if tmdb_id else "")).strip()
        if media_type not in {"tv", "movie"} or media_source not in {"themoviedb", "douban"}:
            raise SharedError("未核验的媒体身份不能申请")
        if (not media_id.isdecimal() or len(media_id) > 32 or int(media_id) <= 0
                or media_source == "themoviedb" and (
                    type(tmdb_id) is not int or not 0 < tmdb_id < 2**53 or str(tmdb_id) != media_id)
                or media_source == "douban" and tmdb_id not in (None, 0)):
            raise SharedError("媒体来源与编号无效")
        if media_source == "douban":
            tmdb_id = None
        season, episodes = row.get("season"), row.get("episodes")
        if media_type == "tv":
            if (type(season) is not int or not 0 <= season <= 1000 or not isinstance(episodes, list)
                    or not 1 <= len(episodes) <= 500 or any(type(ep) is not int or not 0 <= ep <= 100000
                                                          for ep in episodes)):
                raise SharedError("季集号无效")
            episodes = sorted(set(episodes))
        else:
            season, episodes = None, []
        raw_specs = row.get("specs")
        if not isinstance(raw_specs, dict):
            raise SharedError("规格字段无效")
        priority_group = row.get("priority_group", "")
        if priority_group:
            allow_missing = True
        # Keep unselected quality metadata for display only. Conflict checks still
        # receive self.policy["attributes"], so these fields never affect dedup.
        display_fields = {"resolution", "effects", "codec", "source", "fps", "size"}
        selected_fields = set(self.policy["attributes"])
        specs = {}
        if allow_missing is None:
            allow_missing = (
                bool(self.policy.get("priority_groups"))
                or self.policy.get("rules", {}).get("unknown_policy") == "allow"
            )
        for key in selected_fields | display_fields:
            value = raw_specs.get(key)
            if value is None or value == "":
                continue
            valid = True
            if key in {"fps", "size"}:
                valid = (not isinstance(value, bool) and isinstance(value, (int, float))
                         and math.isfinite(value) and value > 0)
            else:
                valid = isinstance(value, str) and 0 < len(value) <= 80
            if not valid:
                if key in selected_fields:
                    raise SharedError("规格数值无效" if key in {"fps", "size"} else "规格文本无效")
                continue
            specs[key] = value
        specs = normalize_specs(specs)
        # Keep the selected schema stable for compatibility with older records;
        # optional display-only fields remain absent when they were not parsed.
        for key in selected_fields:
            specs.setdefault(key, None)
        if not allow_missing and any(specs.get(key) is None for key in selected_fields):
            raise SharedError("缺少共享规则勾选的规格")
        media_title = row.get("media_title", "")
        if not isinstance(media_title, str):
            raise SharedError("媒体显示名称无效")
        media_category = row.get("media_category", "")
        if not isinstance(media_category, str):
            media_category = ""
        media_category = media_category[:120]
        priority_context = row.get("priority_context")
        if priority_context is not None:
            allowed_context = {
                "type", "title", "en_title", "year", "tmdb_id", "media_id", "media_source",
                "category", "library_category", "metadata_category", "canonical_category", "region",
            }
            if not isinstance(priority_context, dict) or set(priority_context) - allowed_context:
                raise SharedError("优先级媒体上下文无效")
            region = priority_context.get("region", "UNKNOWN")
            if not isinstance(region, str) or not re.fullmatch(r"[A-Z]{2}|UNKNOWN", region):
                raise SharedError("媒体地区代码无效")
            if any(value is not None and (not isinstance(value, (str, int)) or len(str(value)) > 300)
                   for value in priority_context.values()):
                raise SharedError("优先级媒体上下文字段无效")
        if (require_priority_context and self.policy.get("priority_groups")
                and not isinstance(priority_context, dict)):
            raise SharedError("候选缺少协调端优先级评估所需的媒体上下文")
        priority_title = row.get("priority_title")
        if priority_title is not None and (
            not isinstance(priority_title, str) or not 1 <= len(priority_title) <= 500
        ):
            raise SharedError("优先级文件标题无效")
        return {"id": row["id"], "media_type": media_type, "tmdb_id": tmdb_id,
                "media_source": media_source, "media_id": media_id, "season": season,
                "episodes": episodes, "specs": specs, "title": str(row.get("title", ""))[:160],
                "media_title": media_title[:120], "media_category": media_category,
                "priority_context": priority_context,
                "priority_title": priority_title}

    def _update(self, db, sender, instance, body):
        updates = body.get("updates")
        if not isinstance(updates, list) or not 1 <= len(updates) <= 500:
            raise SharedError("无效的状态回报")
        changes = []
        accepted_updates = 0
        name = site_label(body.get("site_name"))
        for item in updates:
            if not isinstance(item, dict):
                raise SharedError("无效的状态回报")
            row = db.execute("SELECT * FROM claims WHERE id=? AND sender=? AND instance=? AND group_id=?",
                             (item.get("claim"), sender, instance, self.group)).fetchone()
            target = item.get("state")
            if not row or target not in {"queued", "completed", "released"}:
                raise SharedError("无权更新占位")
            current = row["state"]
            if target == "released" and body.get("confirmed_absent") is not True:
                raise SharedError("释放占位必须确认下载器不存在任务")
            if target == "released" and current in {"completed", "released"}:
                # Releasing an old lower-tier claim is an idempotent cleanup action.
                # Preserve completed history and accept claims already released by
                # another reconciliation pass so one stale claim cannot fail a batch.
                accepted_updates += 1
                continue
            if current == "completed" and target != "completed" or current == "released" and target != "released":
                raise SharedError("不能回退已完成或已释放的占位")
            if target == "queued":
                completed = db.execute(
                    "SELECT * FROM claims WHERE group_id=? AND media_type=? "
                    "AND season IS ? AND state='completed' AND id!=?",
                    (self.group, row["media_type"], row["season"], row["id"])).fetchall()
                candidate = {**dict(row), "episodes": json.loads(row["episodes"]),
                             "specs": json.loads(row["specs"])}
                conflict = find_resource_conflict(candidate, map(display_record, completed), self.policy)
                if conflict:
                    raise SharedError("启动前核验发现同规格资源已完成，保持暂停，不重复下载")
            changes.append((target, time.time(), name, row["id"]))
            accepted_updates += 1
        db.executemany("UPDATE claims SET state=?, updated=?, "
                       "site_name=CASE WHEN site_name='' THEN ? ELSE site_name END WHERE id=?", changes)
        return {"ok": True, "updated": accepted_updates, **self.authority(db=db)}

    def _upgrade_commands(self, db, sender, instance):
        """Return durable commands addressed to this instance.

        Commands remain visible until the target device acknowledges the action.  This
        makes delivery idempotent across restarts and allows the high-tier device to
        observe the same coordinator state instead of guessing from local history.
        """
        now = time.time()
        db.execute(
            "UPDATE upgrade_commands SET state='pause_failed', error='升级命令已过期', updated=? "
            "WHERE group_id=? AND expires<? AND state IN ('pause_requested','paused')",
            (now, self.group, now),
        )
        rows = db.execute(
            "SELECT * FROM upgrade_commands WHERE group_id=? AND lower_instance=? "
            "AND (state IN ('pause_requested','paused','pause_failed','high_completed','high_failed') "
            "OR (state='high_started' AND lower_ack NOT IN "
            "('paused','already_paused','completed','not_found'))) "
            "ORDER BY created, id LIMIT 100",
            (self.group, instance),
        ).fetchall()
        return {
            "ok": True,
            "commands": [{
                "id": row["id"], "lower_claim": row["lower_claim"], "high_claim": row["high_claim"],
                # Older lower-tier clients only understand the pause command state.
                "state": "pause_requested" if row["state"] == "high_started" else row["state"],
                "lower_was_running": (
                    None if row["lower_was_running"] is None else bool(row["lower_was_running"])
                ), "lower_ack": row["lower_ack"], "high_result": row["high_result"],
                "error": row["error"],
            } for row in rows],
            **self.authority(db=db),
        }

    def _upgrade_status(self, db, sender, instance, body):
        command_id = body.get("command_id")
        if not re.fullmatch(r"[a-f0-9]{32}", str(command_id)):
            raise SharedError("升级命令编号无效")
        row = db.execute(
            "SELECT * FROM upgrade_commands WHERE id=? AND group_id=? "
            "AND (high_instance=? AND high_sender=? OR lower_instance=? AND lower_sender=?)",
            (command_id, self.group, instance, sender, instance, sender),
        ).fetchone()
        if not row:
            raise SharedError("升级命令不存在或不属于当前设备")
        return {"ok": True, "command": {
            "id": row["id"], "lower_claim": row["lower_claim"], "high_claim": row["high_claim"],
            "state": row["state"], "lower_was_running": (
                None if row["lower_was_running"] is None else bool(row["lower_was_running"])
            ), "lower_ack": row["lower_ack"], "high_result": row["high_result"],
            "error": row["error"],
        }, **self.authority(db=db)}

    def _upgrade_ack(self, db, sender, instance, body):
        command_id = body.get("command_id")
        action = body.get("action")
        if (not re.fullmatch(r"[a-f0-9]{32}", str(command_id))
                or action not in {"paused", "already_paused", "completed", "not_found", "failed",
                                  "removed", "resumed"}):
            raise SharedError("升级暂停回执无效")
        row = db.execute(
            "SELECT * FROM upgrade_commands WHERE id=? AND group_id=? "
            "AND lower_instance=? AND lower_sender=?",
            (command_id, self.group, instance, sender),
        ).fetchone()
        if not row:
            raise SharedError("升级命令不存在或不属于当前设备")
        now = time.time()
        if action in {"paused", "already_paused"}:
            db.execute(
                "UPDATE upgrade_commands SET state=CASE WHEN state='high_started' THEN state ELSE 'paused' END, "
                "lower_was_running=?, lower_ack=?, error='', updated=? WHERE id=? "
                "AND state IN ('high_starting','pause_requested','paused','high_started')",
                (1 if body.get("was_running") is True or action == "paused" else 0,
                 action, now, command_id),
            )
        elif action == "completed":
            db.execute(
                "UPDATE upgrade_commands SET state=CASE WHEN state='high_started' THEN state ELSE 'pause_failed' END, "
                "lower_ack=?, error=?, updated=? "
                "WHERE id=?",
                (action, "低档任务已经完成，不再升级", now, command_id),
            )
        elif action == "removed":
            db.execute(
                "UPDATE upgrade_commands SET state='lower_removed', lower_ack=?, error='', updated=? "
                "WHERE id=? AND state='high_completed'",
                (action, now, command_id),
            )
        elif action == "resumed":
            db.execute(
                "UPDATE upgrade_commands SET state='failed', lower_ack=?, error='', updated=? "
                "WHERE id=? AND state IN ('high_failed','pause_failed')",
                (action, now, command_id),
            )
        else:
            db.execute(
                "UPDATE upgrade_commands SET state=CASE WHEN state='high_started' THEN state ELSE 'pause_failed' END, "
                "lower_was_running=COALESCE(?,lower_was_running), lower_ack=?, error=?, updated=? "
                "WHERE id=? AND state IN ('high_starting','pause_requested','paused','high_started')",
                (1 if body.get("was_running") is True else 0
                 if body.get("was_running") is False else None,
                 action, str(body.get("error") or action)[:240], now, command_id),
            )
        return {"ok": True, **self.authority(db=db)}

    def _upgrade_result(self, db, sender, instance, body):
        command_id = body.get("command_id")
        result = body.get("result")
        if (not re.fullmatch(r"[a-f0-9]{32}", str(command_id))
                or result not in {"started", "completed", "failed"}):
            raise SharedError("升级结果回执无效")
        row = db.execute(
            "SELECT * FROM upgrade_commands WHERE id=? AND group_id=? "
            "AND high_instance=? AND high_sender=?",
            (command_id, self.group, instance, sender),
        ).fetchone()
        if not row:
            raise SharedError("升级命令不存在或不属于当前设备")
        now = time.time()
        if result == "started":
            if row["state"] not in {
                "high_starting", "pause_requested", "paused", "pause_failed", "high_started",
            }:
                raise SharedError("升级命令当前不可确认高档启动")
            state = "high_started"
        elif result == "completed":
            state = "high_completed" if row["state"] != "high_completed" else row["state"]
        else:
            state = "high_failed" if row["state"] != "high_failed" else row["state"]
        db.execute(
            "UPDATE upgrade_commands SET state=?, high_result=?, error=?, updated=? WHERE id=?",
            (state, result, str(body.get("error") or "")[:240], now, command_id),
        )
        return {"ok": True, **self.authority(db=db)}

    def recent(self, limit=100):
        cutoff = time.time() - HISTORY_DISPLAY_DAYS * 24 * 60 * 60
        with self.connect() as db:
            rows = db.execute(
                "SELECT id,label,title,media_title,site_name,media_type,tmdb_id,media_source,media_id,"
                "season,episodes,specs,state,created,updated,media_category,priority_group,priority_order,priority_fingerprint,arbitration_mode "
                "FROM claims WHERE group_id=? AND created>=? "
                "ORDER BY updated DESC LIMIT ?",
                (self.group, cutoff, min(int(limit), 100)),
            ).fetchall()
        result = []
        for row in rows:
            item = display_record(row)
            if item["media_source"] == "douban" and item["tmdb_id"] == 0:
                item["tmdb_id"] = None
            result.append(item)
        return result

    def records_by_ids(self, claim_ids):
        wanted = {value for value in claim_ids if isinstance(value, str) and value}
        if not wanted:
            return {}
        result = {}
        with self.connect() as db:
            values = sorted(wanted)
            for start in range(0, len(values), 500):
                batch = values[start:start + 500]
                placeholders = ",".join("?" for _ in batch)
                rows = db.execute(
                    f"SELECT {','.join(RECORD_COLUMNS)} FROM claims "
                    f"WHERE group_id=? AND id IN ({placeholders})",
                    (self.group, *batch),
                )
                for row in rows:
                    item = display_record(row)
                    if item["media_source"] == "douban" and item["tmdb_id"] == 0:
                        item["tmdb_id"] = None
                    result[item["id"]] = item
        return result

    def _record_filter_options(self, db, cutoff):
        owners = {row["label"] for row in db.execute(
            "SELECT DISTINCT label FROM claims WHERE group_id=? AND created>=? AND label<>''",
            (self.group, cutoff),
        )}
        sites = {row["site_name"] for row in db.execute(
            "SELECT DISTINCT site_name FROM claims WHERE group_id=? AND created>=? AND site_name<>''",
            (self.group, cutoff),
        )}
        categories = set()
        for row in db.execute(
                "SELECT DISTINCT media_category FROM claims "
                "WHERE group_id=? AND created>=? AND media_category<>''",
                (self.group, cutoff)):
            categories.update(value.strip() for value in row["media_category"].split("、") if value.strip())
        return owners, categories, sites

    def _record_request_ids(self, db, cutoff, status="", media_type="", owner="",
                            media_category="", site_name="", options=None):
        # These filters can be pushed down independently. Intersect request IDs,
        # then load every constituent claim for matching requests so aggregation
        # and the final Python predicates keep their existing semantics.
        predicates = []
        for column, value in (("state", status), ("media_type", media_type)):
            if value:
                predicates.append((column, value))
        from .record_search import _normalize
        option_owners, _, option_sites = options or (set(), set(), set())
        if owner:
            owner_values = {value for value in option_owners
                            if _normalize(value) == _normalize(owner)}
            if not owner_values:
                return set()
            predicates.append(("label", owner_values))
        if site_name:
            site_values = {value for value in option_sites
                           if _normalize(value) == _normalize(site_name)}
            if not site_values:
                return set()
            predicates.append(("site_name", site_values))
        if media_category:
            rows = db.execute(
                "SELECT DISTINCT media_category FROM claims "
                "WHERE group_id=? AND created>=? AND media_category<>''",
                (self.group, cutoff),
            )
            category_values = {
                row["media_category"] for row in rows
                if any(_normalize(part.strip()) == _normalize(media_category)
                       for part in row["media_category"].split("、") if part.strip())
            }
            if not category_values:
                return set()
            predicates.append(("media_category", category_values))
        if not predicates:
            return None
        request_ids = None
        for column, value in predicates:
            if isinstance(value, set):
                values = sorted(value)
                found = set()
                for start in range(0, len(values), 500):
                    batch = values[start:start + 500]
                    placeholders = ",".join("?" for _ in batch)
                    sql = (f"SELECT DISTINCT request_id FROM claims WHERE group_id=? AND created>=? "
                           f"AND {column} IN ({placeholders})")
                    params = (self.group, cutoff, *batch)
                    found.update(row["request_id"] for row in db.execute(sql, params))
            else:
                sql = (f"SELECT DISTINCT request_id FROM claims WHERE group_id=? AND created>=? "
                       f"AND {column}=?")
                params = (self.group, cutoff, value)
                found = {row["request_id"] for row in db.execute(sql, params)}
            request_ids = found if request_ids is None else request_ids & found
            if not request_ids:
                return set()
        return request_ids

    def has_unfinished(self):
        with self.connect() as db:
            return bool(db.execute("SELECT 1 FROM claims WHERE group_id=? AND state IN ('reserved','queued') LIMIT 1",
                                   (self.group,)).fetchone())

    def search_records(self, query="", status="", page=1, page_size=20,
                       media_type="", owner="", media_category="", site_name="", grouped=False):
        cutoff = time.time() - HISTORY_DISPLAY_DAYS * 24 * 60 * 60
        with self.connect() as db:
            db.execute("BEGIN")
            owners, categories, sites = self._record_filter_options(db, cutoff)
            request_ids = self._record_request_ids(
                db, cutoff, status, media_type, owner, media_category, site_name,
                options=(owners, categories, sites),
            )
            if request_ids is not None and not request_ids:
                rows = []
            elif request_ids is None:
                rows = db.execute(
                    f"SELECT {','.join(RECORD_COLUMNS)} FROM claims "
                    "WHERE group_id=? AND created>=? ORDER BY created DESC, id",
                    (self.group, cutoff))
            else:
                rows = []
                values = sorted(request_ids)
                for start in range(0, len(values), 500):
                    batch = values[start:start + 500]
                    placeholders = ",".join("?" for _ in batch)
                    rows.extend(db.execute(
                        f"SELECT {','.join(RECORD_COLUMNS)} FROM claims "
                        f"WHERE group_id=? AND created>=? AND request_id IN ({placeholders}) "
                        "ORDER BY created DESC, id",
                        (self.group, cutoff, *batch),
                    ).fetchall())
                rows.sort(key=lambda row: (-row["created"], row["id"]))
            items = []
            for row in rows:
                item = display_record(row)
                items.append(item)
            titles = self._media_titles(db, items)
            for item in items:
                item["media_title"] = record_display_title(item, titles)
        if grouped:
            items = aggregate_shared_records(items)
        items = [item for item in items
                 if matches_shared_status(item, status) and matches_media_type(item, media_type)
                 and matches_media_category(item, media_category) and matches_site_name(item, site_name)
                 and matches_owner(item, owner) and matches_record(item, query)]
        return {
            **record_page(items, page, page_size),
            "owners": sorted(owners, key=str.casefold),
            "category_options": sorted(categories, key=str.casefold),
            "site_options": sorted(sites, key=str.casefold),
            "filter_version": CATEGORY_FILTER_VERSION,
        }

    def media_titles(self):
        with self.connect() as db:
            return self._media_titles(db)

    def _media_titles(self, db, records=None):
        if records is None:
            rows = db.execute(
                "SELECT media_type,tmdb_id,media_source,media_id,media_title FROM claims "
                "WHERE group_id=? AND media_title<>'' AND created>=? ORDER BY updated, id",
                (self.group, time.time() - HISTORY_DISPLAY_DAYS * 24 * 60 * 60))
            return localized_record_titles(map(dict, rows))
        from .record_search import record_title_key
        wanted = {record_title_key(row) for row in records}
        wanted.discard(None)
        if not wanted:
            return {}
        tmdb_ids = sorted({key[1] for key in wanted if len(key) == 2 and isinstance(key[1], int)})
        douban_ids = sorted({key[2] for key in wanted if len(key) == 3 and key[1] == "douban"})
        rows = []
        for identities, column, source_clause in (
                (tmdb_ids, "tmdb_id", "media_source<>'douban'"),
                (douban_ids, "media_id", "media_source='douban'")):
            for start in range(0, len(identities), 500):
                batch = identities[start:start + 500]
                placeholders = ",".join("?" for _ in batch)
                rows.extend(db.execute(
                    "SELECT media_type,tmdb_id,media_source,media_id,media_title FROM claims "
                    f"WHERE group_id=? AND media_title<>'' AND created>=? AND {source_clause} "
                    f"AND {column} IN ({placeholders}) ORDER BY updated, id",
                    (self.group, time.time() - HISTORY_DISPLAY_DAYS * 24 * 60 * 60, *batch),
                ).fetchall())
        return localized_record_titles(map(dict, rows))


class BotWorker:
    RETRY_BASE_SECONDS = 5
    RETRY_MAX_SECONDS = 300
    ERROR_LOG_INTERVAL_SECONDS = 300

    def __init__(self, store, token, username, allowed_users, proxies=None, call=None):
        self.store, self.token, self.username = store, token, username.lstrip("@").lower()
        self.allowed_users = set(allowed_users)
        self.proxies, self.custom_call = proxies, call
        self.stop_event = threading.Event()
        self.thread = None
        self.last_error = ""
        self.last_ok = None
        self.ready_event = threading.Event()
        self._sent_at = {}
        self._consecutive_failures = 0
        self._last_logged_error = ""
        self._last_error_logged_at = 0

    @staticmethod
    def _network_error(method, error, requests):
        prefix = f"Telegram Bot {method}"
        exceptions = requests.exceptions
        if isinstance(error, exceptions.ProxyError):
            return f"{prefix} 代理连接失败（ProxyError），请检查 MoviePilot 代理配置和代理连通性"
        if isinstance(error, exceptions.SSLError):
            return f"{prefix} TLS 握手失败（SSLError），请检查代理证书及 NAS 系统时间"
        if isinstance(error, exceptions.ConnectTimeout):
            return f"{prefix} 连接超时（ConnectTimeout），请检查 NAS 出站网络、DNS 和代理"
        if isinstance(error, exceptions.ReadTimeout):
            return f"{prefix} 响应超时（ReadTimeout），请检查代理是否支持 Telegram 长轮询"
        if isinstance(error, exceptions.Timeout):
            return f"{prefix} 请求超时（{type(error).__name__}），请检查 NAS 网络和代理"
        if isinstance(error, exceptions.ConnectionError):
            return f"{prefix} DNS/网络连接失败（{type(error).__name__}），请检查 api.telegram.org 解析及代理"
        if isinstance(error, exceptions.RequestException):
            return f"{prefix} 请求失败（{type(error).__name__}），请检查 NAS 网络和代理"
        return f"{prefix} 网络请求失败（{type(error).__name__}）"

    def _record_failure(self, error):
        self._consecutive_failures = min(self._consecutive_failures + 1, 16)
        retry_after = getattr(error, "retry_after", 0)
        delay = (min(max(int(retry_after), 1), 86400) if retry_after else
                 min(self.RETRY_BASE_SECONDS * 2 ** (self._consecutive_failures - 1), self.RETRY_MAX_SECONDS))
        summary = (str(error) if isinstance(error, SharedError)
                   else f"协调处理异常（{type(error).__name__}），暂缓请求")
        self.last_error = f"{summary}；连续失败 {self._consecutive_failures} 次，{delay} 秒后重试"

        now = time.monotonic()
        if (summary != self._last_logged_error
                or now - self._last_error_logged_at >= self.ERROR_LOG_INTERVAL_SECONDS):
            logger.warning(f"资源刷流协调 Bot 请求失败：{summary}；连续失败 {self._consecutive_failures} 次，"
                           f"{delay} 秒后重试")
            self._last_logged_error = summary
            self._last_error_logged_at = now
        return delay

    def _record_success(self):
        if self._consecutive_failures:
            logger.info(f"资源刷流协调 Bot 连接恢复；此前连续失败 {self._consecutive_failures} 次")
        self._consecutive_failures = 0
        self._last_logged_error = ""
        self._last_error_logged_at = 0
        self.last_error = ""

    def _wait_retry(self, seconds):
        deadline = time.monotonic() + max(0, seconds)
        while not self.stop_event.is_set():
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return
            self.stop_event.wait(min(remaining, 30))

    def call(self, method, payload):
        if self.custom_call:
            return self.custom_call(method, payload)
        try:
            import requests
        except ImportError:
            raise SharedError("Telegram Bot 请求依赖缺失（requests），请重新安装资源刷流插件依赖") from None
        try:
            response = requests.post(f"https://api.telegram.org/bot{self.token}/{method}",
                                     json=payload, proxies=self.proxies, timeout=(10, 35))
        except requests.exceptions.RequestException as error:
            raise SharedError(self._network_error(method, error, requests)) from None
        except Exception as error:
            raise SharedError(f"Telegram Bot {method} 请求准备失败（{type(error).__name__}）") from None
        try:
            data = response.json()
        except ValueError:
            status = getattr(response, "status_code", 0)
            raise SharedError(f"Telegram Bot {method} 返回无法解析的响应（HTTP {status}），"
                              "可能是代理或网关返回了非 JSON 页面") from None
        except Exception as error:
            status = getattr(response, "status_code", 0)
            raise SharedError(f"Telegram Bot {method} 响应解析失败（HTTP {status}，{type(error).__name__}）") from None
        if not isinstance(data, dict):
            status = getattr(response, "status_code", 0)
            raise SharedError(f"Telegram Bot {method} 响应格式无效（HTTP {status}）")
        if not data.get("ok"):
            parameters = data.get("parameters")
            retry = parameters.get("retry_after") if isinstance(parameters, dict) else None
            try:
                retry_seconds = min(max(int(retry), 1), 86400) if retry else 0
            except (TypeError, ValueError):
                retry_seconds = 0
            if retry_seconds:
                self.store.set_meta("retry_at", time.time() + retry_seconds)
            try:
                error_code = int(data.get("error_code") or getattr(response, "status_code", 0) or 0)
            except (TypeError, ValueError):
                error_code = 0
            if error_code == 401:
                reason = "Bot Token 无效或已撤销"
            elif error_code == 409:
                reason = "同一 Bot 可能已有其他 getUpdates 接收器，或 Webhook 尚未关闭"
            elif error_code == 429:
                reason = f"Telegram 限流{f'，约 {retry_seconds} 秒后重试' if retry_seconds else ''}"
            else:
                reason = "Telegram API 拒绝请求"
            failure = SharedError(f"Telegram Bot {method} 请求未确认（{error_code}）：{reason}")
            if retry_seconds:
                failure.retry_after = retry_seconds
            raise failure
        return data.get("result")

    def start(self):
        self.thread = threading.Thread(target=self.run, daemon=True, name="ResourceFlowCoordinator")
        self.thread.start()

    def stop(self):
        self.stop_event.set()
        if self.thread:
            self.thread.join(timeout=50)
            if self.thread.is_alive():
                raise SharedError("协调线程尚未退出，暂不重启另一个接收器")

    def run(self):
        import fcntl
        lock_path = self.store.path.with_suffix(".lock")
        descriptor = os.open(lock_path, os.O_CREAT | os.O_RDWR, 0o600)
        try:
            try:
                fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                self.last_error = "同一数据库已有协调接收器运行"
                return
            verified = False
            while not self.stop_event.is_set():
                try:
                    retry_at = self.store.meta("retry_at", 0)
                    if retry_at > time.time():
                        self._wait_retry(min(retry_at - time.time(), 30))
                        continue
                    if not verified:
                        me = self.call("getMe", {})
                        if str(me.get("username", "")).lower() != self.username:
                            raise SharedError("Bot Token 与协调 Bot 用户名不一致")
                        if (self.call("getWebhookInfo", {}) or {}).get("url"):
                            raise SharedError("此 Bot 已设置 Webhook，请使用独立的协调 Bot")
                        verified = True
                        self.ready_event.set()
                    self.poll_once()
                    self.last_ok = time.time()
                    self._record_success()
                except Exception as error:
                    self._wait_retry(self._record_failure(error))
        finally:
            fcntl.flock(descriptor, fcntl.LOCK_UN)
            os.close(descriptor)

    def poll_once(self):
        updates = self.call("getUpdates", {
            "offset": int(self.store.meta("offset", 0)), "timeout": 25, "limit": 50,
            "allowed_updates": ["message"],
        }) or []
        for update in updates:
            if self.stop_event.is_set():
                return
            message = update.get("message") or {}
            sender = (message.get("from") or {}).get("id")
            chat = message.get("chat") or {}
            if sender in self.allowed_users and chat.get("type") == "private" and chat.get("id") == sender:
                text = message.get("text", "")
                if text.startswith("RFQ1 "):
                    try:
                        response = self.store.accept_part(sender, text)
                    except SharedError:
                        response = None
                    for part in response or []:
                        wait = self._sent_at.get(sender, 0) + 1.1 - time.monotonic()
                        if wait > 0 and self.stop_event.wait(wait):
                            return
                        self.call("sendMessage", {"chat_id": sender, "text": part,
                                                  "disable_web_page_preview": True})
                        self._sent_at[sender] = time.monotonic()
            # Failed sends never advance this cursor; replay is idempotent after restart.
            self.store.set_meta("offset", int(update["update_id"]) + 1)
