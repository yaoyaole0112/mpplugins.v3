"""Download admission and conservative recovery for cross-instance arbitration."""

import copy
import hashlib
import math
from pathlib import Path
import re
import sqlite3
import threading
import time
import uuid
from types import SimpleNamespace

from app import schemas
from app.runtime.thread import ThreadHelper
from app.schemas import NotificationType
from app.sdk.logging import logger
from app.sdk.media import MetaInfo
from app.sdk.services import DownloaderHelper
from app.modules.themoviedb.tmdbapi import TmdbApi

from .active_dedup import download_files, paths_agree
from .channel_dedup import candidate_file_specs, normalize_specs, parse_torrent_files
from .models import LOCAL_SLOW_DOWNLOAD_DEFAULTS, ChannelDedupSettingsPayload, LocalApprovalReleaseConfirmPayload
from .record_search import (
    filename_display_title, matches_media_type, matches_owner, matches_record, record_display_title,
    record_owners, record_page, record_title_key,
)
from .resource_cache import (
    HIGH_RESOLUTION_PACK_WAIT, HIGH_RESOLUTION_WAIT, SYNC_VERSION,
    find_resource_conflict, is_2160p_downgrade, same_media_file, same_resource,
)
from .local_resource_store import LocalResourceStore
from .incremental_claim_store import IncrementalClaimStore
from .local_resource_history import (
    AUTHORITY_VERSION, HISTORY_RETENTION_DAYS, SITE_METADATA_VERSION, completion_rows, site_label,
)
from .local_approval_protocol import RULE_DEFAULTS, LocalApprovalError, digest, policy
from .priority_rules import PriorityRuleSnapshot, priority_detail_fields, selected_fingerprints


QB_FILE_RETRY_INTERVAL = 3
QB_FILE_RETRY_ATTEMPTS = 3
QB_FILE_RETRY_WINDOW = 18
QB_FILE_WAIT_MESSAGE = "QB 文件清单暂不可用，选集核验后自动启动"
QB_SPEED_OBSERVATION_MAX_GAP = 180
QB_SPEED_OBSERVATION_STATES = {"downloading", "stalleddl", "forceddl"}
SHARED_AUDIT_INTERVAL = 600
SHARED_AUDIT_RETRY_DELAY = 60
SHARED_AUDIT_BATCH_SIZE = 100
HISTORY_IMPORT_BATCH_SIZE = 100
PRIVATE_PEER_OFFLINE_SECONDS = 180
PRIORITY_FILTER_REASONS = {
    "同集同档位已有资源",
    "同集已有在途下载，暂不重复申请",
    "已选 MoviePilot 优先级规则组均不适用于当前媒体类型/类别",
    "历史记录缺少相同版本的优先级证据，暂不重复下载",
    "历史记录缺少原始规则评估资料，保留原占位",
    "同集历史重评本轮预算已用尽，下轮继续",
    "历史资源按新规则评估失败，保留原占位",
    "历史资源在新规则下未命中，保留原占位",
    "历史资源的新规则评估证据无效，保留原占位",
    "本机规则 MoviePilot 媒体类型与候选身份不一致",
    "本机规则返回的 MoviePilot 优先级证据无效",
    "本机规则未能评估 MoviePilot 优先级",
    "缺少媒体分类上下文",
    "规范媒体类别无效",
}
PRIORITY_FILTER_REASON_PREFIXES = (
    "未命中适用于该媒体类型/类别的已选 MoviePilot 优先级规则",
    "未命中所选 MoviePilot 优先级规则",
    "本批同集仅保留最高优先级",
    "本批同集同档 P",
    "MoviePilot 优先级规则评估失败",
    "媒体类型无效：",
    "媒体分类上下文无效（",
)


def is_priority_filter_reason(reason):
    return isinstance(reason, str) and (
        reason in PRIORITY_FILTER_REASONS
        or reason.startswith(PRIORITY_FILTER_REASON_PREFIXES)
        or (reason.startswith("同集已有 P") and reason.endswith("未达到更高优先级"))
    )


class LocalApprovalMixin:
    def _local_approval_slow_download_reason(self, entry, torrent):
        """Measure actual bytes transferred over a complete, regularly observed window."""
        minutes = getattr(self, "_local_slow_download_minutes",
                          LOCAL_SLOW_DOWNLOAD_DEFAULTS["local_slow_download_minutes"])
        minimum = getattr(self, "_local_min_download_kib_s",
                          LOCAL_SLOW_DOWNLOAD_DEFAULTS["local_min_download_kib_s"])
        observed = getattr(self, "_local_approval_speed_observations", None)
        if observed is None:
            observed = self._local_approval_speed_observations = {}
        request_id = entry["request_id"]
        downloaded = torrent.get("downloaded") if isinstance(torrent, dict) else None
        state = str(torrent.get("state") or "").casefold() if isinstance(torrent, dict) else ""
        if not minimum or state not in QB_SPEED_OBSERVATION_STATES or type(downloaded) is not int or downloaded < 0:
            observed.pop(request_id, None)
            return None
        now = time.monotonic()
        policy = (minutes, minimum)
        previous = observed.get(request_id)
        old_policy, started, initial_bytes, last_seen, last_bytes = previous or (None, now, downloaded, now, downloaded)
        if (policy != old_policy or downloaded < last_bytes
                or not 0 <= now - last_seen <= QB_SPEED_OBSERVATION_MAX_GAP):
            observed[request_id] = (policy, now, downloaded, now, downloaded)
            return None
        elapsed = now - started
        if elapsed < minutes * 60:
            observed[request_id] = (policy, started, initial_bytes, now, downloaded)
            return None
        observed[request_id] = (policy, now, downloaded, now, downloaded)
        average = (downloaded - initial_bytes) / elapsed / 1024
        if average < minimum:
            return f"观察 {elapsed / 60:.1f} 分钟，平均下载速度 {average:.1f} KiB/s，低于阈值 {minimum} KiB/s"
        return None

    def _forget_local_approval_speed_observation(self, entry):
        getattr(self, "_local_approval_speed_observations", {}).pop(entry.get("request_id"), None)

    _local_approval_legacy_namespace = ""

    def _local_approval_rules(self):
        rules = dict(RULE_DEFAULTS)
        rules["unknown_policy"] = getattr(self, "_channel_dedup_unknown_policy", "exclude")
        return rules

    def _local_approval_policy(self):
        priority_groups = getattr(self, "_channel_dedup_priority_groups", {})
        store = getattr(self, "_local_approval_store", None)
        if isinstance(getattr(store, "policy", None), dict):
            return store.policy
        try:
            fingerprints = selected_fingerprints(priority_groups) if priority_groups else {}
        except Exception as error:
            raise LocalApprovalError(f"本机 MoviePilot 优先级规则组不可用：{type(error).__name__}") from None
        return policy(
            self._channel_dedup_attributes, self._channel_dedup_size_tolerance_pct, self._local_approval_rules(),
            getattr(self, "_channel_dedup_identity_aliases", {}),
            getattr(self, "_channel_dedup_movie_identity_aliases", {}),
            priority_groups, fingerprints,
            getattr(self, "_channel_dedup_priority_modes", {}),
            priority_detail_fields(priority_groups) if priority_groups else [],
        )

    def _sync_local_approval_policy(self):
        self._ensure_local_approval_worker()
        self._local_approval_store.refresh_priority_policy(force=True)

    def _filter_local_approval_record_cache(self, candidates, title):
        if not candidates:
            return candidates, []
        if getattr(self, "_channel_dedup_priority_groups", {}):
            return candidates, []
        try:
            self._ensure_local_approval_worker()
            available, blocked = self._local_approval_store.filter_duplicates(candidates)
        except (sqlite3.Error, KeyError, TypeError, ValueError) as error:
            logger.warning(f"本机资源记录对比不可用：{error}；暂缓新增下载")
            return candidates, []
        for candidate, row in blocked:
            episodes = ",".join(f"{episode:02d}" for episode in candidate["episodes"])
            scope = f"S{candidate['season']:02d}E{episodes}" if candidate["media_type"] == "tv" else "电影"
            reason = row.get("_match_reason", "同规格已占位或已完成")
            id_source = "豆瓣" if candidate.get("media_source") == "douban" else "TMDB"
            media_id = candidate.get("media_id") or candidate.get("tmdb_id") or "?"
            logger.info(f"本机资源记录命中 {title}：{id_source} {media_id} · {scope}；"
                        f"原因：{reason}；下载方：{row['label']}；状态 {row['state']}；"
                        f"占位 {row['id']}，不发送占位申请")
        return available, blocked

    def _local_resource_history_rows(self):
        records = [*getattr(self, "_resource_ledger", {}).values(),
                   *getattr(self, "_local_approval_completed_outbox", {}).values()]
        changed = False
        with self._local_approval_lock:
            torrent_history = {}
            for entry in getattr(self, "_local_approval_claims", {}).values():
                completed = set(entry.get("done", [])) | set(entry.get("observed_completed", []))
                if not completed:
                    continue
                name = self._local_approval_historical_site(entry, torrent_history)
                for row in entry.get("files", []):
                    if row.get("id") not in completed or row.get("id") not in entry.get("approved", {}):
                        continue
                    times = entry.setdefault("file_completed_at", {})
                    if row["id"] not in times:
                        times[row["id"]] = entry.get("completed_at") or entry.get("updated") or entry.get("created")
                        changed = True
                    records.append({
                        **row, "evidence_source": "completed", "remembered_at": times[row["id"]],
                        "site_name": name,
                        "original_claim": entry["approved"][row["id"]],
                        "original_request": entry["request_id"], "original_file": row["id"],
                    })
            if changed:
                self._save_shared()
        cutoff = time.time() - HISTORY_RETENTION_DAYS * 24 * 60 * 60
        recent_records = []
        for record in records:
            if not isinstance(record, dict) or record.get("evidence_source") != "completed":
                continue
            timestamp = record.get("remembered_at", record.get("updated", 0))
            if (type(timestamp) in {int, float} and math.isfinite(timestamp)
                    and cutoff <= timestamp <= time.time() + 300):
                recent_records.append(record)
        return completion_rows(
            recent_records, self._channel_dedup_attributes or [],
            allow_missing_linked=getattr(self, "_channel_dedup_unknown_policy", "exclude") == "allow",
        )

    def _sync_local_resource_history(self, store=None):
        """Seed verified local completion history into this instance's admission ledger."""
        if store is None:
            self._ensure_local_approval_worker()
            store = self._local_approval_store
        response = store.authority()
        scope = digest([self._local_approval_legacy_namespace.lower(), self._local_approval_settings.group,
                        response["authority_id"], self._local_resource_history_policy_scope(),
                        self._local_approval_instance_id])
        progress = getattr(self, "_local_resource_history", {})
        previous = digest({key: value for key, value in progress.items() if key != "last_sync_at"})
        if progress.get("scope") != scope:
            progress = self._local_resource_history = {"scope": scope, "acknowledged": {},
                                               "repair": progress.get("repair", "")}
        rows, skipped = self._local_resource_history_rows()
        current_ids = {row["id"] for row in rows}
        progress["acknowledged"] = {
            key: value for key, value in progress.get("acknowledged", {}).items()
            if key in current_ids
        }
        progress["acknowledged_sites"] = {
            key: value for key, value in progress.get("acknowledged_sites", {}).items()
            if key in current_ids
        }
        progress["ignored"] = {
            key: value for key, value in progress.get("ignored", {}).items()
            if key in current_ids
        }
        progress["unverified"] = skipped
        supports_site = response.get("site_metadata_version") == SITE_METADATA_VERSION
        acknowledged_sites = progress.get("acknowledged_sites") or {}
        waiting = [row for row in rows if row["id"] not in progress["acknowledged"]
                   and row["id"] not in progress["ignored"]
                   or supports_site and row.get("site_name")
                   and row["id"] not in acknowledged_sites
                   and row["id"] not in progress["ignored"]]
        progress["pending"] = len(waiting)
        for start in range(0, len(waiting), HISTORY_IMPORT_BATCH_SIZE):
            batch = waiting[start:start + HISTORY_IMPORT_BATCH_SIZE]
            result = store.seed_completed(
                self._local_approval_instance_id, self._local_approval_settings.instance_label, batch,
            )
            imported = result.get("imported")
            ignored = result.get("skipped") or []
            batch_ids = {row["id"] for row in batch}
            imported_rows = imported if isinstance(imported, list) else []
            ignored_rows = ignored if isinstance(ignored, list) else []
            imported_ids = {row.get("id") for row in imported_rows if isinstance(row, dict)}
            ignored_ids = {row.get("id") for row in ignored_rows if isinstance(row, dict)}
            invalid_claims = sum(
                not isinstance(row, dict)
                or not re.fullmatch(r"[a-f0-9]{32}", str(row.get("claim", "")))
                for row in imported_rows
            )
            if (not isinstance(imported, list) or not isinstance(ignored, list)
                    or imported_ids & ignored_ids or imported_ids | ignored_ids != batch_ids
                    or invalid_claims):
                missing = batch_ids - imported_ids - ignored_ids
                extra = (imported_ids | ignored_ids) - batch_ids
                raise LocalApprovalError(
                    "历史完成证据回执不完整，暂缓新增下载"
                    f"（本批 {len(batch)} 条，导入 {len(imported_ids)} 条，跳过 {len(ignored_ids)} 条，"
                    f"缺失 {len(missing)} 条，重复 {len(imported_ids & ignored_ids)} 条，"
                    f"多余 {len(extra)} 条，无效 claim {invalid_claims} 条）"
                )
            progress["acknowledged"].update({row["id"]: row["claim"] for row in imported})
            progress["ignored"].update({
                row["id"]: str(row.get("reason") or "历史证据无法核验")[:160]
                for row in ignored
            })
            if supports_site:
                acknowledged_sites.update({
                    row["id"]: True for row in batch
                    if row.get("site_name") and row["id"] in imported_ids
                })
                progress["acknowledged_sites"] = acknowledged_sites
            progress["pending"] -= len(batch)
            self.save_data("local_resource_history", progress)
        progress["last_sync_at"] = time.time()
        self._local_resource_history = progress
        if waiting or previous != digest({key: value for key, value in progress.items() if key != "last_sync_at"}):
            self.save_data("local_resource_history", progress)

    def _local_resource_history_policy_scope(self):
        # MP priority edits do not change completion evidence or its acknowledgement.
        return digest({
            key: value for key, value in self._local_approval_policy().items()
            if key not in {
                "revision", "priority_group_fingerprints", "priority_detail_fields",
            }
        })

    def _local_approval_priority_evidence(self, row):
        entry = getattr(self, "_local_approval_claims", {}).get(row["request_id"])
        if not entry or row["instance"] != self._local_approval_instance_id:
            return None
        body = entry.get("body") or {}
        file = next((file for file in body.get("files", []) if file.get("id") == row["file_id"]), None)
        if not file or not file.get("priority_context") or not body.get("priority_torrent"):
            return None
        file = {**file, "specs": {
            **file.get("specs", {}),
            **({"size": row["specs"]["size"]} if row.get("specs", {}).get("size") else {}),
        }}
        return {"file": file, "torrent": body["priority_torrent"], "revision": body.get("revision")}

    def _local_approval_approved_paths(self, task, torrent_hash):
        with self._local_approval_lock:
            return {item["path"] for entry in self._local_approval_claims.values()
                    if entry["hash"] == torrent_hash and entry["downloader"] == task.downloader
                    for item in entry.get("files", []) if item["id"] in entry.get("approved", {})}

    def _capture_local_approval_completed(self, task, torrent_hash, records):
        """Keep a durable outbox only for verified completed files lacking an approval."""
        with self._local_approval_lock:
            approved_paths = self._local_approval_approved_paths(task, torrent_hash)
            outbox = dict(getattr(self, "_local_approval_completed_outbox", {}))
            name = self._local_approval_request_site({}, {}, task=task)
            for row in records:
                if any(paths_agree(row["path"], path) for path in approved_paths):
                    continue
                value = {**copy.deepcopy(row), "evidence_source": "completed"}
                key = digest(value)
                if key not in outbox:
                    outbox[key] = {**value, "remembered_at": time.time()}
                if name and not outbox[key].get("site_name"):
                    outbox[key] = {**outbox[key], "site_name": name}
            self._local_approval_completed_outbox = outbox
            self.save_data("local_completed_outbox", outbox)

    def _audit_local_approval_links(self, force=False, full=False):
        now = time.time()
        retry_at = getattr(self, "_local_approval_audit_retry_at", 0)
        if now < retry_at and not full:
            if force:
                raise LocalApprovalError("本机审批账本繁忙，核验冷却中，本次暂缓")
            return
        if (force and not full and getattr(self, "_local_approval_integrity_error", "")
                and now - getattr(self, "_local_approval_audit_at", 0) < SHARED_AUDIT_RETRY_DELAY):
            raise LocalApprovalError(self._local_approval_integrity_error)
        if not force and not full and now - getattr(self, "_local_approval_audit_at", 0) < SHARED_AUDIT_INTERVAL:
            return
        requested, owners = [], {}
        for entry in self._local_approval_claims.values():
            terminal = entry.get("phase") in {"completed", "released", "rejected"}
            if not full and terminal and not entry.get("integrity_error"):
                continue
            for file_id, claim in entry.get("approved", {}).items():
                requested.append({"claim": claim, "request_id": entry["request_id"], "file_id": file_id})
                owners[claim] = entry
        total = len(requested)
        if not full and total > SHARED_AUDIT_BATCH_SIZE:
            start = getattr(self, "_local_approval_audit_cursor", 0) % total
            requested = (requested[start:start + SHARED_AUDIT_BATCH_SIZE]
                         + requested[:max(0, start + SHARED_AUDIT_BATCH_SIZE - total)])
            self._local_approval_audit_cursor = (start + len(requested)) % total
        elif not full:
            self._local_approval_audit_cursor = 0
        if not requested:
            self._local_approval_audit_at = now
            self._local_approval_audit_retry_at = 0
            return
        logger.info(
            f"共享占位核验：本轮检查 {len(requested)} / {total} 条关联"
            f"{'（完整核验）' if full else '（分批轮转）' if total > len(requested) else ''}"
        )
        try:
            for start in range(0, len(requested), SHARED_AUDIT_BATCH_SIZE):
                batch = requested[start:start + SHARED_AUDIT_BATCH_SIZE]
                response = self._local_approval_exchange(uuid.uuid4().hex, {"op": "inspect", "claims": batch})
                states = response.get("claims")
                if (not isinstance(states, list) or len(states) != len(batch)
                        or {item.get("claim") for item in states} != {item["claim"] for item in batch}):
                    raise LocalApprovalError("共享占位核验回复不完整，暂缓新增下载")
                for item in states:
                    entry = owners[item["claim"]]
                    file_id = next(key for key, claim in entry["approved"].items() if claim == item["claim"])
                    expected = ("completed" if file_id in entry.get("done", []) else
                                "released" if entry["phase"] == "released" else None)
                    if (item["state"] == "released" and entry["phase"] != "released"
                            and str(entry.get("release_reason") or "").startswith("高优先级资源已完成")):
                        entry.update(
                            phase="released",
                            error=entry.get("release_reason", ""),
                            updated=max(entry.get("updated", 0), now),
                        )
                        expected = "released"
                    if (item["state"] == "missing" or expected and item["state"] != expected
                            or item["state"] == "released" and entry["phase"] != "released"):
                        entry["integrity_error"] = "共享占位缺失或状态不一致，等待核验；不会重新申请"
                    elif item["state"] not in {"reserved", "queued", "completed", "released"}:
                        raise LocalApprovalError("共享占位状态无效")
                    else:
                        entry.pop("integrity_error", None)
                        if item["state"] == "completed":
                            entry["done"] = sorted(set(entry.get("done", [])) | {file_id})
        except LocalApprovalError:
            self._local_approval_audit_retry_at = time.time() + SHARED_AUDIT_RETRY_DELAY
            raise
        self._local_approval_audit_at = time.time()
        self._local_approval_audit_retry_at = 0
        unresolved = sum(bool(entry.get("integrity_error")) for entry in self._local_approval_claims.values())
        self._local_approval_integrity_error = f"共享占位关联异常 {unresolved} 个，暂缓新增下载" if unresolved else ""
        if unresolved:
            self._local_approval_audit_retry_at = time.time() + SHARED_AUDIT_RETRY_DELAY
        self._save_shared()
        if unresolved:
            # Force a replay of confirmed completion evidence on the next attempt.
            self._local_resource_history = {"repair": uuid.uuid4().hex}
            self.save_data("local_resource_history", self._local_resource_history)
            raise LocalApprovalError(self._local_approval_integrity_error)

    def update_channel_dedup_settings(self, payload: ChannelDedupSettingsPayload) -> schemas.Response:
        with getattr(self, "_local_approval_rpc_lock", threading.RLock()):
            store = getattr(self, "_local_approval_store", None)
            payload = payload.model_copy(update={
                "inflight_enabled": True, "pack_dedup_enabled": True, "prefer_2160p": True,
                "pack_policy": "partial", "identity_policy": "defer",
            })
            fields = {
                "attributes": list(self._channel_dedup_attributes),
                "size_tolerance_pct": self._channel_dedup_size_tolerance_pct,
                "identity_aliases": dict(getattr(self, "_channel_dedup_identity_aliases", {})),
                "movie_identity_aliases": dict(getattr(self, "_channel_dedup_movie_identity_aliases", {})),
                "priority_groups": dict(getattr(self, "_channel_dedup_priority_groups", {})),
                "priority_modes": dict(getattr(self, "_channel_dedup_priority_modes", {})),
                **self._local_approval_rules(),
            }
            changed = any(getattr(payload, key) != value for key, value in fields.items()
                          if key in payload.model_fields_set)
            payload = payload.model_copy(update={
                key: getattr(payload, key) if key in payload.model_fields_set else value
                for key, value in fields.items()
            })
            try:
                response = self._update_resource_dedup_settings(payload)
                if response.success and changed:
                    self._local_approval_policy_changed()
                return response
            finally:
                pass

    def poll_channel_messages(self, force=False):
        return None

    def request_channel_dedup_poll(self) -> schemas.Response:
        return schemas.Response(success=False, message="站点资源下载不读取频道，请使用本地资源审批")

    def request_local_approval_reconcile(self) -> schemas.Response:
        from app.runtime.thread import ThreadHelper
        ThreadHelper().submit(self.reconcile_local_approval_claims)
        return schemas.Response(success=True, message="已提交共享申请核验")

    def confirm_local_approval_release(self, payload: LocalApprovalReleaseConfirmPayload) -> schemas.Response:
        """Release an unresolved reservation only after an explicit request and a successful absence check."""
        request_id = payload.request_id
        if not self._local_approval_rpc_lock.acquire(blocking=False):
            return schemas.Response(success=False, message="共享状态正在核验，请稍后重试")
        try:
            with self._local_approval_lock:
                entry = self._local_approval_claims.get(request_id)
                if not entry:
                    return schemas.Response(success=False, message="未找到对应的本机共享申请")
                if entry.get("phase") != "uncertain":
                    if entry.get("phase") in {"completed", "released", "rejected"}:
                        return schemas.Response(success=False, message="该申请已结束，无需再次释放")
                    return schemas.Response(success=False, message="仅待核验申请可人工释放，请先执行共享申请核验")
                remaining = [
                    claim for file_id, claim in entry.get("approved", {}).items()
                    if file_id not in entry.get("done", [])
                ]
                if not remaining:
                    return schemas.Response(success=False, message="该申请没有未完成的共享占位")
                service = DownloaderHelper().get_service(name=entry["downloader"])
                if not service or not service.instance:
                    return schemas.Response(success=False, message="下载器不可用，未释放占位")
                try:
                    torrents, query_error = service.instance.get_torrents(ids=[entry["hash"]])
                except Exception as error:
                    logger.warning(f"人工确认释放查询下载器失败 {entry.get('title', '')}：{error}")
                    return schemas.Response(success=False, message="下载器查询失败，未释放占位")
                if query_error or torrents is None:
                    return schemas.Response(success=False, message="下载器查询失败，未释放占位")
                if torrents:
                    return schemas.Response(success=False, message="下载器仍存在该种子任务，未释放占位")
                self._local_approval_update(
                    entry,
                    [{"claim": claim, "state": "released"} for claim in remaining],
                    absent=True,
                )
                reason = "用户确认任务已移除；下载器复核未发现该 Hash，未完成文件占位已释放"
                self._local_approval_phase(entry, "released", release_reason=reason, error="")
                try:
                    self._resume_priority_lowers(entry)
                except Exception as error:
                    logger.warning(f"人工释放后恢复低优先级任务失败 {entry.get('title', '')}：{error}")
                logger.info(
                    f"本地审批人工确认释放 {entry.get('title', '')}：申请 {request_id}；"
                    f"Hash {entry.get('hash')}；{reason}"
                )
                return schemas.Response(success=True, message="已确认下载器中不存在该任务并释放未完成占位")
        except LocalApprovalError as error:
            return schemas.Response(success=False, message=f"本机规则未确认释放，占位仍保留：{error}")
        finally:
            self._local_approval_rpc_lock.release()

    def _local_approval_policy_changed(self):
        with self._local_approval_rpc_lock:
            self._stop_local_approval()
            self._local_approval_stopping = False
            self._start_local_approval_worker()

    def _init_local_approval(self, config):
        self._local_approval_lock = getattr(self, "_local_approval_lock", threading.RLock())
        self._local_approval_rpc_lock = getattr(self, "_local_approval_rpc_lock", threading.RLock())
        self._local_approval_worker_lock = threading.RLock()
        self._local_approval_store = None
        self._local_approval_stopping = False
        self._local_approval_qb_file_retries = {}
        self._local_approval_transport_lock = threading.Lock()
        self._local_approval_worker_retry_at = 0
        self._local_approval_last_ok = None
        instance_id = self.get_data("local_resource_instance_id")
        if not isinstance(instance_id, str) or not re.fullmatch(r"[a-f0-9]{32}", instance_id):
            instance_id = uuid.uuid4().hex
            self.save_data("local_resource_instance_id", instance_id)
        self._local_approval_instance_id = instance_id
        self._local_approval_legacy_namespace = "resourcedownload"
        self._local_approval_settings = SimpleNamespace(
            enabled=True, group="local", instance_label="本机",
        )
        claim_store_path = Path(self.get_data_path()) / "local-approval-claims.sqlite3"
        legacy_claims = (
            None if IncrementalClaimStore.is_migrated(claim_store_path)
            else self.get_data("local_approval_claims") or {}
        )
        self._local_approval_claim_store = IncrementalClaimStore(claim_store_path, legacy_claims)
        self._local_approval_claims = self._local_approval_claim_store.load()
        self._local_approval_speed_observations = {}
        self._local_resource_history = self.get_data("local_resource_history") or {}
        self._local_approval_completed_outbox = self.get_data("local_completed_outbox") or {}
        self._local_approval_integrity_error = ""
        self._local_approval_audit_at = 0
        self._local_approval_audit_cursor = 0
        self._local_approval_audit_retry_at = 0
        self._local_approval_retry_at = 0
        self._local_approval_error = ""
        self._local_approval_probe = None
        self._start_local_approval_worker()

    def _start_local_approval_worker(self):
        lock = getattr(self, "_local_approval_worker_lock", None)
        if lock is None:
            lock = self._local_approval_worker_lock = threading.RLock()
        with lock:
            if getattr(self, "_local_approval_store", None) is not None:
                return
            self._start_local_approval_worker_locked()

    def _start_local_approval_worker_locked(self):
        phase = "账本初始化"
        try:
            store = LocalResourceStore(
                Path(self.get_data_path()) / "local-resource-ledger.sqlite3", self._local_approval_settings.group,
                self._channel_dedup_attributes, self._channel_dedup_size_tolerance_pct,
                self._local_approval_rules(), getattr(self, "_channel_dedup_identity_aliases", {}),
                getattr(self, "_channel_dedup_movie_identity_aliases", {}),
                getattr(self, "_channel_dedup_priority_groups", {}),
                selected_fingerprints(getattr(self, "_channel_dedup_priority_groups", {}))
                if getattr(self, "_channel_dedup_priority_groups", {}) else {},
                getattr(self, "_channel_dedup_priority_modes", {}),
                priority_loader=PriorityRuleSnapshot,
                priority_evidence_loader=self._local_approval_priority_evidence,
            )
            self._sync_local_resource_history(store=store)
        except Exception as error:
            self._local_approval_store = None
            self._local_approval_worker_retry_at = time.time() + 30
            detail = str(error).strip().replace("\n", " ")[:160]
            cause = f"{type(error).__name__}: {detail}" if detail else type(error).__name__
            self._local_approval_error = f"本机审批账本启动失败（{phase}：{cause}），30 秒后自动重试"
            return
        self._local_approval_store = store
        self._local_approval_worker_retry_at = 0
        self._local_approval_error = ""

    def _ensure_local_approval_worker(self):
        if self._local_approval_stopping:
            raise LocalApprovalError("本机审批账本正在停止或重启，暂缓新增下载")
        if not self._local_approval_store and time.time() >= self._local_approval_worker_retry_at:
            self._start_local_approval_worker()
        if self._local_approval_store:
            return
        raise LocalApprovalError(self._local_approval_error or "本机审批账本尚未就绪")

    def _stop_local_approval(self):
        self._local_approval_stopping = True
        self._local_approval_qb_file_retries = {}
        self._local_approval_store = None

    def _restart_local_approval_store(self):
        if not getattr(self, "_local_approval_store", None):
            return
        self._stop_local_approval()
        self._local_approval_stopping = False
        self._start_local_approval_worker()

    @staticmethod
    def _local_approval_saved_site(row):
        return site_label(row.get("site_name")) or site_label((row.get("body") or {}).get("site_name"))

    def _local_approval_historical_site(self, entry, histories):
        name = self._local_approval_saved_site(entry)
        task_id, torrent_hash = entry.get("task_id"), entry.get("hash")
        if name or not task_id or not torrent_hash:
            return name
        for kind in ("torrents", "archived"):
            key = (task_id, kind)
            if key not in histories:
                histories[key] = self._get_task_data(task_id, kind) or {}
            record = histories[key].get(torrent_hash) or {}
            if name := site_label(record.get("site_name")):
                return name
        return ""

    def _local_approval_request_site(self, row, sites, *, task=None):
        name = self._local_approval_saved_site(row)
        if name:
            return name
        if task is None:
            task = getattr(self, "_task_configs", {}).get(row.get("task_id"))
        site_id = getattr(task, "site_id", None)
        if site_id and site_id not in sites:
            sites[site_id] = site_label(self._get_site_name(site_id))
        return sites.get(site_id) or ""

    def _local_approval_request_status(self, row, titles=None, sites=None):
        files = row.get("files") or []
        approved = row.get("approved") or {}
        rejected = row.get("rejected") or []
        decisions = {item["id"]: item for item in rejected if isinstance(item, dict) and "id" in item}
        task = getattr(self, "_task_configs", {}).get(row.get("task_id"))
        phase = row["phase"]
        release_reason = row.get("release_reason", "")
        media_categories = sorted({
            str(item.get("media_category") or "").strip()
            for item in files if isinstance(item, dict) and item.get("media_category")
        }, key=str.casefold)
        if phase == "released" and not release_reason:
            release_reason = (row.get("slow_cancel_reason") or row.get("timeout_reason")
                              or row.get("error") or "旧版本记录未保存具体释放原因，无法追溯")
        if phase == "awaiting_start" and row.get("selection_pending") and row.get("qb_file_list_pending"):
            phase = "awaiting_qb_files"
        priority_filtered = (
            phase == "rejected"
            and not approved
            and bool(rejected)
            and all(isinstance(item, dict) and is_priority_filter_reason(item.get("reason"))
                    for item in rejected)
            # Whole-pack rejection lists only the files that caused it.
            and ((row.get("body") or {}).get("pack_policy") == "exclude"
                 or (files and all(item.get("id") in decisions for item in files)))
        )
        return {
            "request_id": row["request_id"], "title": row["title"], "phase": phase,
            "priority_filtered": bool(priority_filtered),
            "task_id": row["task_id"], "task_name": row.get("task_name") or getattr(task, "name", None),
            "site_name": self._local_approval_request_site(row, sites if sites is not None else {}),
            "media_category": "、".join(media_categories),
            "download_owners": sorted({
                *([getattr(getattr(self, "_local_approval_settings", None), "instance_label", "")]
                  if approved else []),
                *(item.get("owner", "") for item in rejected if isinstance(item, dict) and item.get("owner")),
            }),
            "downloader": row.get("downloader"), "created": row.get("created"), "updated": row.get("updated"),
            "download_started_at": row.get("download_started_at"),
            "timeout_at": row.get("timeout_at"), "timeout_reason": row.get("timeout_reason", ""),
            "slow_cancel_at": row.get("slow_cancel_at"), "slow_cancel_reason": row.get("slow_cancel_reason", ""),
            "release_reason": release_reason,
            "error": "" if row["phase"] == "rejected" and any(item.get("reason") for item in decisions.values())
            else row.get("error", ""),
            "approved": len(approved), "rejected": rejected,
            "integrity_error": row.get("integrity_error", ""),
            "file_count": len(files), "completed": len(row.get("done") or []),
            "files": [{**{key: item.get(key) for key in
                         ("id", "path", "media_type", "tmdb_id", "media_source", "media_id",
                         "season", "episodes", "media_category", "priority_group", "priority_order",
                          "priority_level", "priority_fingerprint", "arbitration_mode",
                          "upgrade_parent_claim")},
                       "media_title": record_display_title(item, titles or {}, row["title"]),
                       "specs": normalize_specs(item.get("specs") or {}),
                       "decision": "approved" if item.get("id") in approved else
                       "rejected" if item.get("id") in decisions else
                       "not_approved" if row["phase"] == "rejected" else "pending",
                       "reason": decisions.get(item.get("id"), {}).get("reason", ""),
                       "owner": decisions.get(item.get("id"), {}).get("owner", "")}
                      for item in files],
            "claim_links": list(approved.values()),
        }

    def get_local_approval_status(self) -> schemas.Response:
        store = getattr(self, "_local_approval_store", None)
        claims = list(getattr(self, "_local_approval_claims", {}).values())
        sites = {}
        return schemas.Response(success=True, data={
            "enabled": True, "local_only": True,
            "group": self._local_approval_settings.group,
            "instance_id": self._local_approval_instance_id,
            "instance_label": self._local_approval_settings.instance_label,
            "authority_id": store.authority()["authority_id"] if store else "",
            "last_error": self._local_approval_error,
            "last_ok": self._local_approval_last_ok,
            "policy": self._local_approval_policy()
            if (self._channel_dedup_attributes
                or getattr(self, "_channel_dedup_priority_groups", {})) else None,
            "requests": [self._local_approval_request_status(row, sites=sites)
                         for row in sorted(
                             (row for row in claims
                              if (row.get("created") or 0) >= time.time() - 5 * 24 * 60 * 60),
                             key=lambda row: row.get("updated", 0), reverse=True,
                         )[:100]],
            "records": self._local_approval_store.recent() if self._local_approval_store else [],
            "integrity_error": getattr(self, "_local_approval_integrity_error", ""),
        })

    def get_local_approval_records(self, kind: str = "requests", query: str = "", status: str = "",
                                   page: int = 1, page_size: int = 20, media_type: str = "",
                                   owner: str = "", hide_priority: bool = False,
                                   site: str = "", category: str = "") -> schemas.Response:
        if kind not in {"requests", "records"}:
            return schemas.Response(success=False, message="无效的记录类别")
        if kind == "records":
            try:
                self._ensure_local_approval_worker()
                data = self._local_approval_store.search_records(query, status, page, page_size, media_type, owner)
                all_rows = []
                if site or category:
                    all_page = 1
                    while True:
                        all_data = self._local_approval_store.search_records("", "", all_page, 100)
                        all_rows.extend(all_data.get("items", []))
                        if all_page * all_data.get("page_size", 100) >= all_data.get("total", 0):
                            break
                        all_page += 1
                    filtered = [
                        row for row in all_rows
                        if (not site or row.get("site_name") == site)
                        and (not category or row.get("media_category") == category)
                        and (not status or row.get("state") == status)
                        and (not media_type or row.get("media_type") == media_type)
                        and matches_record(row, query)
                    ]
                    data = record_page(filtered, page, page_size)
                filter_options = self._local_approval_store.filter_options()
            except (LocalApprovalError, sqlite3.Error) as error:
                return schemas.Response(success=False, message=f"本机资源记录暂不可用：{error}")
        else:
            titles = self._resource_display_titles()
            sites = {}
            with self._local_approval_lock:
                rows = [self._local_approval_request_status(row, titles, sites) for row in self._local_approval_claims.values()]
            all_rows = list(rows)
            owners = set()
            filtered = []
            history_cutoff = time.time() - 5 * 24 * 60 * 60
            for row in rows:
                owners.update(record_owners(row))
                if (row.get("created") or 0) < history_cutoff:
                    continue
                if kind == "requests" and hide_priority and row.get("priority_filtered"):
                    continue
                phase = row.get("phase")
                matches_status = (not status or phase == status
                                  or status == "queued" and phase == "awaiting_start")
                if (matches_status and matches_media_type(row, media_type)
                        and matches_owner(row, owner) and matches_record(row, query)
                        and (not site or row.get("site_name") == site)
                        and (not category or category in {
                            value.strip() for value in str(row.get("media_category") or "").split("、")
                        })):
                    filtered.append(row)
            rows = filtered
            rows.sort(key=lambda row: (-(row.get("created") or 0), row["request_id"]))
            data = {**record_page(rows, page, page_size), "owners": sorted(owners, key=str.casefold)}
            all_rows = [
                row for row in all_rows if (row.get("created") or 0) >= history_cutoff
            ]
        display = self._local_approval_record_display_page(data, kind)
        display["sites"] = filter_options.get("sites", []) if kind == "records" else sorted({
            str(row.get("site_name") or "").strip()
            for row in all_rows if row.get("site_name")
        }, key=str.casefold)
        display["categories"] = filter_options.get("categories", []) if kind == "records" else sorted({
            category_value.strip()
            for row in all_rows
            for category_value in str(row.get("media_category") or "").split("、")
            if category_value.strip()
        }, key=str.casefold)
        return schemas.Response(success=True, data=display)

    def get_local_resource_versions(self) -> schemas.Response:
        try:
            self._ensure_local_approval_worker()
            records = self._local_approval_store.recent(limit=5000, days=HISTORY_RETENTION_DAYS)
        except (LocalApprovalError, sqlite3.Error) as error:
            return schemas.Response(success=False, message=f"资源版本汇总暂不可用：{error}")
        return schemas.Response(success=True, data={"items": records})

    get_local_approval_status = get_local_approval_status
    get_local_approval_records = get_local_approval_records

    def _local_approval_record_display_page(self, data, kind):
        def display_title(row, torrent_title):
            if name := record_display_title(row, {}, torrent_title):
                return {**row, "media_title": name}
            # Parse only the visible page, without performing TMDB lookups while listing history.
            for value in (row.get("path"), torrent_title):
                if (isinstance(value, str) and value and (name := MetaInfo(value.rsplit("/", 1)[-1]).name)
                        and any(char.isalpha() for char in name)):
                    return {**row, "media_title": name[:120]}
            return row

        if kind == "requests":
            return {**data, "items": [{**row, "files": [display_title(item, row["title"]) for item in row["files"]]}
                                      for row in data["items"]]}
        sites = {}
        claims = getattr(self, "_local_approval_claims", {})
        request_files = {}
        claim_files = {}
        for request_id, entry in claims.items():
            files_by_id = {
                file.get("id"): file for file in entry.get("files") or []
                if isinstance(file, dict) and file.get("id")
            }
            for file_id, claim_id in (entry.get("approved") or {}).items():
                source = files_by_id.get(file_id)
                if not isinstance(source, dict):
                    continue
                request_files[(request_id, file_id)] = source
                if isinstance(claim_id, str):
                    claim_files[claim_id] = source
        items = []
        for row in data["items"]:
            item = display_title(row, row.get("title"))
            entry = claims.get(row.get("request_id"))
            source = request_files.get((row.get("request_id"), row.get("file_id")))
            if source is None:
                source = claim_files.get(row.get("id"))
            source_specs = source.get("specs") if isinstance(source, dict) else None
            specs = dict(item.get("specs") or {})
            if isinstance(source_specs, dict):
                for key in ("resolution", "effects", "size"):
                    if specs.get(key) in (None, "") and source_specs.get(key) not in (None, ""):
                        specs[key] = source_specs[key]
            if specs.get("effects") in (None, ""):
                # Match the candidate parser's naming convention for legacy rows.
                parsed = candidate_file_specs("", None, row.get("title") or "", "")
                if parsed and parsed[0].get("effects"):
                    specs["effects"] = parsed[0]["effects"]
            if specs != (item.get("specs") or {}):
                item = {**item, "specs": normalize_specs(specs)}
            if not item.get("site_name") and entry and row["id"] in (entry.get("approved") or {}).values():
                item = {**item, "site_name": self._local_approval_request_site(entry, sites)}
            items.append(item)
        return {**data, "items": items}

    def _check_local_approval_available(self):
        if self._local_approval_stopping:
            raise LocalApprovalError("本机审批账本正在停止或重启")
        self._ensure_local_approval_worker()

    def _local_approval_exchange(self, request_id, value):
        with self._local_approval_transport_lock:
            self._check_local_approval_available()
            try:
                body = {
                    "v": 1, "group": self._local_approval_settings.group,
                    "instance": self._local_approval_instance_id,
                    "label": self._local_approval_settings.instance_label,
                    **value,
                }
                result = self._local_approval_store.handle(1, request_id, body)
                if not result.get("ok"):
                    error = LocalApprovalError(str(result.get("error") or "本机审批拒绝该申请")[:240])
                    error.policy = result.get("policy")
                    error.policy_changed = bool(result.get("policy_changed"))
                    error.definitive = True
                    raise error
                result.setdefault("authority_id", self._local_approval_store.authority()["authority_id"])
                self._local_approval_last_ok, self._local_approval_error = time.time(), ""
                return result
            except LocalApprovalError as error:
                self._local_approval_error = str(error)
                raise

    def _exchange_local_approval_reservation(self, entry):
        """Only a definitive stale-policy rejection permits a new request ID."""
        for attempt in range(2):
            try:
                return self._local_approval_exchange(entry["request_id"], entry["body"])
            except LocalApprovalError as error:
                if (attempt or not getattr(error, "definitive", False)
                        or not getattr(error, "policy_changed", False)
                        or entry.get("attempted_add") or entry.get("approved")):
                    raise
                self._local_approval_store.refresh_priority_policy(force=True)
                updated = self._local_approval_store.policy
                self._local_approval_policy_checked_at = 0
                previous = entry["request_id"]
                entry["request_id"] = uuid.uuid4().hex
                entry["body"] = {
                    **entry["body"], "revision": updated["revision"],
                    "pack_policy": updated["rules"]["pack_policy"],
                }
                self._local_approval_claims.pop(previous, None)
                self._local_approval_claims[entry["request_id"]] = entry
                self._save_shared()
                logger.info(f"本地审批自动同步新规则后重试 {entry['title']}：{updated['revision'][:12]}")

    def _save_shared(self):
        self._local_approval_claim_store.save(self._local_approval_claims)

    def _export_local_approval_claims_for_rollback(self):
        """Refresh the legacy snapshot before rolling back to a pre-SQLite version."""
        self.save_data("local_approval_claims",
                       self._local_approval_claim_store.export_for_rollback())

    def _local_approval_phase(self, entry, phase, **changes):
        if phase == "completed":
            entry.setdefault("completed_at", time.time())
        if phase != "queued":
            self._forget_local_approval_speed_observation(entry)
        entry.update(phase=phase, updated=time.time(), **changes)
        self._save_shared()

    def _local_approval_participates(self, task):
        return bool(task.spec_dedup_enabled)

    def _local_approval_download_gate(self, task):
        return True

    def _local_approval_add_authorized(self, task, torrent_hash, selection):
        """下载器添加入口只接受本任务、本种子与精确获批文件的暂停清单。"""
        if not task.spec_dedup_enabled:
            return True
        if not self._local_approval_download_gate(task) or not isinstance(selection, dict):
            return False
        if selection.get("hold_paused") is not True:
            return False
        request_id = selection.get("shared_request_id")
        if not isinstance(request_id, str) or not request_id:
            return False
        entry = getattr(self, "_local_approval_claims", {}).get(request_id)
        if (not entry or entry.get("phase") != "adding" or not entry.get("approved")
                or entry.get("task_id") != task.id or entry.get("downloader") != task.downloader
                or entry.get("hash") != torrent_hash or entry.get("request_id") != request_id):
            return False
        approved_paths = {row["path"] for row in entry.get("files", [])
                          if row["id"] in entry["approved"]}
        return bool(approved_paths and approved_paths == set(selection.get("accepted") or []))

    def _log_local_approval_decision(self, entry):
        """记录实际申请、媒体身份、勾选规格及冲突下载方，避免只凭频道发帖时间猜测。"""
        rejected = {row["id"]: row for row in entry.get("rejected", [])}
        fields = entry["body"]["files"]
        for row in fields:
            conflict = rejected.get(row["id"])
            decision = "批准" if row["id"] in entry.get("approved", {}) else "排除"
            if conflict and conflict.get("reason") in {HIGH_RESOLUTION_WAIT, HIGH_RESOLUTION_PACK_WAIT}:
                decision = "暂缓"
            identity = (f"S{row['season']:02d}" + ",".join(f"E{ep:02d}" for ep in row["episodes"])
                        if row["media_type"] == "tv" else "电影")
            specs = ", ".join(f"{key}={value}" for key, value in sorted(row["specs"].items()))
            reason = (f"；原因 {conflict.get('reason', '')}；下载方 {conflict.get('owner', '')}"
                      f"；占位状态 {conflict.get('state', '')}" if conflict else "")
            if decision == "排除" and not conflict:
                reason = "；原因 整包审批未获准，不添加该文件"
            source = "豆瓣" if row.get("media_source") == "douban" else "TMDB"
            media_id = row.get("media_id") or row.get("tmdb_id") or "?"
            logger.info(
                f"本地审批文件{decision} {entry['title']}：{source} {media_id} · {identity}；"
                f"匹配规格 {specs}；任务 {entry['task_id']}；下载器 {entry['downloader']}；"
                f"申请 {entry['request_id']}；Hash {entry['hash']}{reason}"
            )

    def _local_approval_update(self, entry, updates, absent=False):
        body = {"op": "update", "updates": updates, "confirmed_absent": bool(absent)}
        if name := self._local_approval_request_site(entry, {}):
            body["site_name"] = name
        action = {"id": digest([entry["request_id"], body])[:32], "body": body}
        entry["action"] = action
        self._save_shared()
        self._flush_local_approval_action(entry)

    def _flush_local_approval_action(self, entry):
        action = entry.get("action")
        if not action:
            return
        updates = action["body"]["updates"]
        response = self._local_approval_exchange(action["id"], action["body"])
        if response.get("updated") != len(updates):
            raise LocalApprovalError("本机规则状态回报数量不一致")
        completed = {row["claim"] for row in updates if row["state"] == "completed"}
        entry["done"] = sorted(set(entry.get("done", [])) | {
            file_id for file_id, claim in entry.get("approved", {}).items() if claim in completed})
        entry.pop("action", None)
        self._save_shared()

    def _local_approval_observe_torrents(self, task, torrents):
        if not getattr(self, "_local_approval_claims", None):
            return
        with self._local_approval_lock:
            for torrent in torrents:
                torrent_hash = self._ResourceDownload__get_hash(torrent)
                matching_entries = [entry for entry in self._local_approval_claims.values()
                                    if entry["hash"] == torrent_hash
                                    and entry["downloader"] == task.downloader
                                    and entry.get("task_id") == task.id]
                if not matching_entries:
                    continue
                kind = "qbittorrent" if isinstance(torrent, dict) else "transmission"
                try:
                    service = DownloaderHelper().get_service(name=task.downloader)
                    if not service or not service.instance:
                        continue
                    for entry in matching_entries:
                        self._remove_legacy_local_approval_tag(entry, task, service.instance, kind, torrent)
                    entries = [entry for entry in matching_entries
                               if entry["phase"] not in {"completed", "released", "rejected"}]
                    if not entries:
                        continue
                    files = download_files(service.instance.get_files(torrent_hash), kind) if service else None
                    if not files:
                        continue
                    for entry in entries:
                        if not self._local_approval_torrent_owned(entry, task, torrent, kind):
                            continue
                        observed = set(entry.get("observed_completed", []))
                        for row in entry["files"]:
                            matches = [item for item in files if paths_agree(item["path"], row["path"])]
                            if (row["id"] in entry.get("approved", {}) and len(matches) == 1
                                    and matches[0]["wanted"] and matches[0]["complete"]):
                                observed.add(row["id"])
                        entry["observed_completed"] = sorted(observed)
                    self._save_shared()
                except Exception:
                    logger.warning("共享完成证据读取未确认，保留原占位")

    def _local_approval_candidates(self, content, title, task, selection, spec_hint="",
                           pending_source=None, candidate_overrides=None, *, detail_specs=None):
        paths = selection.get("accepted") if selection else None
        recognized_files = (selection or {}).get("mp_files", {})
        priority_by_path = (selection or {}).get("priority_by_path", {})
        rows, rejected = [], []
        title_cache = {}
        display_titles = getattr(self, "_local_approval_media_title_cache", None)
        if not isinstance(display_titles, dict):
            display_titles = self._local_approval_media_title_cache = {}
        for item in parse_torrent_files(content):
            if not self._video_file(item["path"]) or paths is not None and item["path"] not in paths:
                continue
            candidate, media, reason = self._mp_resource_candidate(
                item["path"], item.get("size"), title, spec_hint, candidate_overrides,
                recognition=recognized_files.get(item["path"]), title_cache=title_cache,
            )
            priority = priority_by_path.get(item["path"])
            if candidate and priority:
                candidate.update({
                    "priority_group": priority["group"],
                    "priority_order": priority["order"],
                    "priority_level": priority["priority"],
                    "priority_fingerprint": priority["fingerprint"],
                })
            if candidate and media:
                media_kind = self._mp_media_type(media)
                media_type_name = {"tv": "电视剧", "movie": "电影"}.get(media_kind)
                if media_type_name:
                    media_source = getattr(media, "media_source", None)
                    classified_category = self._mp_media_category(
                        media, str(getattr(media, "title", "") or item["path"])
                    ) or ""
                    canonical_category = classified_category.partition(":")[2]
                    category_label = canonical_category.rsplit("/", 1)[-1]
                    candidate["priority_context"] = {
                        "type": media_type_name,
                        "title": str(getattr(media, "title", "") or "")[:200],
                        "en_title": str(getattr(media, "en_title", "") or "")[:200],
                        "year": str(getattr(media, "year", "") or "")[:20],
                        "tmdb_id": self._mp_tmdb_id(media),
                        "media_id": str(getattr(media, "media_id", "") or "")[:64],
                        "media_source": str(getattr(media_source, "value", media_source) or "")[:40],
                        "category": canonical_category[:200],
                        "library_category": canonical_category[:200],
                        "metadata_category": str(getattr(media, "metadata_category", "") or "")[:200],
                        "canonical_category": canonical_category[:300],
                    }
                    candidate["media_category"] = category_label[:120]
            if getattr(self, "_channel_dedup_priority_groups", {}) and not candidate.get("priority_context"):
                reason = reason or "MoviePilot 未提供本机规则优先级评估所需的媒体上下文"
            if (not reason and candidate.get("media_source") == "douban"
                    and getattr(self, "_douban_only_action", "exclude") != "download"):
                reason = "仅豆瓣可识别，按全局策略排除过滤"
            if not reason:
                confirmed = (detail_specs or {}).get(item["path"], {})
                for field, value in confirmed.items():
                    if (field in {"codec", "fps"} and field in self._channel_dedup_attributes
                            and not candidate["specs"].get(field) and value not in (None, "")):
                        candidate["specs"][field] = value
                missing_specs = [
                    field for field in self._channel_dedup_attributes if not candidate["specs"].get(field)
                ] if not (candidate.get("priority_group")
                          or getattr(self, "_channel_dedup_priority_groups", {})) else []
                if missing_specs and getattr(self, "_channel_dedup_unknown_policy", "exclude") == "exclude":
                    reason = f"缺少勾选规格：{', '.join(missing_specs)}"
                elif missing_specs:
                    logger.info(
                        f"站点资源下载本地审批放行 {item['path']}：候选缺少勾选规格 "
                        f"{', '.join(missing_specs)}，按全局兼容策略执行下载"
                    )
            if reason:
                rejected.append(item["path"])
                logger.info(f"站点资源下载本地审批候选排除过滤 {item['path']}：{reason}")
                continue
            candidate["id"] = hashlib.sha256(item["path"].encode()).hexdigest()[:24]
            candidate["title"] = title[:160]
            candidate["priority_title"] = f"{title} {Path(item['path']).name}"[:500]
            if not candidate.get("manual_identity"):
                candidate["media_title"] = (
                    self._local_approval_media_title(candidate, display_titles, media=media)
                    or candidate["media_title"]
                )
                self._resolve_pending_identity(candidate, task, automatic=True)
            rows.append(candidate)
        return rows, rejected

    def _confirmed_missing_priority_paths(self, candidates, files):
        """Find files absent from a previously established identity/season/tier in the local ledger."""
        store = getattr(self, "_local_approval_store", None)
        if not store or not candidates:
            return set()
        existing = store.recent(limit=5000, days=HISTORY_RETENTION_DAYS)
        paths_by_id = {
            hashlib.sha256(str(item.get("path") or "").encode()).hexdigest()[:24]: item.get("path")
            for item in files if item.get("path")
        }
        missing = set()
        for candidate in candidates:
            if candidate.get("media_type") != "tv" or not candidate.get("episodes"):
                continue
            identity = str(candidate.get("media_id") or candidate.get("tmdb_id") or "")
            tier_rows = [
                row for row in existing
                if row.get("media_type") == "tv"
                and str(row.get("media_id") or row.get("tmdb_id") or "") == identity
                and row.get("season") == candidate.get("season")
                and row.get("priority_group") == candidate.get("priority_group")
                and row.get("priority_fingerprint") == candidate.get("priority_fingerprint")
                and row.get("priority_order") == candidate.get("priority_order")
                and row.get("state") not in {"released", "rejected"}
            ]
            if not tier_rows:
                continue
            covered = {
                episode for row in tier_rows
                for episode in row.get("episodes", [])
                if type(episode) is int
            }
            if not any(episode in covered for episode in candidate["episodes"]):
                path = paths_by_id.get(candidate.get("id"))
                if path:
                    missing.add(path.replace("\\", "/"))
        return missing

    @staticmethod
    def _local_approval_active_phases():
        """Local claims that still represent an active or unresolved download."""
        return {
            "requesting", "reserved", "adding", "awaiting_start", "queued",
            "uncertain", "starting", "slow_cancel_pending", "timeout_cancel_pending",
        }

    def _local_approval_local_file_is_blocking(self, entry, file_id):
        """Keep unresolved same-instance work from being sent twice."""
        phase = entry.get("phase")
        if phase == "requesting":
            return file_id in {row.get("id") for row in entry.get("files", [])}
        if phase in self._local_approval_active_phases():
            return file_id in entry.get("approved", {})
        return False

    def _local_approval_local_duplicate(self, candidate):
        """Find an existing same-instance resource with matching selected specs.

        It mirrors the local ledger's identity and episode-overlap semantics.
        The ledger still performs the atomic decision for non-hit candidates.
        """
        if getattr(self, "_channel_dedup_priority_groups", {}):
            return None
        identity_rules = self._local_approval_policy()
        attributes = identity_rules["attributes"]
        tolerance = identity_rules["size_tolerance_pct"]
        previous_files = []
        for entry in getattr(self, "_local_approval_claims", {}).values():
            if entry.get("phase") not in self._local_approval_active_phases():
                continue
            for row in entry.get("files", []) or []:
                if (self._local_approval_local_file_is_blocking(entry, row.get("id"))
                        and same_media_file(candidate, row, identity_rules=identity_rules)):
                    previous_files.append({**row, "state": "queued", "label": entry.get("task_name", "")})
        conflict = find_resource_conflict(candidate, previous_files, identity_rules)
        if conflict:
            entry = next((item for item in getattr(self, "_local_approval_claims", {}).values()
                          if item.get("request_id") == conflict.get("request_id")), None)
            return (entry or {"task_name": conflict.get("label", "本机在途申请")}, conflict)
        for row in previous_files:
            if (not candidate.get("priority_group")
                    and not is_2160p_downgrade(candidate, row, identity_rules)
                    and same_resource(candidate, row, attributes, tolerance, identity_rules=identity_rules)):
                return {"task_name": "本机在途申请"}, row
        return None

    def _local_approval_filter_local_duplicates(self, candidates, title):
        """Remove same-instance duplicates before creating a Telegram RFQ."""
        available, blocked = [], []
        for candidate in candidates:
            hit = self._local_approval_local_duplicate(candidate)
            if hit:
                blocked.append((candidate, hit))
            else:
                available.append(candidate)
        for candidate, (entry, _previous) in blocked:
            if candidate.get("media_type") == "tv":
                identity = (
                    f"{'TMDB' if candidate.get('tmdb_id') else '豆瓣'} "
                    f"{candidate.get('tmdb_id') or candidate.get('media_id')} · "
                    f"S{candidate.get('season'):02d}E"
                    + ",".join(f"{episode:02d}" for episode in candidate.get("episodes") or [])
                )
            else:
                identity = (f"{'TMDB' if candidate.get('tmdb_id') else '豆瓣'} "
                            f"{candidate.get('tmdb_id') or candidate.get('media_id')} · 电影")
            specs = ", ".join(
                f"{key}={candidate.get('specs', {}).get(key)}"
                for key in getattr(self, "_channel_dedup_attributes", [])
            )
            logger.info(
                f"本地审批本地缓存命中 {title}：{identity}；规格 {specs}；"
                f"复用申请 {entry.get('request_id')}，不再发送重复审批"
            )
        return available, blocked

    def _local_approval_media_title(self, candidate, cache, *, media=None):
        tmdb_id = candidate.get("tmdb_id")
        media_source = candidate.get("media_source") or "themoviedb"
        media_id = candidate.get("media_id") or tmdb_id
        if not media_id:
            return candidate.get("media_title") or ""
        cache_key = (candidate.get("media_type"), media_source, str(media_id))
        if cache_key in cache:
            return cache[cache_key]
        path = candidate.get("path") or ""
        meta = MetaInfo(path.rsplit("/", 1)[-1])
        media_title = ""
        try:
            recognized_source, recognized_media_id, recognized_tmdb_id = self._mp_media_identity(media)
            if (recognized_source and (recognized_source != media_source
                                       or str(recognized_media_id) != str(media_id))
                    and not (media_source == "themoviedb" and recognized_tmdb_id == int(media_id))):
                return ""
            names = [
                getattr(media, field, "")
                for field in ("title", "cn_name", "hk_title", "tw_title", "sg_title")
            ]
            names.extend(getattr(media, "names", []) or [])
            media_title = next(
                (str(name).strip() for name in names
                 if isinstance(name, str) and re.search(r"[\u3400-\u9fff]", name)),
                "",
            )
        except Exception:
            pass
        if not media_title and tmdb_id:
            try:
                media_type = {
                    "tv": schemas.MediaType.TV,
                    "movie": schemas.MediaType.MOVIE,
                }.get(candidate.get("media_type"))
                localized = TmdbApi(language="zh-CN").get_info(
                    mtype=media_type, tmdbid=int(tmdb_id)
                ) if media_type else None
                localized_names = [
                    localized.get("name") or localized.get("title") if isinstance(localized, dict) else "",
                ]
                if isinstance(localized, dict):
                    localized_names.extend(localized.get("names") or [])
                media_title = next(
                    (str(name).strip() for name in localized_names
                     if isinstance(name, str) and re.search(r"[\u3400-\u9fff]", name)),
                    "",
                )
            except Exception:
                pass
        if not media_title:
            media_title = filename_display_title(path, candidate.get("title")) or next(
                (str(getattr(meta, field, "") or "").strip()
                 for field in ("cn_name", "name")
                 if re.search(r"[\u3400-\u9fff]", str(getattr(meta, field, "") or ""))),
                "",
            )
        if media_title:
            if len(cache) >= 1000:
                cache.pop(next(iter(cache)))
            cache[cache_key] = media_title[:120]
        return media_title[:120]

    def _resource_display_titles(self):
        """Reuse verified local titles; listing records must not trigger recognition/network calls."""
        titles = {}
        store_titles = getattr(getattr(self, "_local_approval_store", None), "media_titles", None)
        if callable(store_titles):
            try:
                titles.update(store_titles())
            except Exception:
                pass
        titles.update(getattr(self, "_local_approval_media_title_cache", {}) or {})
        lock = getattr(self, "_local_approval_lock", None)
        if lock:
            with lock:
                files = [dict(item) for row in getattr(self, "_local_approval_claims", {}).values()
                         for item in row.get("files") or []]
        else:
            files = []
        for row in files + list((getattr(self, "_channel_dedup_state", {}) or {}).get("records") or []):
            title = row.get("media_title")
            if not title and row.get("channel"):
                title = row.get("title")
            key = self._resource_title_key(row)
            if key and isinstance(title, str) and re.search(r"[\u3400-\u9fff]", title):
                titles[key] = title.strip()[:120]
        return titles

    @staticmethod
    def _resource_title_key(row):
        return record_title_key(row)

    def _resource_record_title(self, row, titles):
        title = record_display_title(row, titles)
        if title and re.search(r"[\u3400-\u9fff]", title):
            return title
        # Pending identities may only have a Chinese filename. This is a display hint, not a binding.
        for value in (row.get("path"), row.get("title")):
            if not isinstance(value, str) or not re.search(r"[\u3400-\u9fff]", value):
                continue
            name = getattr(MetaInfo(value.rsplit("/", 1)[-1]), "cn_name", "")
            if isinstance(name, str) and re.search(r"[\u3400-\u9fff]", name):
                return name.strip()[:120]
        return title

    def _add_prechecked_torrent(self, content, cookies, task, downloader, service, expected_hash, selection, title,
                               spec_hint="", pending_source=None, candidate_overrides=None, site_name=None, *,
                               detail_specs=None):
        if not task.spec_dedup_enabled:
            logger.info(
                f"本地审批旁路 [{task.name}] {title}：任务开关关闭，仅执行本地规则，"
                f"不参与跨设备去重；下载器 {task.downloader}；Hash {expected_hash}"
            )
            return self._add_local_prechecked_torrent(
                content, cookies, task, downloader, service, expected_hash, selection, title)
        if not self._local_approval_download_gate(task):
            return None
        with self._local_approval_rpc_lock, self._local_approval_lock:
            try:
                if not self._local_approval_download_gate(task):
                    return None
                self._check_local_approval_available()
                self._sync_local_resource_history(store=self._local_approval_store)
                if getattr(self, "_local_approval_integrity_error", ""):
                    self._audit_local_approval_links(force=True)
                if not isinstance(content, bytes) or not (
                    self._channel_dedup_attributes
                    or getattr(self, "_channel_dedup_priority_groups", {})
                ):
                    raise LocalApprovalError("本地审批需要可核验的文件清单及去重规则")
                if any(row["hash"] == expected_hash and row["downloader"] == task.downloader
                       and row["phase"] not in {"released", "rejected"}
                       for row in self._local_approval_claims.values()):
                    raise LocalApprovalError("本种子已有共享申请，等待核验，不重复提交")
                candidates, rejected = self._local_approval_candidates(
                    content, title, task, selection, spec_hint, pending_source, candidate_overrides,
                    detail_specs=detail_specs,
                )
                candidates, local_blocked = self._local_approval_filter_local_duplicates(candidates, title)
                candidates, shared_blocked = self._filter_local_approval_record_cache(candidates, title)
                if any(row.get("_match_reason") == HIGH_RESOLUTION_WAIT for _, row in shared_blocked):
                    logger.info(f"本地审批暂缓种子 {title}：同集2160p/4K占位未结束，下次刷流重新判断")
                    return None
                blocked_count = len(local_blocked) + len(shared_blocked)
                if blocked_count and self._channel_dedup_pack_policy == "exclude":
                    logger.info(
                        f"本地审批本地缓存排除整包 {title}：命中 {blocked_count} 个重复文件"
                    )
                    return None
                if blocked_count and not candidates:
                    logger.info(f"本地审批本地缓存跳过 {title}：候选均已命中本机资源记录或本机在途申请")
                    return None
                if not candidates or rejected and self._channel_dedup_pack_policy == "exclude":
                    logger.info(f"站点资源下载本地审批排除种子 {title}："
                                "没有通过核验的文件或整包不符合规则，本轮不下载")
                    return None
                current_policy = self._local_approval_policy()
                request_id = uuid.uuid4().hex
                site_name = self._local_approval_request_site({"site_name": site_name}, {}, task=task)
                priority_torrent = {
                    key: value for key, value in ((pending_source or {}).get("torrent") or {}).items()
                    if key in {
                        "site", "site_name", "title", "description", "size", "seeders", "peers",
                        "grabs", "pubdate", "freedate", "uploadvolumefactor",
                        "downloadvolumefactor", "labels", "category",
                    }
                }
                priority_torrent["title"] = str(priority_torrent.get("title") or title)[:500]
                priority_torrent["description"] = str(priority_torrent.get("description") or "")[:8000]
                priority_torrent["labels"] = [
                    str(label)[:120] for label in (priority_torrent.get("labels") or [])[:50]
                ]
                body = {"op": "reserve", "revision": current_policy["revision"],
                        "pack_policy": self._channel_dedup_pack_policy,
                        "priority_torrent": priority_torrent,
                        "files": [{**{key: row.get(key) for key in
                                   ("id", "title", "media_type", "tmdb_id", "media_source", "media_id", "media_title",
                                    "season", "episodes", "priority_context", "priority_title",
                                    "media_category")},
                                   "specs": {
                                       **{key: row["specs"].get(key) for key in current_policy["attributes"]},
                                       "resolution": row["specs"].get("resolution"),
                                       "effects": row["specs"].get("effects"),
                                       "size": row["specs"].get("size"),
                                   }}
                                  for row in candidates]}
                if site_name:
                    body["site_name"] = site_name
                entry = {"request_id": request_id, "body": body, "title": title[:160],
                         "task_id": task.id, "task_name": task.name, "site_name": site_name or "",
                         "downloader": task.downloader, "hash": expected_hash,
                         "files": candidates, "phase": "requesting", "updated": time.time(),
                         "created": time.time(), "attempted_add": False}
                self._local_approval_claims[request_id] = entry
                self._save_shared()
                reply = self._exchange_local_approval_reservation(entry)
                request_id = entry["request_id"]
                self._accept_local_approval_reply(entry, reply)
                if not entry["approved"]:
                    self._local_approval_phase(entry, "rejected")
                    if any(row.get("reason") == HIGH_RESOLUTION_WAIT for row in entry["rejected"]):
                        logger.info(f"本地审批暂缓种子 {title}：同集2160p/4K占位未结束，下次刷流重新判断")
                    else:
                        logger.info(f"本地审批排除 {title}：{len(entry['rejected'])} 个重复文件")
                    return None
                self._local_approval_phase(entry, "reserved")
                if not self._local_approval_task_ready(task):
                    raise LocalApprovalError("任务或共享设置已变更，暂不添加下载")
                self._pause_priority_lowers(entry, task)
                entry["attempted_add"] = True
                entry["task_tag"] = task.brush_tag
                self._local_approval_phase(entry, "adding")
                paths = {row["path"] for row in entry["files"] if row["id"] in entry["approved"]}
                with self._inflight_lock:
                    local = self._inflight_entries.get(self._inflight_key(task.downloader, expected_hash))
                    if local:
                        local["records"] = [row for row in local.get("records", []) if row.get("path") in paths]
                        self._save_inflight_entries()
                result = self._add_local_prechecked_torrent(
                    content, cookies, task, downloader, service, expected_hash,
                    selection := {"accepted": paths, "hold_paused": True,
                                  "shared_request_id": request_id}, title)
                if not result:
                    self._local_approval_phase(entry, "uncertain", error="添加或选集未确认，保留占位等待核验")
                    return None
                entry["selection_pending"] = bool(selection.get("selection_pending"))
                if entry["selection_pending"] and selection.get("qb_file_list_unavailable"):
                    self._local_approval_phase(entry, "awaiting_start", qb_file_list_pending=True, error=QB_FILE_WAIT_MESSAGE)
                    logger.info(f"本地审批等待 QB 文件清单 {title}：申请 {request_id}；Hash {expected_hash}")
                    if not self._local_approval_stopping:
                        now = time.monotonic()
                        self._local_approval_qb_file_retries[request_id] = (
                            QB_FILE_RETRY_ATTEMPTS, now + QB_FILE_RETRY_INTERVAL, now + QB_FILE_RETRY_WINDOW
                        )
                    return result
                self._local_approval_phase(entry, "awaiting_start")
                self._start_local_approval_download(entry, task, downloader)
                if entry.get("phase") != "completed":
                    self._notify_priority_upgrade(entry, "started")
                logger.info(f"本地审批通过 {title}：批准 {len(paths)} 个文件，下载器已确认")
                return result
            except LocalApprovalError as error:
                if "entry" in locals():
                    if (entry.get("priority_lower_requests") or entry.get("priority_upgrade_commands")) and (
                            entry.get("phase") not in {"queued", "completed"}):
                        self._resume_priority_lowers(entry, notify_remote=False)
                    if getattr(error, "definitive", False) and entry["phase"] == "requesting":
                        entry["phase"] = "rejected"
                    self._local_approval_phase(entry, entry["phase"], error=str(error))
                logger.warning(f"站点资源下载本地审批暂缓 {title}：{error}")
                if "result" in locals() and result:
                    # The paused task exists: let the caller register its ownership and lifecycle.
                    return result
                return None
            except Exception:
                if "entry" in locals():
                    self._local_approval_phase(entry, "uncertain", error="操作异常，保留占位等待核验")
                logger.warning(f"站点资源下载本地审批暂缓 {title}：操作未确认，保留占位")
                return result if "result" in locals() and result else None

    def _accept_local_approval_reply(self, entry, reply):
        approved = reply.get("approved")
        if not isinstance(approved, list):
            raise LocalApprovalError("本机规则批准清单无效")
        known = {row["id"] for row in entry["files"]}
        pairs = {}
        for row in approved:
            if (not isinstance(row, dict) or row.get("id") not in known or row["id"] in pairs
                    or not isinstance(row.get("claim"), str) or not re.fullmatch(r"[a-f0-9]{32}", row["claim"])):
                raise LocalApprovalError("本机规则批准文件与申请不一致")
            pairs[row["id"]] = row["claim"]
        rejected = reply.get("rejected")
        if not isinstance(rejected, list) or any(not isinstance(row, dict) or row.get("id") not in known
                                                  for row in rejected):
            raise LocalApprovalError("本机规则排除清单无效")
        rejected_ids = [row["id"] for row in rejected]
        pack_rejected = reply.get("pack_rejected")
        if (len(set(pairs.values())) != len(pairs) or len(set(rejected_ids)) != len(rejected_ids)
                or set(pairs) & set(rejected_ids)
                or (pack_rejected is not True and set(pairs) | set(rejected_ids) != known)
                or (pack_rejected is True and (pairs or entry["body"]["pack_policy"] != "exclude"))):
            raise LocalApprovalError("本机规则文件清单不完整或整包策略不一致")
        if reply.get("policy", {}).get("revision") != entry["body"]["revision"]:
            raise LocalApprovalError("本机规则回复规则版本不一致")
        files_by_id = {row["id"]: row for row in entry["files"]}
        for row in approved:
            if "priority_group" not in row:
                continue
            if (not isinstance(row.get("priority_group"), str)
                    or type(row.get("priority_order")) is not int
                    or type(row.get("priority_level")) is not int
                    or row["priority_level"] != 101 - row["priority_order"]
                    or not re.fullmatch(r"[a-f0-9]{64}", str(row.get("priority_fingerprint", "")))):
                raise LocalApprovalError("本机规则优先级裁决信息无效")
            if row.get("arbitration_mode", "strict_upgrade") not in {"strict_upgrade", "parallel_tiers"}:
                raise LocalApprovalError("本机规则优先级仲裁模式无效")
            files_by_id[row["id"]].update({
                key: row[key] for key in (
                    "priority_group", "priority_order", "priority_level", "priority_fingerprint",
                    "arbitration_mode",
                    "media_category",
                )
                if key in row
            })
            if row.get("upgrade_parent_claim"):
                files_by_id[row["id"]]["upgrade_parent_claim"] = row["upgrade_parent_claim"]
            if row.get("upgrade_command_id"):
                if not re.fullmatch(r"[a-f0-9]{32}", str(row["upgrade_command_id"])):
                    raise LocalApprovalError("本机规则升级命令编号无效")
                if row.get("upgrade_state") != "high_starting":
                    raise LocalApprovalError("本机规则升级命令状态无效")
                files_by_id[row["id"]]["upgrade_command_id"] = row["upgrade_command_id"]
        entry["approved"] = pairs
        entry["priority_upgrades"] = {
            row["id"]: row["upgrade_parent_claim"]
            for row in approved if row.get("upgrade_parent_claim")
        }
        entry["priority_upgrade_commands"] = {
            row["id"]: row["upgrade_command_id"]
            for row in approved if row.get("upgrade_command_id")
        }
        entry["rejected"] = rejected
        entry["done"] = []
        entry["error"] = ""
        self._save_shared()
        self._log_local_approval_decision(entry)

    def _pause_priority_lowers(self, entry, task):
        """Pause lower-tier tasks owned by this local plugin instance."""
        lowers = []
        entry.setdefault("priority_lower_requests", [])
        for parent in set(entry.get("priority_upgrades", {}).values()):
            lower = next((
                row for row in self._local_approval_claims.values()
                if parent in (row.get("approved") or {}).values()
                and row.get("phase") not in {"completed", "released", "rejected"}
            ), None)
            if not lower:
                continue
            service = DownloaderHelper().get_service(name=lower["downloader"])
            if not service or not service.instance:
                raise LocalApprovalError("低档优先级任务下载器不可用，暂不启动高档任务")
            torrents, error = service.instance.get_torrents(ids=[lower["hash"]])
            if error or not torrents:
                continue
            torrent = torrents[0]
            state = str(torrent.get("state") or "").casefold() if isinstance(torrent, dict) else ""
            was_running = state not in {
                "paused", "pauseddl", "pausedup", "stopped", "stoppeddl", "stoppedup",
                "metadl", "queued", "queuedup", "queueddl",
            }
            if was_running and not service.instance.stop_torrents(lower["hash"]):
                raise LocalApprovalError("低档任务暂停未确认，暂不启动高档任务")
            lower["priority_upgrade_pending"] = True
            lower["priority_upgrade_was_running"] = was_running
            lower["priority_upgrade_parent"] = entry["request_id"]
            lowers.append(lower["request_id"])
            entry["priority_lower_requests"] = sorted(set(entry["priority_lower_requests"]) | {lower["request_id"]})
            self._save_shared()
        if entry.get("priority_upgrade_commands"):
            logger.info(
                f"本地审批升级命令已创建 {entry.get('title', '')}："
                "高档确认启动后将处理本机低档任务"
            )
        return True

    def _notify_priority_upgrade(self, entry, result, error=""):
        if not entry.get("priority_upgrade_commands"):
            return
        entry["priority_upgrade_result_pending"] = {
            "result": result,
            "error": str(error or "")[:240],
        }
        self._save_shared()
        self._retry_priority_upgrade_result(entry)

    def _retry_priority_upgrade_result(self, entry):
        pending = entry.get("priority_upgrade_result_pending")
        if not pending:
            return
        delivered = True
        for command_id in set((entry.get("priority_upgrade_commands") or {}).values()):
            try:
                self._local_approval_exchange(
                    digest([entry["request_id"], command_id, "upgrade_result",
                            pending["result"]])[:32],
                    {"op": "upgrade_result", "command_id": command_id,
                     "result": pending["result"], "error": pending["error"]},
                )
            except LocalApprovalError as notify_error:
                delivered = False
                logger.warning(f"本地审批升级结果回报失败 {entry.get('title', '')}：{notify_error}")
        if delivered:
            entry.pop("priority_upgrade_result_pending", None)
            self._save_shared()

    def _poll_local_approval_upgrade_commands(self):
        """Execute durable pause/remove/resume commands addressed to this instance."""
        if not getattr(self, "_local_approval_settings", None):
            return
        try:
            response = self._local_approval_exchange(
                uuid.uuid4().hex, {"op": "upgrade_commands"},
            )
            commands = response.get("commands") or []
        except (LocalApprovalError, TypeError, ValueError) as error:
            logger.warning(f"本地审批升级命令同步暂缓：{error}")
            return
        for command in commands:
            command_id = command.get("id")
            if not re.fullmatch(r"[a-f0-9]{32}", str(command_id)):
                continue
            state = command.get("state")
            lower = next((
                item for item in self._local_approval_claims.values()
                if command["lower_claim"] in (item.get("approved") or {}).values()
            ), None)
            if not lower:
                continue
            task = self._task_configs.get(lower.get("task_id"))
            service = DownloaderHelper().get_service(name=lower.get("downloader"))
            downloader = service.instance if service else None
            if state in {"pause_requested", "high_started"}:
                remote_upgrades = lower.setdefault("priority_remote_upgrades", {})
                prior = remote_upgrades.get(command_id)
                was_running = prior.get("was_running") if isinstance(prior, dict) else None
                if not downloader:
                    action, reason = "failed", "低档任务下载器不可用"
                else:
                    torrents, error = downloader.get_torrents(ids=[lower["hash"]])
                    if error:
                        action, reason = "failed", "低档任务查询失败"
                    elif not torrents:
                        action, reason = (
                            ("completed", "低档共享申请已完成")
                            if lower.get("phase") == "completed"
                            else ("already_paused", "低档下载任务已不存在，视为已暂停")
                        )
                    else:
                        torrent = torrents[0]
                        kind = "qbittorrent" if isinstance(torrent, dict) else "transmission"
                        if not self._local_approval_torrent_owned(lower, task, torrent, kind):
                            action, reason = "failed", "低档任务缺少本任务标签，拒绝远程控制"
                        else:
                            raw_state = str(torrent.get("state") or "").casefold()
                            running = raw_state not in {
                                "paused", "pauseddl", "pausedup", "stopped", "stoppeddl",
                                "stoppedup", "metadl", "queued", "queuedup", "queueddl",
                            }
                            if prior is None:
                                was_running = running
                                remote_upgrades[command_id] = {
                                    "was_running": was_running,
                                    "paused_by_upgrade": running,
                                }
                                self._save_shared()
                            elif prior.get("paused_by_upgrade"):
                                was_running = True
                            if running and not downloader.stop_torrents(lower["hash"]):
                                action, reason = "failed", "低档任务暂停未确认"
                            else:
                                action, reason = (
                                    ("paused" if running or prior and prior.get("paused_by_upgrade")
                                     else "already_paused"),
                                    "",
                                )
                try:
                    self._local_approval_exchange(
                        digest([command_id, action, "pause"])[:32],
                        {"op": "upgrade_ack", "command_id": command_id,
                         "action": action, "error": reason, "was_running": was_running},
                    )
                except LocalApprovalError as error:
                    logger.warning(f"本机低档优先级任务暂停状态写入失败 {lower.get('title', '')}：{error}")
            elif state == "high_completed":
                if not downloader:
                    continue
                torrents, error = downloader.get_torrents(ids=[lower["hash"]])
                if error:
                    continue
                if torrents and not downloader.delete_torrents(ids=lower["hash"], delete_file=False):
                    continue
                if torrents:
                    torrents, error = downloader.get_torrents(ids=[lower["hash"]])
                    if error or torrents:
                        continue
                remaining = [claim for claim in lower.get("approved", {}).values()
                             if claim not in lower.get("done", [])]
                try:
                    if remaining:
                        self._local_approval_update(
                            lower, [{"claim": claim, "state": "released"} for claim in remaining],
                            absent=True,
                        )
                    self._local_approval_phase(
                        lower, "released",
                        release_reason="高优先级资源已完成，本机低优先级任务已移除；已下载数据保留",
                    )
                    self._local_approval_exchange(
                        digest([command_id, "removed"])[:32],
                        {"op": "upgrade_ack", "command_id": command_id, "action": "removed"},
                    )
                except LocalApprovalError as error:
                    logger.warning(f"本机低档优先级任务清理状态写入失败 {lower.get('title', '')}：{error}")
            elif state in {"high_failed", "pause_failed"}:
                remote_upgrades = lower.get("priority_remote_upgrades") or {}
                local_state = remote_upgrades.get(command_id) or {}
                should_resume = local_state.get("was_running", command.get("lower_was_running"))
                if downloader and should_resume:
                    torrents, error = downloader.get_torrents(ids=[lower["hash"]])
                    if error or not torrents or not downloader.start_torrents(lower["hash"]):
                        continue
                try:
                    self._local_approval_exchange(
                        digest([command_id, "resumed"])[:32],
                        {"op": "upgrade_ack", "command_id": command_id, "action": "resumed"},
                    )
                    remote_upgrades.pop(command_id, None)
                    if not remote_upgrades:
                        lower.pop("priority_remote_upgrades", None)
                    lower.pop("priority_upgrade_pending", None)
                    self._save_shared()
                except LocalApprovalError as error:
                    logger.warning(f"本机低档优先级任务恢复状态写入失败 {lower.get('title', '')}：{error}")

    def poll_local_approval_upgrade_commands(self):
        """Short scheduler entry point for cross-device strict upgrades."""
        if self._local_approval_stopping or not self._local_approval_rpc_lock.acquire(blocking=False):
            return
        try:
            with self._local_approval_lock:
                if getattr(self, "_local_approval_settings", None) and self._local_approval_settings.enabled:
                    self._poll_local_approval_upgrade_commands()
        finally:
            self._local_approval_rpc_lock.release()

    def _resume_priority_lowers(self, entry, *, notify_remote=True):
        if notify_remote and entry.get("priority_upgrade_commands"):
            self._notify_priority_upgrade(entry, "failed", entry.get("error", "高档任务未完成"))
        for request_id in entry.get("priority_lower_requests", []):
            lower = self._local_approval_claims.get(request_id)
            if not lower or not lower.get("priority_upgrade_pending"):
                continue
            if lower.get("priority_upgrade_was_running"):
                service = DownloaderHelper().get_service(name=lower["downloader"])
                if service and service.instance:
                    torrents, error = service.instance.get_torrents(ids=[lower["hash"]])
                    if not error and torrents:
                        service.instance.start_torrents(lower["hash"])
            lower.pop("priority_upgrade_pending", None)
            lower.pop("priority_upgrade_parent", None)
            lower.pop("priority_upgrade_was_running", None)
        self._save_shared()

    def _finish_priority_lowers(self, entry):
        if entry.get("priority_upgrade_commands"):
            self._notify_priority_upgrade(entry, "completed")
        for request_id in entry.get("priority_lower_requests", []):
            lower = self._local_approval_claims.get(request_id)
            if not lower or not lower.get("priority_upgrade_pending"):
                continue
            service = DownloaderHelper().get_service(name=lower["downloader"])
            if not service or not service.instance:
                continue
            torrents, error = service.instance.get_torrents(ids=[lower["hash"]])
            if error:
                continue
            if torrents:
                if not service.instance.delete_torrents(ids=lower["hash"], delete_file=False):
                    continue
                torrents, error = service.instance.get_torrents(ids=[lower["hash"]])
                if error or torrents:
                    continue
            remaining = [claim for claim in lower.get("approved", {}).values()
                         if claim not in lower.get("done", [])]
            if remaining:
                self._local_approval_update(lower, [{"claim": claim, "state": "released"} for claim in remaining],
                                    absent=True)
            self._local_approval_phase(lower, "released",
                               release_reason="高优先级资源已完成，低优先级任务已移除；已下载数据保留")
        self._save_shared()

    def _local_approval_task_ready(self, task, existing_hash=None):
        """Check explicit stop gates after approval without rerunning selection conditions."""
        if not task:
            return False
        current_task = self._task_configs.get(task.id)
        return bool(
            not self._local_approval_stopping
            and self._enabled
            and current_task
            and current_task.enabled
            and current_task.spec_dedup_enabled
            and current_task.downloader == task.downloader
            and self._local_approval_settings.enabled
        )

    @staticmethod
    def _local_approval_tag(entry):
        """Legacy visible marker used only to clean up tasks from older versions."""
        return f"resourcedownload-claim-{entry['request_id']}"

    @staticmethod
    def _torrent_tags(torrent, kind):
        if kind == "qbittorrent":
            raw = torrent.get("tags") or ""
            return {str(tag).strip() for tag in raw.split(",") if str(tag).strip()}
        return {str(tag).strip() for tag in (getattr(torrent, "labels", None) or []) if str(tag).strip()}

    def _local_approval_torrent_owned(self, entry, task, torrent, kind):
        tags = self._torrent_tags(torrent, kind)
        if self._local_approval_tag(entry) in tags:
            return True
        return self._local_approval_task_tag_matches(entry, task, tags)

    @staticmethod
    def _local_approval_task_tag_matches(entry, task, tags):
        return bool(entry.get("attempted_add") and (
            entry.get("task_tag") in tags or (
                task and task.id == entry.get("task_id") and task.downloader == entry.get("downloader")
                and task.brush_tag in tags)))

    def _remove_legacy_local_approval_tag(self, entry, task, downloader, kind, torrent):
        """Remove the old visible marker after the normal task label confirms ownership."""
        legacy_tag = self._local_approval_tag(entry)
        current_tags = self._torrent_tags(torrent, kind)
        if legacy_tag not in current_tags or not task:
            return
        if (entry["phase"] not in {"completed", "released", "rejected"}
                and not self._local_approval_task_tag_matches(entry, task, current_tags)):
            # An in-flight legacy task may still rely on this marker when its task tag has changed.
            return
        try:
            if kind == "qbittorrent":
                removed = downloader.remove_torrents_tag(ids=entry["hash"], tag=legacy_tag)
            else:
                current = list(downloader.get_torrent_tags(ids=entry["hash"]) or [])
                remaining = [tag for tag in current if tag != legacy_tag]
                if remaining and legacy_tag in current:
                    removed = downloader.set_torrent_tag(ids=entry["hash"], tags=remaining, org_tags=[])
                else:
                    removed = legacy_tag not in current
            if removed is True:
                logger.info(f"清理旧共享归属标签 {entry.get('title', '')}：{legacy_tag}")
        except Exception as error:
            logger.warning(f"清理旧共享归属标签失败 {entry.get('title', '')}：{error}")

    def _start_local_approval_download(self, entry, task, downloader):
        if not entry.get("approved") or entry.get("phase") not in {"awaiting_start", "queued"}:
            raise LocalApprovalError("共享申请未处于可启动阶段，禁止启动下载")
        if entry.get("selection_pending"):
            raise LocalApprovalError("文件清单暂不可用，等待重试选集后再启动")
        if not self._local_approval_task_ready(task, entry["hash"]):
            raise LocalApprovalError("任务已停用或关闭共享去重，保持暂停")
        service = DownloaderHelper().get_service(name=entry["downloader"])
        if not service or not service.instance:
            raise LocalApprovalError("下载器不可用，保持暂停")
        kind = "qbittorrent" if DownloaderHelper().is_downloader("qbittorrent", service=service) else "transmission"
        snapshot = download_files(downloader.get_files(entry["hash"]), kind)
        approved = [row for row in entry["files"] if row["id"] in entry["approved"]]
        if not snapshot or any(item["wanted"] and not any(paths_agree(item["path"], row["path"])
                                                         for row in approved) for item in snapshot):
            raise LocalApprovalError("实际选集尚未确认或存在未经批准的文件，保持暂停")
        for row in approved:
            matches = [item for item in snapshot if paths_agree(item["path"], row["path"])]
            if len(matches) != 1 or not matches[0]["wanted"]:
                raise LocalApprovalError("实际选集与批准清单不一致，保持暂停")
        self._local_approval_update(entry, [{"claim": claim, "state": "queued"}
                                    for file_id, claim in entry["approved"].items()
                                    if file_id not in entry.get("done", [])])
        if not self._local_approval_task_ready(task, entry["hash"]):
            raise LocalApprovalError("确认期间设置已变更，保持暂停")
        entry.setdefault("start_attempt_at", time.time())
        self._save_shared()
        if not downloader.start_torrents(entry["hash"]):
            raise LocalApprovalError("下载器启动未确认，保留占位")
        entry.setdefault("download_started_at", entry.get("start_attempt_at") or time.time())
        entry.pop("start_attempt_at", None)
        self._local_approval_phase(entry, "queued", error="")
        logger.info(
            f"本地审批启动确认 [{task.name}] {entry['title']}：申请 {entry['request_id']}；"
            f"下载器 {entry['downloader']}；Hash {entry['hash']}"
        )

    def retry_local_approval_qb_files(self):
        """Short, local retries for new paused QB torrents; regular reconciliation is the fallback."""
        retries = getattr(self, "_local_approval_qb_file_retries", None)
        if not retries or self._local_approval_stopping or not self._local_approval_rpc_lock.acquire(blocking=False):
            return
        try:
            with self._local_approval_lock:
                now = time.monotonic()
                processed = 0
                for request_id, (remaining, due, expires) in list(retries.items()):
                    if self._local_approval_stopping or retries is not self._local_approval_qb_file_retries:
                        return
                    entry = self._local_approval_claims.get(request_id)
                    if (time.monotonic() >= expires or not entry or entry["phase"] != "awaiting_start"
                            or not entry.get("approved") or not entry.get("attempted_add")
                            or not entry.get("selection_pending") or not entry.get("qb_file_list_pending")
                            or entry.get("action")):
                        retries.pop(request_id, None)
                        continue
                    if due > now or processed >= 10:
                        continue
                    if (getattr(self, "_local_approval_integrity_error", "")
                            or time.time() < getattr(self, "_local_approval_retry_at", 0)):
                        continue
                    processed += 1
                    if remaining > 1:
                        retries[request_id] = (remaining - 1, time.monotonic() + QB_FILE_RETRY_INTERVAL, expires)
                    else:
                        retries.pop(request_id, None)
                    self._reconcile_local_approval_entry_safely(entry)
                    if not entry.get("qb_file_list_pending"):
                        retries.pop(request_id, None)
        finally:
            self._local_approval_rpc_lock.release()

    def _reconcile_local_approval_entry_safely(self, entry):
        try:
            self._reconcile_local_approval_entry(entry)
        except LocalApprovalError as error:
            self._forget_local_approval_speed_observation(entry)
            if getattr(error, "definitive", False) and entry["phase"] == "requesting":
                entry["phase"] = "rejected"
            if str(error) != QB_FILE_WAIT_MESSAGE or entry.get("error") != QB_FILE_WAIT_MESSAGE:
                self._local_approval_phase(entry, entry["phase"], error=str(error))
        except Exception:
            self._forget_local_approval_speed_observation(entry)
            self._local_approval_phase(entry, entry["phase"], error="下载器或共享状态待核验")

    def reconcile_local_approval_claims(self):
        if self._local_approval_stopping or not self._local_approval_rpc_lock.acquire(blocking=False):
            return
        try:
            with self._local_approval_lock:
                for entry in self._local_approval_claims.values():
                    if entry.get("priority_upgrade_result_pending"):
                        self._retry_priority_upgrade_result(entry)
                try:
                    self._ensure_local_approval_worker()
                    self._local_approval_store.refresh_priority_policy()
                    self._local_approval_store.refresh_priority_policy()
                    self._sync_local_resource_history(store=self._local_approval_store)
                    self._audit_local_approval_links()
                except LocalApprovalError as error:
                    self._local_approval_error = str(error)
                    if not getattr(error, "policy_unavailable", False):
                        return
                pending = [row for row in self._local_approval_claims.values()
                           if row["phase"] not in {"released", "completed", "rejected"}
                           and time.time() - row.get("checked_at", 0) >= 30]
                pending.sort(key=lambda row: row.get("checked_at", 0))
                for entry in pending[:10]:
                    entry["checked_at"] = time.time()
                    self._reconcile_local_approval_entry_safely(entry)
        finally:
            self._local_approval_rpc_lock.release()

    def _reconcile_local_approval_entry(self, entry):
        self._flush_local_approval_action(entry)
        if not entry.get("approved"):
            response = self._exchange_local_approval_reservation(entry)
            self._accept_local_approval_reply(entry, response)
            if not entry["approved"]:
                self._local_approval_phase(entry, "rejected", error="")
                return
        observed = [file_id for file_id in entry.get("observed_completed", [])
                    if file_id in entry["approved"] and file_id not in entry.get("done", [])]
        if observed:
            self._local_approval_update(entry, [{"claim": entry["approved"][file_id], "state": "completed"}
                                       for file_id in observed])
        if len(entry.get("done", [])) == len(entry["approved"]):
            self._finish_priority_lowers(entry)
            self._local_approval_phase(entry, "completed", error="")
            return
        service = DownloaderHelper().get_service(name=entry["downloader"])
        if not service or not service.instance:
            raise LocalApprovalError("下载器不可用，保留共享占位")
        downloader = service.instance
        torrents, error = downloader.get_torrents(ids=[entry["hash"]])
        if error:
            raise LocalApprovalError("下载器查询失败，保留共享占位")
        if not torrents:
            self._forget_local_approval_speed_observation(entry)
            if entry["phase"] == "slow_cancel_pending" or entry.get("timeout_cancel_pending"):
                self._release_cancelled_download(entry)
                return
            if entry.get("attempted_add") and time.time() - entry["created"] < 300:
                return
            entry["absent_checks"] = entry.get("absent_checks", 0) + 1
            self._local_approval_phase(
                entry,
                "uncertain",
                error=(
                    "下载器查询成功但未找到该 Hash；无法区分添加未完成、任务已移除或状态延迟，"
                    "占位已保留。确认任务确已移除后，可手动核验并释放占位。"
                    if entry.get("attempted_add") else
                    "申请已获批但尚未确认加入下载器；当前未找到该 Hash，占位已保留。"
                    "请恢复任务后重试，或确认任务已移除后手动释放占位。"
                ),
            )
            return
        entry["absent_checks"] = 0
        kind = "qbittorrent" if DownloaderHelper().is_downloader("qbittorrent", service=service) else "transmission"
        if len(torrents) != 1:
            raise LocalApprovalError("下载器任务不唯一，保留占位等待核验")
        task = self._task_configs.get(entry["task_id"])
        if not self._local_approval_torrent_owned(entry, task, torrents[0], kind):
            raise LocalApprovalError("下载器任务缺少本任务标签，无法确认共享申请归属；保留占位等待核验")
        self._remove_legacy_local_approval_tag(entry, task, downloader, kind, torrents[0])
        approved = [row for row in entry["files"] if row["id"] in entry["approved"]]
        if kind == "qbittorrent" and str(torrents[0].get("state") or "").casefold() in {
            "error", "missingfiles",
        }:
            reason = f"高优先级 QB 任务失败（{torrents[0].get('state')}），恢复低档任务"
            if not downloader.stop_torrents(entry["hash"]):
                raise LocalApprovalError(f"{reason}；停止状态未确认，保留占位")
            if not downloader.delete_torrents(ids=entry["hash"], delete_file=False):
                raise LocalApprovalError(f"{reason}；任务移除未确认，保留占位")
            torrents, error = downloader.get_torrents(ids=[entry["hash"]])
            if error or torrents:
                raise LocalApprovalError(f"{reason}；任务移除状态无法确认，保留占位")
            remaining = [claim for file_id, claim in entry["approved"].items()
                         if file_id not in entry.get("done", [])]
            if remaining:
                self._local_approval_update(entry, [{"claim": claim, "state": "released"} for claim in remaining],
                                    absent=True)
            self._resume_priority_lowers(entry)
            self._local_approval_phase(entry, "released", release_reason=reason, error=reason)
            return
        if entry.get("phase") == "awaiting_upgrade_pause":
            # Upgrade entries created by older versions were held here until a
            # remote pause acknowledgement arrived. Start them under the new order.
            entry["phase"] = "awaiting_start"
            self._save_shared()
        if entry.get("timeout_cancel_pending"):
            # Do not finish an old elapsed-time deletion if the task is still present.
            entry.pop("timeout_cancel_pending", None)
            entry.pop("timeout_at", None)
            entry.pop("timeout_reason", None)
            self._local_approval_phase(entry, "queued", error="")
        if entry["phase"] in {
            "adding", "uncertain", "reserved", "requesting", "awaiting_upgrade_pause",
        } or entry.get("selection_pending"):
            if not task or not self._local_approval_task_ready(task, entry["hash"]):
                raise LocalApprovalError("原任务不可运行，保留暂停任务等待核验")
            selection = {"accepted": {row["path"] for row in approved}, "hold_paused": True,
                         "shared_request_id": entry["request_id"]}
            if not self._select_recent_episode_files(downloader, entry["hash"], selection, kind, task.name):
                waiting = bool(selection.get("qb_file_list_unavailable"))
                message = QB_FILE_WAIT_MESSAGE if waiting else "选集未确认，保持暂停"
                if waiting != bool(entry.get("qb_file_list_pending")):
                    self._local_approval_phase(entry, "awaiting_start", selection_pending=True,
                                       qb_file_list_pending=waiting, error=message)
                raise LocalApprovalError(message)
            entry["selection_pending"] = False
            self._local_approval_phase(entry, "awaiting_start", qb_file_list_pending=False, error="")
        if self._local_approval_check_approved_files(entry, downloader, kind, approved):
            return
        if entry["phase"] == "awaiting_start":
            if not task:
                raise LocalApprovalError("原任务已不存在，保持暂停等待核验")
            self._start_local_approval_download(entry, task, downloader)
            if entry.get("phase") != "completed":
                self._notify_priority_upgrade(entry, "started")
            return
        if entry.get("priority_upgrade_commands") and entry["phase"] == "queued":
            # Retry a local idempotent start receipt after a transient ledger failure.
            # just after the high-tier torrent started.
            self._notify_priority_upgrade(entry, "started")
        if entry["phase"] == "slow_cancel_pending":
            if kind != "qbittorrent":
                raise LocalApprovalError("低速任务下载器类型已变更；继续保留占位")
            self._cancel_slow_download(entry, downloader, approved)
            return
        if kind == "qbittorrent" and entry["phase"] == "queued":
            reason = self._local_approval_slow_download_reason(entry, torrents[0])
            if reason:
                self._local_approval_phase(entry, "slow_cancel_pending", slow_cancel_at=time.time(),
                                   slow_cancel_reason=reason, error=f"{reason}；等待确认任务移除")
                self._cancel_slow_download(entry, downloader, approved)
                return
        self._local_approval_phase(entry, "queued", error="")

    def _local_approval_check_approved_files(self, entry, downloader, kind, approved):
        snapshot = download_files(downloader.get_files(entry["hash"]), kind)
        if not snapshot:
            raise LocalApprovalError("无法核验实际文件选择，保留共享占位")
        extra = [item for item in snapshot if item["wanted"]
                 and not any(paths_agree(item["path"], row["path"]) for row in approved)]
        if extra:
            raise LocalApprovalError("存在未经批准的已选文件，保留占位等待核验")
        completed = []
        for row in approved:
            matches = [item for item in snapshot if paths_agree(item["path"], row["path"])]
            if len(matches) != 1 or not matches[0]["wanted"]:
                raise LocalApprovalError("实际选集与批准清单不一致，需人工核验")
            if matches[0]["complete"] and row["id"] not in entry.get("done", []):
                completed.append(row["id"])
        if completed:
            self._local_approval_update(entry, [{"claim": entry["approved"][file_id], "state": "completed"}
                                        for file_id in completed])
        if len(entry.get("done", [])) == len(approved):
            self._finish_priority_lowers(entry)
            self._local_approval_phase(entry, "completed", error="")
            return True
        return False

    def _cancel_slow_download(self, entry, downloader, approved):
        """Stop the owned task, then check for files that finished before removing it."""
        if not downloader.stop_torrents(entry["hash"]):
            raise LocalApprovalError("低速任务未确认停止；继续保留占位")
        if self._local_approval_check_approved_files(entry, downloader, "qbittorrent", approved):
            return
        if not downloader.delete_torrents(ids=entry["hash"], delete_file=False):
            raise LocalApprovalError("低速任务未确认移除；继续保留占位")
        torrents, error = downloader.get_torrents(ids=[entry["hash"]])
        if error or torrents:
            raise LocalApprovalError("低速任务移除状态无法确认；继续保留占位")
        self._release_cancelled_download(entry)

    def _release_cancelled_download(self, entry):
        remaining = [claim for file_id, claim in entry.get("approved", {}).items()
                     if file_id not in entry.get("done", [])]
        if remaining:
            self._local_approval_update(entry, [{"claim": claim, "state": "released"} for claim in remaining],
                                absent=True)
        self._retire_released_brush_record(entry)
        self._resume_priority_lowers(entry)
        reason = entry.get("slow_cancel_reason") or entry.get("timeout_reason") or "旧版超时处理"
        entry.pop("timeout_cancel_pending", None)
        self._local_approval_phase(entry, "released", release_reason=reason,
                           error=f"{reason}；下载任务已移除但数据保留，未完成文件占位已释放")
        self._queue_released_brush_retry(entry)

    def _retire_released_brush_record(self, entry):
        task_id, torrent_hash = entry.get("task_id"), entry.get("hash")
        if not task_id or not torrent_hash:
            return
        task_lock = getattr(self, "_task_locks", {}).setdefault(task_id, threading.Lock())
        task_lock.acquire()
        try:
            rows = self._get_task_data(task_id, "torrents") or {}
            row = rows.get(torrent_hash)
            if not isinstance(row, dict) or row.get("deleted"):
                return
            row.update({"deleted": True, "deleted_time": time.time()})
            self._save_task_data(task_id, "torrents", rows)
            logger.info(
                f"低速下载释放后标记旧刷流记录：任务 {task_id}；Hash {torrent_hash}"
            )
        except Exception as error:
            logger.warning(
                f"低速下载释放后更新刷流记录失败：任务 {task_id}；"
                f"Hash {torrent_hash}；{type(error).__name__}"
            )
        finally:
            task_lock.release()

    def _queue_released_brush_retry(self, entry):
        task_id = entry.get("task_id")
        task = getattr(self, "_task_configs", {}).get(task_id)
        if not task or not task.enabled or not self.get_state():
            return
        try:
            ThreadHelper().submit(self.brush, task_id)
        except Exception as error:
            logger.warning(
                f"低速下载释放后立即补刷失败：任务 {task.name}；{type(error).__name__}"
            )
