import json
import hashlib
import errno
import os
import re
import stat as stat_module
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import quote, unquote

from apscheduler.triggers.cron import CronTrigger
from .file_size import minimum_file_bytes, minimum_gb_setting, minimum_gb_value
from .file_order import filename_order
from .media_type import media_kind
from .local_upload import LocalUploadMixin, UPLOAD_FIELDS, local_identity

try:
    from Crypto.Hash import MD4 as _CryptoMD4
except ImportError:
    _CryptoMD4 = None

from app.log import logger
from app.plugins import _PluginBase
try:
    from app.sdk.events import eventmanager
except ImportError:
    from app.core.event import eventmanager
from app.schemas.types import EventType

try:
    from watchdog.events import FileSystemEventHandler
    from watchdog.observers import Observer
except ImportError:
    FileSystemEventHandler = None
    Observer = None

try:
    from app.modules.telegram.botapi import TelegramApiError, TelegramBotApi, TelegramNetworkError
except ImportError:
    TelegramApiError = TelegramBotApi = TelegramNetworkError = None


ED2K_PART_SIZE = 9_728_000
DEFAULT_CRON = "*/10 * * * *"
DEFAULT_EXTENSIONS = ""
EMPTY_MD4 = "31d6cfe0d16ae931b73c59d7e0c089c0"
TELEGRAM_MESSAGE_LIMIT = 3800
CLOUD_LIFE_SILENT_SKIP_REASONS = {"不在所选网盘存储或监控目录", "子目录未开启监控", "用户已取消任务"}


class HashDeferred(Exception):
    pass


class CloudHashReader:
    def __init__(self, storage, request_lock):
        self.storage = storage
        self.request_lock = request_lock

    def fresh(self, item):
        with self.request_lock:
            return self.storage.fresh(item)

    def download_request(self, item):
        with self.request_lock:
            return self.storage.download_request(item)


def record_problem(record: dict) -> str:
    parts = str(record.get("link", "")).split("|")
    if record.get("size") == 0 or (len(parts) == 6 and parts[3] == "0"):
        return "历史链接无效：当时文件大小为 0；需要原始完整文件重新生成"
    if len(parts) != 6 or parts[:2] != ["ed2k://", "file"] or parts[-1] != "/" or not parts[3].isdigit() or int(parts[3]) <= 0 or not re.fullmatch(r"[0-9a-fA-F]{32}", parts[4]):
        return "链接格式或文件大小无效，需要重新生成"
    if parts[4].lower() == EMPTY_MD4 or (record.get("size") is not None and int(parts[3]) != record["size"]):
        return "链接哈希或大小不一致，需要原始完整文件重新生成"
    return ""


def _left_rotate(value: int, amount: int) -> int:
    return ((value << amount) | (value >> (32 - amount))) & 0xFFFFFFFF


def _md4(data: bytes) -> bytes:
    """Small pure-Python MD4 implementation for environments without OpenSSL MD4."""
    message = bytearray(data)
    bit_length = len(message) * 8
    message.append(0x80)
    message.extend(b"\0" * ((56 - len(message) % 64) % 64))
    message.extend(bit_length.to_bytes(8, "little"))
    a, b, c, d = 0x67452301, 0xEFCDAB89, 0x98BADCFE, 0x10325476

    def f(x: int, y: int, z: int) -> int:
        return (x & y) | (~x & z)

    def g(x: int, y: int, z: int) -> int:
        return (x & y) | (x & z) | (y & z)

    def h(x: int, y: int, z: int) -> int:
        return x ^ y ^ z

    for offset in range(0, len(message), 64):
        block = message[offset:offset + 64]
        words = [int.from_bytes(block[index:index + 4], "little") for index in range(0, 64, 4)]
        aa, bb, cc, dd = a, b, c, d
        for index in range(0, 16, 4):
            a = _left_rotate((a + f(b, c, d) + words[index]) & 0xFFFFFFFF, 3)
            d = _left_rotate((d + f(a, b, c) + words[index + 1]) & 0xFFFFFFFF, 7)
            c = _left_rotate((c + f(d, a, b) + words[index + 2]) & 0xFFFFFFFF, 11)
            b = _left_rotate((b + f(c, d, a) + words[index + 3]) & 0xFFFFFFFF, 19)
        for position, index in enumerate((0, 4, 8, 12, 1, 5, 9, 13, 2, 6, 10, 14, 3, 7, 11, 15)):
            shift = (3, 5, 9, 13)[position % 4]
            if position % 4 == 0:
                a = _left_rotate((a + g(b, c, d) + words[index] + 0x5A827999) & 0xFFFFFFFF, shift)
            elif position % 4 == 1:
                d = _left_rotate((d + g(a, b, c) + words[index] + 0x5A827999) & 0xFFFFFFFF, shift)
            elif position % 4 == 2:
                c = _left_rotate((c + g(d, a, b) + words[index] + 0x5A827999) & 0xFFFFFFFF, shift)
            else:
                b = _left_rotate((b + g(c, d, a) + words[index] + 0x5A827999) & 0xFFFFFFFF, shift)
        for position, (index, shift) in enumerate(zip((0, 8, 4, 12, 2, 10, 6, 14, 1, 9, 5, 13, 3, 11, 7, 15), (3, 9, 11, 15) * 4)):
            if position % 4 == 0:
                a = _left_rotate((a + h(b, c, d) + words[index] + 0x6ED9EBA1) & 0xFFFFFFFF, shift)
            elif position % 4 == 1:
                d = _left_rotate((d + h(a, b, c) + words[index] + 0x6ED9EBA1) & 0xFFFFFFFF, shift)
            elif position % 4 == 2:
                c = _left_rotate((c + h(d, a, b) + words[index] + 0x6ED9EBA1) & 0xFFFFFFFF, shift)
            else:
                b = _left_rotate((b + h(c, d, a) + words[index] + 0x6ED9EBA1) & 0xFFFFFFFF, shift)
        a = (a + aa) & 0xFFFFFFFF
        b = (b + bb) & 0xFFFFFFFF
        c = (c + cc) & 0xFFFFFFFF
        d = (d + dd) & 0xFFFFFFFF
    return b"".join(value.to_bytes(4, "little") for value in (a, b, c, d))


def ed2k_hash(path: Path, stop_event=None, progress=None, checksum=None) -> str:
    part_hashes = []
    with path.open("rb") as file_handle:
        initial = os.fstat(file_handle.fileno())
        bytes_read = 0
        while True:
            if stop_event is not None and stop_event.is_set():
                raise InterruptedError("任务已停止")
            chunk = file_handle.read(ED2K_PART_SIZE)
            bytes_read += len(chunk)
            if checksum is not None:
                checksum.update(chunk)
            digest = _CryptoMD4.new(chunk).digest() if _CryptoMD4 else _md4(chunk)
            part_hashes.append(digest)
            if progress is not None:
                progress(bytes_read, initial.st_size)
            if len(chunk) < ED2K_PART_SIZE:
                break
        final = os.fstat(file_handle.fileno())
        if bytes_read != initial.st_size or (initial.st_size, initial.st_mtime_ns, initial.st_ctime_ns) != (final.st_size, final.st_mtime_ns, final.st_ctime_ns):
            raise OSError("读取字节数或文件状态变化，拒绝生成链接")
    if len(part_hashes) == 1:
        return part_hashes[0].hex()
    combined = b"".join(part_hashes)
    return (_CryptoMD4.new(combined).digest() if _CryptoMD4 else _md4(combined)).hex()


def ed2k_filename(name: str) -> str:
    return "".join(character if character.isprintable() and character not in "|%/\\?#" else quote(character, safe="") for character in name)


def ed2k_link(name: str | Path, file_hash: str, size=None) -> str:
    filename = name.name if isinstance(name, Path) else str(name)
    file_size = name.stat().st_size if size is None and isinstance(name, Path) else size
    if file_size is None:
        raise ValueError("生成 ED2K 链接时必须提供文件大小")
    return f"ed2k://|file|{ed2k_filename(filename)}|{file_size}|{file_hash}|/"


def telegram_destination(value: str) -> str:
    from .telegram_targets import telegram_destination as normalize
    return normalize(value)


def telegram_error_hint(error: Exception) -> str:
    description = str(getattr(error, "description", error)).lower()
    if "chat not found" in description:
        return "接收目标不存在或发送机器人无权访问：个人须先向发送机器人 /start；群组/频道须加入发送机器人并授权；接收方若是机器人，请用 @用户名（非数字 Bot ID），且双方在 @BotFather 开启 Bot-to-Bot Communication"
    if getattr(error, "error_code", None) == 401:
        return "发送机器人 Token 无效，请重新核对 BotFather 提供的 Token"
    if getattr(error, "error_code", None) == 403:
        return "接收方拒绝访问：检查用户是否屏蔽机器人、机器人是否已加入群组，以及频道发消息权限"
    if "thread" in description or "topic" in description:
        return "话题线程 ID 无效或话题不可用；普通私聊/频道请留空"
    return "请检查目标、权限与网络；源文件及链接记录已保留"


def telegram_aggregate_key(name: str):
    match = re.search(r"(?:^|[. _-])S(\d{1,3})(?:E\d{1,4})?(?:[. _-]|$)", name, re.IGNORECASE)
    if not match:
        return None
    title = re.sub(r"[. _-]+$", "", name[:match.start()]).strip()
    if not title:
        return None
    return title.casefold(), int(match.group(1))


def telegram_message_chunks(records: list) -> list:
    chunks = []
    current = []
    length = 0
    for record in records:
        link = record["link"]
        extra = len(link) + (1 if current else 0)
        if current and length + extra > TELEGRAM_MESSAGE_LIMIT:
            chunks.append(current)
            current = []
            length = 0
        current.append(record)
        length += len(link) + (1 if len(current) > 1 else 0)
    if current:
        chunks.append(current)
    return chunks


class Ed2kFolderWatcher(LocalUploadMixin, _PluginBase):
    plugin_name = "自动生成ED2K链接"
    plugin_desc = "监控本地目录或增量扫描115/CloudDrive存储，流式生成ED2K链接。"
    plugin_icon = "https://raw.githubusercontent.com/MoviePilot/MoviePilot-Plugins/main/icons/link.png"
    plugin_version = "1.22.35"
    plugin_author = "helios"
    plugin_order = 99
    plugin_config_prefix = "ed2kfolderwatcher_"
    auth_level = 1

    _enabled = False
    _folder = ""
    _recursive = True
    _cron = DEFAULT_CRON
    _output = ""
    _extensions = DEFAULT_EXTENSIONS
    _min_age = 60
    _min_file_size = ""
    _retry_limit = 3
    _movie_series_parallel = True
    _local_delete_source = False
    _local_upload_delete_source = False
    _cloud_delete_source = False
    _cloud_delete_enabled = False
    _cloud_delete_scope = ""
    _local_upload_cloud_delete_scope = ""
    _delete_small_files = False
    _telegram_enabled = False
    _telegram_aggregate = False
    _telegram_aggregate_window = 600.0
    _telegram_forward_delay = 0
    _orphan_telegram_forward_delay = 0
    _telegram_mode = "user"
    _telegram_token = ""
    _telegram_chat_id = ""
    _telegram_thread_id = ""
    _ordinary_upload_telegram_enabled = False
    _instant_upload_telegram_enabled = False
    _instant_upload_forward_since = 0.0
    _ordinary_upload_telegram_targets = ""
    _ordinary_upload_telegram_thread_id = ""
    _telegram_retry_after = 0
    _telegram_user_last_send = 0
    _monitor_enabled = True
    _output_enabled = True
    _observer = None
    _worker = None
    _local_upload_worker = None
    _local_upload_queue_wake = None
    _movie_hash_thread = None
    _movie_hash_job = None
    _stopping = None
    _pending = None
    _pending_batches = None
    _batches = None
    _batch_sequence = 0
    _active_batch_id = None
    _live_batch_id = None
    _live_batch_until = 0
    _condition = None
    _scan_enabled = False
    _cloud_enabled = False
    _cloud_scan_enabled = False
    _cloud_storage = "115网盘Plus"
    _cloud_folder = ""
    _cloud_recursive = True
    _cloud_cron = DEFAULT_CRON
    _cloud_read_timeout = 300
    _cloud_monitor_enabled = False
    _cloud_life_source = "shared"
    _onlyonce = False
    _running = False
    _lock = threading.Lock()
    _web_login = None
    _web_login_lock = threading.Lock()
    _reload_lock = threading.Lock()
    _reload_thread = None
    _reload_pending = None
    _telegram_delivery_store = None
    _resourceflow_packs = None
    _resourceflow_pack_lock = None

    def init_plugin(self, config: dict = None) -> None:
        self.stop_service()
        self._stopping = threading.Event()
        self._condition = threading.Condition()
        self._pending = {}
        self._movie_hash_job = None
        self._movie_hash_thread = None
        self._active_work_key = None
        self._hash_deferred = False
        self._pending_batches = {}
        self._batches = {}
        self._resourceflow_pack_lock = threading.RLock()
        self._resourceflow_pack_state_valid = True
        self._resourceflow_packs = self._load_resourceflow_packs()
        self._resourceflow_pack_next_check = 0.0
        self._batch_sequence = 0
        self._batch_check_at = 0
        self._active_batch_id = None
        self._live_batch_id = None
        self._live_batch_until = 0
        self._cloud_iterator = None
        self._cloud_adapter = None
        self._cloud_request_lock = threading.RLock()
        self._cloud_status = {"scanning": False, "file": "", "bytes_read": 0, "size": 0, "error": "", "completed": 0, "last_scan": None}
        self._local_active = None
        self._upload_active = None
        self._local_upload_queue_lock = threading.RLock()
        self._local_upload_queue_wake = threading.Event()
        self._local_upload_queue = {}
        self._local_upload_worker = None
        self._cloud_observed = {}
        self._cloud_failures = {}
        self._local_failures = {}
        self._retry_state_lock = threading.Lock()
        self._retry_failures = self._load_retry_failures()
        self._cancelled_tasks = self._load_cancelled_tasks()
        self._empty_files_waiting = set()
        self._cloud_life_lock = threading.Lock()
        self._cloud_life_cursor = 0
        self._cloud_life_started = time.time()
        self._cloud_life_failures = 0
        self._cloud_life_retry_after = 0
        self._cloud_life_candidates = {}
        self._cloud_scan_batch_id = None
        self._cloud_status.update(reconnecting=False, stream_retries=0, retry_at=None, error_key="", life_last_poll=None, life_error="", life_events=0, life_retry_at=None, life_truncated=False)
        self._lock = threading.RLock()
        self._web_login_lock = threading.Lock()
        config = config or {}
        self._enabled = bool(config.get("enabled", False))
        self._movie_series_parallel = config.get("movie_series_parallel", True) is True
        shared_recursive = config.get("include_subdirectories")
        if "include_subdirectories" in config and not isinstance(shared_recursive, bool):
            self._enabled = False
            logger.error("自动生成ED2K链接：请明确选择是否包含子目录，已停止插件")
        self._folder = str(config.get("folder") or "").strip()
        try:
            from .cloud_storage import monitor_roots
            self._folder = ",".join(monitor_roots(self._folder))
        except ValueError as failure:
            self._enabled = False
            self._folder = ""
            logger.error(f"自动生成ED2K链接：本地目录配置无效：{failure}")
        self._recursive = shared_recursive if isinstance(shared_recursive, bool) else bool(config.get("recursive", True))
        self._cron = str(config.get("cron") or DEFAULT_CRON).strip()
        self._output = str(config.get("output") or "").strip()
        self._extensions = str(config.get("extensions") or DEFAULT_EXTENSIONS).strip()
        self._min_file_size = str(config.get("min_file_size") or "").strip()
        try:
            self._retry_limit = max(0, min(10, int(config.get("retry_limit", 3))))
        except (TypeError, ValueError):
            self._retry_limit = 3
        self._local_failures = {
            key: item["attempts"] for key, item in self._retry_failures.items()
            if item.get("source") == "local" and isinstance(item.get("attempts"), int)
        }
        self._cloud_failures = {
            key: item["attempts"] for key, item in self._retry_failures.items()
            if item.get("source") == "cloud" and isinstance(item.get("attempts"), int)
        }
        try:
            if "min_file_size_gb" in config:
                self._min_file_size = minimum_gb_setting(config["min_file_size_gb"], previous=self._min_file_size if "min_file_size" in config else None)
            minimum_file_bytes(self._min_file_size)
        except ValueError as failure:
            self._enabled = False
            logger.error(f"自动生成ED2K链接：{failure}，已停止插件，请修正配置")
        self._local_delete_source = config.get("local_delete_source") is True
        self._local_upload_delete_source = config.get("local_upload_delete_source") is True
        self._cloud_delete_source = config.get("cloud_delete_source") is True
        self._cloud_delete_enabled = (
            self._cloud_delete_source or config.get("local_upload_delete_cloud_copy") is True
        )
        self._cloud_delete_scope = str(config.get("cloud_delete_scope") or "")
        self._local_upload_cloud_delete_scope = str(config.get("local_upload_cloud_delete_scope") or "")
        self._delete_small_files = bool(config.get("delete_small_files", False))
        self._telegram_enabled = bool(config.get("telegram_enabled", False))
        self._telegram_aggregate = bool(config.get("telegram_aggregate", False))
        try:
            self._telegram_aggregate_window = max(0, min(3600, int(config.get("telegram_aggregate_window", 600))))
        except (TypeError, ValueError):
            self._telegram_aggregate_window = 600
        try:
            self._telegram_forward_delay = max(0, min(86400, int(config.get("telegram_forward_delay", 0))))
        except (TypeError, ValueError):
            self._telegram_forward_delay = 0
        try:
            self._orphan_telegram_forward_delay = max(0, min(86400, int(config.get("orphan_telegram_forward_delay", 0))))
        except (TypeError, ValueError):
            self._orphan_telegram_forward_delay = 0
        self._telegram_mode = "user"
        self._telegram_token = str(config.get("telegram_token") or "").strip()
        self._telegram_chat_id = str(config.get("telegram_chat_id") or "").strip()
        self._telegram_thread_id = str(config.get("telegram_thread_id") or "").strip()
        self._ordinary_upload_telegram_enabled = config.get("ordinary_upload_telegram_enabled") is True
        self._instant_upload_telegram_enabled = config.get("instant_upload_telegram_enabled") is True
        try:
            self._instant_upload_forward_since = max(0.0, float(config.get("instant_upload_forward_since", 0)))
        except (TypeError, ValueError):
            self._instant_upload_forward_since = 0.0
        self._ordinary_upload_telegram_targets = str(config.get("ordinary_upload_telegram_targets") or "").strip()
        self._ordinary_upload_telegram_thread_id = str(config.get("ordinary_upload_telegram_thread_id") or "").strip()
        self._telegram_retry_after = 0
        self._telegram_target_retry = {}
        self._telegram_user_last_send = 0
        self._monitor_enabled = bool(config.get("monitor_enabled", True))
        self._output_enabled = bool(config.get("output_enabled", True))
        try:
            self._min_age = max(0, int(config.get("min_age", 60)))
            CronTrigger.from_crontab(self._cron)
        except Exception as err:
            self._min_age = 60
            self._cron = DEFAULT_CRON
            logger.error(f"本地文件夹 ED2K 链接：配置无效：{err}")
        self._scan_enabled = bool(config.get("scan_enabled", False))
        self._cloud_enabled = bool(config.get("cloud_enabled", False))
        self._cloud_scan_enabled = bool(config.get("cloud_scan_enabled", self._cloud_enabled))
        self._cloud_storage = str(config.get("cloud_storage") or "115网盘Plus").strip()
        if self._cloud_storage != "115网盘Plus":
            self._cloud_delete_enabled = False
            self._cloud_delete_scope = ""
        elif not self._cloud_enabled:
            self._cloud_delete_scope = ""
            self._cloud_delete_source = False
            self._cloud_delete_enabled = config.get("local_upload_delete_cloud_copy") is True
        self._cloud_folder = str(config.get("cloud_folder") or "").strip()
        self._cloud_recursive = shared_recursive if isinstance(shared_recursive, bool) else bool(config.get("cloud_recursive", True))
        self._cloud_cron = str(config.get("cloud_cron") or DEFAULT_CRON).strip()
        try:
            self._cloud_read_timeout = max(30, min(1800, int(config.get("cloud_read_timeout", 300))))
        except (ValueError, TypeError):
            self._cloud_read_timeout = 300
        self._cloud_monitor_enabled = bool(config.get("cloud_monitor_enabled", False))
        self._cloud_life_source = str(config.get("cloud_life_source") or "shared")
        if self._cloud_storage != "115网盘Plus" or self._cloud_life_source not in {"shared", "direct"}:
            self._cloud_monitor_enabled = False
        try:
            CronTrigger.from_crontab(self._cloud_cron)
        except (ValueError, TypeError):
            self._cloud_cron = DEFAULT_CRON
        if self._cloud_enabled:
            from .cloud_storage import SUPPORTED_STORAGES, monitor_roots, CloudError
            try:
                if self._cloud_storage not in SUPPORTED_STORAGES:
                    raise CloudError("不支持此网盘存储")
                roots = monitor_roots(self._cloud_folder, cloud=True)
                if not roots:
                    raise CloudError("请至少指定一个网盘监控目录")
                self._cloud_folder = ",".join(roots)
            except ValueError as failure:
                self._cloud_enabled = False
                self._cloud_status["error"] = str(failure)
                logger.warning(f"自动生成ED2K链接：网盘来源配置无效：{failure}")
        self._onlyonce = bool(config.get("onlyonce", False))
        self._telegram_delivery_store = None
        try:
            from .telegram_delivery import TelegramDeliveryStore
            delivery_store = TelegramDeliveryStore(
                Path(self.get_data_path()) / "telegram_deliveries.json", self._atomic_write,
            )
            cache_path = self._paths()[2]
            records = json.loads(cache_path.read_text(encoding="utf-8")) if cache_path.exists() else {}
            delivery_store.checkpoint(records.values())
            self._telegram_delivery_store = delivery_store
        except (OSError, ValueError, TypeError) as failure:
            self._enabled = self._onlyonce = False
            logger.error(f"自动生成ED2K链接：Telegram投递凭据读取或保存失败，已停止插件以避免重复发送；保留源文件（{type(failure).__name__}）")
        self._init_local_upload(config)
        if self._instant_upload_telegram_enabled and not self._instant_upload_forward_since:
            self._instant_upload_forward_since = time.time()
            self._save_config()
        local_sources = self._folder or (self._local_upload_enabled and self._local_upload_folder)
        if (local_sources or self._cloud_enabled) and (self._enabled or self._onlyonce):
            try:
                self._refresh_link_names()
            except (OSError, ValueError) as err:
                logger.warning(f"自动生成ED2K链接：更新历史链接文件名失败，保留原记录：{type(err).__name__}")
            self._worker = threading.Thread(target=self._work, name="ed2k-worker", daemon=True)
            self._worker.start()
        if self._onlyonce and (local_sources or self._cloud_enabled):
            self._onlyonce = False
            self._save_config()
            self.scan()
            if self._cloud_enabled:
                self.queue_cloud_scan()
        if self._enabled and ((self._folder and self._monitor_enabled) or (self._local_upload_enabled and self._local_upload_mode != "mp")):
            self._start_monitor()
        if self._enabled and self._local_upload_enabled:
            self.scan(upload_only=True)
        if self._enabled and self._cloud_enabled and self._cloud_delete_enabled and self._cloud_delete_source:
            self._restore_cloud_delete_checks()

    def schedule_reload(self, config: dict, callback=None) -> bool:
        with self._reload_lock:
            self._reload_pending = dict(config)
            if self._reload_thread is not None and self._reload_thread.is_alive():
                return False
            self._reload_thread = threading.Thread(
                target=self._reload_loop,
                args=(callback,),
                name="ed2k-config-reload",
                daemon=True,
            )
            self._reload_thread.start()
            return True

    def _reload_loop(self, callback=None) -> None:
        while True:
            with self._reload_lock:
                config = self._reload_pending
                self._reload_pending = None
            if config is None:
                with self._reload_lock:
                    self._reload_thread = None
                return
            try:
                self.init_plugin(config)
                if callback is not None:
                    callback()
            except Exception:
                logger.exception("自动生成ED2K链接：后台应用插件设置失败")

    def _restore_cloud_delete_checks(self):
        try:
            _, _, cache_path = self._paths()
            with self._lock:
                records = json.loads(cache_path.read_text(encoding="utf-8")) if cache_path.exists() else {}
                for record in records.values():
                    if record.get("cloud_delete_state") != "check_retry" or record.get("source_deleted"):
                        continue
                    if record.get("cloud_delete_scope") != self._cloud_delete_scope or not self._cloud_delete_scope:
                        continue
                    if record.get("cloud_delete_check_attempts", 0) >= 3 or record.get("cloud_delete_attempts", 0) >= 3:
                        continue
                    identity = record.get("cloud_fingerprint")
                    if not isinstance(identity, list) or len(identity) != 6 or record_problem(record):
                        continue
                    item = dict(zip(("storage", "fileid", "path", "name", "size", "modify_time"), identity))
                    item["type"] = "file"
                    if item["storage"] == "115网盘Plus" and self._cloud_item_is_eligible(item):
                        self._queue_cloud_file(item, delay=max(1, record.get("cloud_delete_retry_at", 0) - time.time()))
        except (OSError, ValueError, TypeError) as failure:
            logger.warning(f"自动生成ED2K链接：恢复删源校验队列失败，保留源文件（{type(failure).__name__}）")

    def get_state(self) -> bool:
        return self._enabled

    @eventmanager.register(EventType.TransferComplete)
    def on_local_upload_transfer(self, event):
        self._on_local_upload_transfer(event)

    @eventmanager.register(EventType.PluginTriggered)
    def on_resourceflow_pack_added(self, event):
        """Persist a completed-series package manifest and wait for every ED2K link."""
        data = getattr(event, "event_data", None) or {}
        if (not self._enabled or not isinstance(data, dict)
                or data.get("event_name") != "resourceflow_completed_pack_added"):
            return
        try:
            manifest = self._validate_resourceflow_pack_event(data)
            with self._resourceflow_pack_lock:
                if not self._resourceflow_pack_state_valid:
                    raise ValueError("整包转发状态不可用")
                previous = self._resourceflow_packs.get(manifest["pack_id"])
                if previous and previous.get("state") == "sent":
                    logger.info(f"自动生成ED2K链接：完结整包已投递过，跳过重复信号：{manifest['title']}")
                    return
                self._resourceflow_packs[manifest["pack_id"]] = {
                    **(previous or {}),
                    **manifest,
                    "state": "waiting",
                    "received_at": (previous or {}).get("received_at") or time.time(),
                    "updated_at": time.time(),
                }
                self._save_resourceflow_packs()
            logger.info(
                f"自动生成ED2K链接：收到资源刷流完结整包信号 {manifest['title']}，"
                f"等待 {len(manifest['files'])} 个包内视频文件链接齐备后聚合转发"
            )
            if self._condition is not None:
                with self._condition:
                    self._condition.notify_all()
        except (OSError, TypeError, ValueError) as error:
            logger.warning(
                f"自动生成ED2K链接：忽略无效资源刷流整包信号（{type(error).__name__}）"
            )

    def _resourceflow_pack_state_path(self) -> Path:
        return Path(self.get_data_path()) / "resourceflow_packs.json"

    def _load_resourceflow_packs(self) -> dict:
        try:
            value = json.loads(self._resourceflow_pack_state_path().read_text(encoding="utf-8"))
            if not isinstance(value, dict):
                raise ValueError("整包状态不是对象")
            return {
                str(key): row for key, row in value.items()
                if isinstance(key, str) and isinstance(row, dict)
                and row.get("state") in {"waiting", "sent"}
            }
        except FileNotFoundError:
            return {}
        except (OSError, ValueError, TypeError):
            self._resourceflow_pack_state_valid = False
            logger.error("自动生成ED2K链接：整包转发状态无法读取，停止整包聚合以避免不完整或重复投递")
            return {}

    def _save_resourceflow_packs(self) -> None:
        self._atomic_write(
            self._resourceflow_pack_state_path(),
            json.dumps(self._resourceflow_packs, ensure_ascii=False, indent=2),
        )

    @staticmethod
    def _validate_resourceflow_pack_event(data: dict) -> dict:
        pack_id = str(data.get("pack_id") or "").strip()
        title = str(data.get("title") or "").strip()[:160]
        torrent_hash = str(data.get("torrent_hash") or "").strip().lower()
        files = data.get("files")
        if (not pack_id or len(pack_id) > 256 or not re.fullmatch(r"[a-f0-9]{40,64}", torrent_hash)
                or not title or not isinstance(files, list) or not files or len(files) > 1000):
            raise ValueError("整包信号缺少有效身份或文件清单")
        normalized = []
        seen = set()
        for item in files:
            if not isinstance(item, dict):
                raise ValueError("文件清单格式无效")
            path = str(item.get("path") or "").replace("\\", "/").strip()
            while path.startswith("./"):
                path = path[2:]
            size = item.get("size")
            if (not path or path.startswith("/") or ".." in Path(path).parts
                    or type(size) is not int or size <= 0 or path.casefold() in seen):
                raise ValueError("文件路径或大小无效")
            seen.add(path.casefold())
            normalized.append({"path": path[:1024], "size": size})
        return {
            "pack_id": pack_id, "title": title, "torrent_hash": torrent_hash,
            "download_dir": str(data.get("download_dir") or "")[:1024],
            "files": normalized,
        }

    def _scan_resourceflow_packs(self, force=False) -> None:
        if not self._resourceflow_pack_lock or not self._resourceflow_packs:
            return
        if not getattr(self, "_resourceflow_pack_state_valid", False):
            return
        now = time.monotonic()
        if not force and now < getattr(self, "_resourceflow_pack_next_check", 0):
            return
        self._resourceflow_pack_next_check = now + 5
        folder, _output, cache_path = self._paths()
        try:
            records = json.loads(cache_path.read_text(encoding="utf-8")) if cache_path.exists() else {}
        except (OSError, ValueError, TypeError):
            logger.warning("自动生成ED2K链接：暂不能核验完结整包的链接记录，保留待处理状态")
            return
        record_paths_by_name = {}
        for record_path, record in records.items():
            name = Path(str(record.get("name") or record_path)).name.casefold()
            record_paths_by_name.setdefault(name, []).append(record_path)
        completed = []
        with self._resourceflow_pack_lock:
            for pack_id, pack in list(self._resourceflow_packs.items()):
                if pack.get("state") != "waiting":
                    continue
                if float(pack.get("delivery_lease_until") or 0) > time.time():
                    continue
                matched = []
                all_ready = True
                for manifest_item in pack.get("files") or []:
                    path = self._resourceflow_pack_file_path(
                        folder, pack.get("download_dir"), manifest_item["path"],
                        expected_size=manifest_item["size"],
                        record_paths_by_name=record_paths_by_name,
                    )
                    if path is None:
                        all_ready = False
                        break
                    record = records.get(str(path.resolve()))
                    try:
                        stat = path.stat()
                    except OSError:
                        all_ready = False
                        break
                    if stat.st_size != manifest_item["size"]:
                        all_ready = False
                        break
                    if (not record
                            or int(record.get("size") or 0) != manifest_item["size"]
                            or record_problem(record)
                            or record.get("mtime_ns") != stat.st_mtime_ns
                            or (record.get("inode") is not None
                                and record.get("inode") != stat.st_ino)
                            or (record.get("device") is not None
                                and record.get("device") != stat.st_dev)
                            or (record.get("ctime_ns") is not None
                                and record.get("ctime_ns") != stat.st_ctime_ns)):
                        all_ready = False
                        self._queue_event(path, delay=0)
                        break
                    matched.append((path, record))
                if all_ready and len(matched) == len(pack.get("files") or []):
                    pack["delivery_lease_until"] = time.time() + 120
                    pack["updated_at"] = time.time()
                    self._save_resourceflow_packs()
                    completed.append((pack_id, pack, matched))
        for pack_id, pack, matched in completed:
            if self._deliver_resourceflow_pack(pack, matched, records, cache_path):
                with self._resourceflow_pack_lock:
                    current = self._resourceflow_packs.get(pack_id)
                    if current and current.get("state") == "waiting":
                        current["state"] = "sent"
                        current.pop("delivery_lease_until", None)
                        current["sent_at"] = time.time()
                        current["updated_at"] = time.time()
                        self._save_resourceflow_packs()
                logger.info(
                    f"自动生成ED2K链接：完结整包聚合转发完成 {pack.get('title')}，"
                    f"{len(matched)} 个文件"
                )
            else:
                with self._resourceflow_pack_lock:
                    current = self._resourceflow_packs.get(pack_id)
                    if current and current.get("state") == "waiting":
                        current.pop("delivery_lease_until", None)
                        current["updated_at"] = time.time()
                        self._save_resourceflow_packs()

    def _resourceflow_pack_contains_path(self, path: Path) -> bool:
        if not self._resourceflow_pack_lock or not self._resourceflow_packs:
            return False
        try:
            resolved = path.resolve()
        except OSError:
            return False
        with self._resourceflow_pack_lock:
            packs = [row for row in self._resourceflow_packs.values() if row.get("state") == "waiting"]
        for pack in packs:
            for item in pack.get("files") or []:
                candidate = self._resourceflow_pack_file_path(
                    self._paths()[0], pack.get("download_dir"), item["path"],
                    expected_size=item.get("size"),
                )
                if candidate == resolved:
                    return True
        return False

    @staticmethod
    def _resourceflow_pack_file_path(
        folder: Path, download_dir: str, relative_path: str, *,
        expected_size: Optional[int] = None, record_paths_by_name: Optional[dict] = None,
    ) -> Optional[Path]:
        candidates = []
        roots = []
        if download_dir:
            roots.append(Path(download_dir))
        roots.append(folder)
        for root in roots:
            try:
                resolved_root = root.resolve()
                candidate = (root / relative_path).resolve()
                if candidate == resolved_root or resolved_root not in candidate.parents:
                    continue
                if candidate.is_file():
                    candidates.append(candidate)
            except (OSError, RuntimeError):
                continue
        unique = list(dict.fromkeys(candidates))
        if len(unique) == 1:
            return unique[0]
        if unique:
            return None
        # A previously completed torrent may already have been organized into a
        # different subdirectory. Reuse only a recorded, unique same-basename,
        # same-size file. Avoid a recursive scan of a large media library.
        basename = Path(relative_path).name.casefold()
        if not basename or expected_size is None or not isinstance(record_paths_by_name, dict):
            return None
        relocated = []
        for record_path in record_paths_by_name.get(basename, []):
            candidate = Path(record_path)
            try:
                resolved = candidate.resolve()
                if (candidate.is_symlink() or not candidate.is_file()
                        or not any(root.resolve() in resolved.parents for root in roots)
                        or candidate.name.casefold() != basename
                        or candidate.stat().st_size != expected_size):
                    continue
                relocated.append(resolved)
            except (OSError, RuntimeError):
                continue
        relocated = list(dict.fromkeys(relocated))
        return relocated[0] if len(relocated) == 1 else None

    def _deliver_resourceflow_pack(self, pack: dict, matched: list, records: dict, cache_path: Path) -> bool:
        if not self._telegram_enabled:
            logger.info(
                f"自动生成ED2K链接：整包链接已齐备 {pack.get('title')}，"
                "但 ED2K 链接 Telegram 转发未启用，保留待转发状态"
            )
            return False
        output = self._paths()[1] if self._output_enabled else None
        package_records = [record for _path, record in matched]
        if any(not record.get("link") or record_problem(record) for record in package_records):
            return False
        links = list(dict.fromkeys(record["link"] for record in package_records))
        chunks = telegram_message_chunks([{"link": link} for link in links])
        deliveries = pack.setdefault("deliveries", {})
        try:
            for target in self._telegram_targets():
                delivery_key = self._telegram_delivery_key(*target)
                sent_chunks = set(deliveries.get(delivery_key) or [])
                for index, chunk in enumerate(chunks):
                    if index in sent_chunks:
                        continue
                    text = "\n".join(item["link"] for item in chunk)
                    if not self._send_telegram_text(text, target=target):
                        self._write_results(output, cache_path, records)
                        return False
                    sent_chunks.add(index)
                    deliveries[delivery_key] = sorted(sent_chunks)
                    with self._resourceflow_pack_lock:
                        current = self._resourceflow_packs.get(pack["pack_id"])
                        if current:
                            current["deliveries"] = dict(deliveries)
                            current["updated_at"] = time.time()
                            self._save_resourceflow_packs()
            self._write_results(output, cache_path, records)
        except Exception as error:
            logger.warning(
                f"自动生成ED2K链接：完结整包聚合转发失败 {pack.get('title')}："
                f"{type(error).__name__}，保留待重试"
            )
            return False
        configured = self._telegram_targets()
        return bool(configured) and all(
            len(deliveries.get(self._telegram_delivery_key(*target), [])) >= len(chunks)
            for target in configured
        )

    @staticmethod
    def get_render_mode() -> Tuple[str, str]:
        return "vue", "dist/assets"

    def _get_web_login(self):
        with self._web_login_lock:
            if self._web_login is None:
                from .telegram_web import TelegramWebLogin
                from .user_account import TelegramUserAccount
                try:
                    from app.runtime.settings import get_runtime_setting
                    proxy = get_runtime_setting("PROXY")
                except ImportError:
                    proxy = None
                self._web_login = TelegramWebLogin(TelegramUserAccount(Path(self.get_data_path()), proxy=proxy))
            return self._web_login

    async def telegram_account_status(self):
        return await self._get_web_login().call("status")

    async def telegram_account_action(self, change):
        return await self._get_web_login().call(str(change.get("operation") or ""), change.get("values") or {})

    def read_telegram_channel_messages(self, channels: list[str], last_ids: dict):
        """让其他插件复用本插件的 Telethon Session 与文件锁读取频道增量。"""
        from .user_account import TelegramUserAccount
        try:
            from app.runtime.settings import get_runtime_setting
            proxy = get_runtime_setting("PROXY")
        except ImportError:
            from app.core.config import settings
            proxy = settings.PROXY
        account = TelegramUserAccount(Path(self.get_data_path()), proxy=proxy)
        return account.read_channel_messages(channels, last_ids)

    @staticmethod
    def get_command() -> List[Dict[str, Any]]:
        return []

    def _paths(self) -> Tuple[Path, Path, Path]:
        from .cloud_storage import monitor_roots
        roots = monitor_roots(self._folder)
        folder = Path(roots[0]) if roots else Path()
        output = Path(self._output).expanduser() if self._output else (folder if self._folder else Path(self.get_data_path())) / "ed2k.txt"
        cache = Path(self.get_data_path()) / "records.json"
        legacy = output.with_name(f".{output.name}.cache.json")
        if not cache.exists() and legacy.exists():
            records = json.loads(legacy.read_text(encoding="utf-8"))
            self._atomic_write(cache, json.dumps(records, ensure_ascii=False))
        return folder, output, cache

    def _local_roots(self, watching=False, upload_only=False):
        from .cloud_storage import monitor_roots
        folders = []
        if not upload_only and (not watching or self._monitor_enabled):
            folders.extend(monitor_roots(self._folder))
        if self._local_upload_enabled and (not watching or self._local_upload_mode != "mp"):
            folders.extend(monitor_roots(self._local_upload_folder))
        roots = [Path(root) for root in folders]
        unique = {}
        for root in roots:
            unique.setdefault(root.resolve(), root)
        return [root for resolved, root in unique.items() if not self._recursive or not any(
            resolved != parent and resolved.is_relative_to(parent) for parent in unique)]

    def _local_root_for(self, path):
        resolved = path.resolve()
        for root in self._local_roots():
            folder = root.resolve()
            if resolved.is_relative_to(folder) and (self._recursive or resolved.parent == folder):
                return root
        return None

    def _start_monitor(self) -> None:
        if Observer is None or FileSystemEventHandler is None:
            logger.warning("自动生成ED2K链接：watchdog 不可用，实时监控未启动")
            return
        folders = []
        for folder in self._local_roots(watching=True):
            if folder.is_dir():
                folders.append(folder)
            else:
                logger.warning(f"自动生成ED2K链接：监控目录不存在：{folder}")
        if not folders:
            return
        plugin = self

        class Handler(FileSystemEventHandler):
            def _queue(self, path: str) -> None:
                source = Path(path)
                if plugin._monitor_enabled or plugin._upload_root_for(source):
                    plugin._queue_event(source)

            def on_created(self, event):
                if event.is_directory:
                    for path in plugin._iter_files(Path(event.src_path)):
                        self._queue(str(path))
                else:
                    self._queue(event.src_path)

            def on_modified(self, event):
                if not event.is_directory:
                    self._queue(event.src_path)

            def on_moved(self, event):
                if event.is_directory:
                    for path in plugin._iter_files(Path(event.dest_path)):
                        self._queue(str(path))
                else:
                    self._queue(event.dest_path)

        try:
            self._observer = Observer()
            handler = Handler()
            for folder in folders:
                self._observer.schedule(handler, str(folder), recursive=self._recursive)
            self._observer.start()
            logger.info(f"自动生成ED2K链接：已启动实时文件监控，共 {len(folders)} 个目录")
        except Exception as err:
            if self._observer is not None:
                self._observer.stop()
                if self._observer.is_alive():
                    self._observer.join(timeout=10)
            self._observer = None
            logger.error(f"自动生成ED2K链接：启动实时文件监控失败：{err}")

    def _eligible(self, path: Path) -> bool:
        folder, output, cache = self._paths()
        resolved = path.resolve()
        if path.is_symlink() or not path.is_file() or self._local_root_for(path) is None:
            return False
        excluded = {output.resolve(), cache.resolve(), output.with_name(f".{output.name}.cache.json").resolve()}
        excluded.update({self._retry_state_path().resolve(),
                         (Path(self.get_data_path()) / "cancelled_tasks.json").resolve(),
                         (Path(self.get_data_path()) / "local_upload_receipts.json").resolve()})
        if resolved in excluded or path.name.startswith(".ed2k-write-"):
            return False
        if path.suffix.lower() in {".part", ".tmp", ".!qb", ".crdownload"}:
            return False
        extensions = self._extension_set()
        return not extensions or path.suffix.lower().lstrip(".") in extensions

    def _new_batch(self, source: str) -> str:
        with self._condition:
            self._batch_sequence += 1
            batch_id = f"{source}-{self._batch_sequence}"
            self._batches[batch_id] = {"source": source, "created": time.time(), "deadline": time.monotonic() + 1800,
                                       "expected": set(), "results": set(), "sealed": False, "flushing": False,
                                       "contexts": {}, "groups": {}, "group_expected": {}, "group_results": {},
                                       "group_flush_at": {}, "group_flushing": set(), "group_flushed": set()}
        return batch_id

    def _merge_batch_for_group(self, batch_id: str, group_key):
        if not self._telegram_aggregate or group_key is None:
            return batch_id
        with self._condition:
            for candidate_id, candidate in reversed(list(self._batches.items())):
                if candidate_id == batch_id or candidate["flushing"]:
                    continue
                if group_key not in candidate.get("group_expected", {}) or group_key in candidate.get("group_flushing", set()):
                    continue
                if group_key in candidate.get("group_flushed", set()):
                    continue
                return candidate_id
        return batch_id

    def _seal_batch(self, batch_id: str) -> None:
        if not batch_id:
            return
        empty = False
        with self._condition:
            batch = self._batches.get(batch_id)
            if batch:
                batch["sealed"] = True
                now = time.monotonic()
                for group_key in batch.get("group_expected", {}):
                    if group_key not in batch.get("group_flush_at", {}):
                        delay = self._batch_delivery_delay(group_key)
                        batch["group_flush_at"][group_key] = now + delay
                expected_groups = set(batch.get("group_expected", {}))
                complete = batch.get("group_flushed", set()) >= expected_groups
                empty = not expected_groups
                if empty or complete:
                    self._batches.pop(batch_id, None)
        if not empty:
            self._maybe_flush_batch(batch_id)

    def _ready_batch_groups(self, batch, now):
        return [group_key for group_key, expected in batch.get("group_expected", {}).items()
                if group_key not in batch["group_flushing"]
                and group_key not in batch["group_flushed"]
                and batch["group_flush_at"].get(group_key, 0) <= now
                and (expected.issubset(batch["group_results"].get(group_key, set()))
                     or any(key in batch["contexts"]
                            for key in batch["group_results"].get(group_key, set())))]

    def _flush_due_groups(self):
        now = time.monotonic()
        if self._stopping.is_set():
            return
        self._batch_check_at = now + 1
        with self._condition:
            ready = [batch_id for batch_id, batch in self._batches.items()
                     if not batch["flushing"] and self._ready_batch_groups(batch, now)]
        for batch_id in ready:
            if self._stopping.is_set():
                break
            self._maybe_flush_batch(batch_id)

    def _maybe_flush_batch(self, batch_id: str) -> None:
        if not self._lock.acquire(timeout=1):
            return
        try:
            self._flush_ready_batch(batch_id)
        finally:
            self._lock.release()

    def _flush_ready_batch(self, batch_id: str) -> None:
        with self._condition:
            batch = self._batches.get(batch_id)
            if not batch or batch["flushing"]:
                return
            now = time.monotonic()
            ready = self._ready_batch_groups(batch, now)
            if not ready:
                return
            batch["group_flushing"].update(ready)
        try:
            self._flush_batch(batch_id)
        except Exception:
            with self._condition:
                batch = self._batches.get(batch_id)
                if batch:
                    batch["group_flushing"].difference_update(ready)
                    for group_key in ready:
                        batch["group_flush_at"][group_key] = time.monotonic() + 60
            logger.exception(f"自动生成ED2K链接：聚合批次处理异常，60秒后重试：{batch_id}")

    def _expire_batch(self, batch_id: str) -> None:
        with self._condition:
            batch = self._batches.get(batch_id)
        if not batch:
            return
        with self._condition:
            pending = [key for key in batch["expected"] - batch["results"]
                       if self._pending_batches.get(key) == batch_id]
        if pending:
            retry_batch = self._new_batch(f"{batch['source']}-timeout")
            for key in pending:
                with self._condition:
                    self._pending_batches[key] = retry_batch
                    name = self._batch_item_name(key)
                    self._register_batch_item(retry_batch, key, name, merge=False)
                    self._mark_batch_item_result(batch, key)
            self._seal_batch(retry_batch)
            logger.warning(f"自动生成ED2K链接：批次等待超过30分钟，{len(pending)}个未完成文件转入后续批次：{batch_id}")
        self._seal_batch(batch_id)

    def _flush_batch(self, batch_id: str) -> None:
        with self._condition:
            batch = self._batches.get(batch_id)
            group_keys = list(batch.get("group_flushing", set())) if batch else []
        for group_key in group_keys:
            self._flush_group(batch_id, group_key)

    def _flush_group(self, batch_id: str, group_key) -> None:
        with self._condition:
            batch = self._batches.get(batch_id)
            if not batch:
                return
            entries = [(key, context) for key, context in batch["contexts"].items()
                       if batch["groups"].get(key) == group_key
                       and key in batch["group_results"].get(group_key, set())]
        if not entries:
            self._finish_batch_group(batch_id, group_key, entries)
            return
        cache_path = entries[0][1]["cache_path"]
        output = entries[0][1]["output"]
        try:
            records = json.loads(cache_path.read_text(encoding="utf-8")) if cache_path.exists() else {}
        except (OSError, ValueError) as failure:
            raise OSError("无法读取ED2K记录，保留转发批次等待重试") from failure
        eligible = [(key, context, records.get(key)) for key, context in entries]
        eligible = [(key, context, record) for key, context, record in eligible if record
                    and (not context.get("link") or context["link"] == record.get("link"))
                    and (not record.get("upload_mode") or record.get("upload_verified"))
                    and not (
                        record.get("upload_mode")
                        and record.get("upload_terminal") is True
                    )]
        now = time.time()
        link_due = []
        orphan_due = []
        waiting = []
        now_monotonic = time.monotonic()
        for key, context, record in eligible:
            normal_pending = self._telegram_enabled and not record.get("telegram_sent")
            orphan_pending = self._orphan_delivery_enabled(record) and (
                not record.get("ordinary_upload_telegram_sent")
            )
            if normal_pending:
                if now_monotonic >= context.get("link_due_at", 0):
                    link_due.append((key, context, record))
                else:
                    waiting.append((key, context, time.time() + context["link_due_at"] - now_monotonic))
            if orphan_pending:
                if now_monotonic >= context.get("orphan_due_at", 0):
                    orphan_due.append((key, context, record))
                else:
                    waiting.append((key, context, time.time() + context["orphan_due_at"] - now_monotonic))
        grouped = {}
        for key, context, record in link_due:
            grouped.setdefault(group_key, []).append(record)
        if self._telegram_enabled:
            for unsent in grouped.values():
                self._notify_records(unsent, checkpoint=lambda: self._write_results(output, cache_path, records))
            self._write_results(output, cache_path, records)
        if self._ordinary_upload_telegram_enabled or self._instant_upload_telegram_enabled:
            for key, context, record in orphan_due:
                if (self._orphan_delivery_enabled(record)
                        and not record.get("ordinary_upload_telegram_sent")):
                    self._notify_ordinary_upload_record(
                        record, checkpoint=lambda: self._write_results(output, cache_path, records),
                    )
            self._write_results(output, cache_path, records)
        failed = []
        for key, context, unused in eligible:
            record = records.get(key)
            if not record:
                continue
            future_deadlines = [
                deadline for waiting_key, waiting_context, deadline in waiting
                if waiting_key == key and waiting_context is context
            ]
            if future_deadlines:
                continue
            if ((self._telegram_enabled and not record.get("telegram_sent"))
                    or (self._orphan_delivery_enabled(record)
                        and not record.get("ordinary_upload_telegram_sent"))):
                failed.append(context)
                continue
            if not record.get("upload_mode"):
                self._clear_retry_failure(key)
            if context["kind"] == "cloud":
                self._maybe_delete_cloud_source(context["storage"], context["item"], record, output, cache_path, records, self._stopping)
            elif record.get("upload_mode"):
                if (self._orphan_delivery_enabled(record)
                        and not record.get("ordinary_upload_telegram_sent")):
                    failed.append(context)
                    continue
                if not self._telegram_enabled and record.get("ordinary_upload_telegram_sent"):
                    record.update(
                        upload_terminal=True,
                        upload_state="verified",
                        upload_note="ED2K链接已成功投递；任务已终态，后续配置变更不会重新处理",
                    )
                if self._local_upload_delete_cloud_copy and not record.get("upload_cloud_copy_deleted"):
                    self._delete_uploaded_cloud_copy(record, output, cache_path, records)
                if self._local_upload_delete_source and (
                        output is not None or self._telegram_enabled
                        or (self._orphan_delivery_enabled(record) and record.get("ordinary_upload_telegram_sent"))):
                    self._finish_uploaded_local_delete(context["path"], record, output, cache_path, records)
                else:
                    self._clear_retry_failure(key)
                self._settle_local_upload_record(record)
                self._write_results(output, cache_path, records)
            elif self._local_delete_source and (output is not None or self._telegram_enabled):
                path = context["path"]
                try:
                    final = path.stat()
                    if context["signature"] == (final.st_size, final.st_mtime_ns, final.st_ino, final.st_dev) and not self._stopping.is_set():
                        self._unlink_source(path, final)
                        record["source_deleted"] = True
                        record["deleted_at"] = time.time()
                        record.pop("delete_failed", None)
                        self._write_results(output, cache_path, records)
                except OSError:
                    record["delete_failed"] = True
                    self._write_results(output, cache_path, records)
        if failed:
            retry_batch = self._new_batch(f"{batch['source']}-retry")
            for context in failed:
                if context["kind"] == "cloud":
                    from .cloud_storage import fingerprint, record_key
                    item = context["item"]
                    key = record_key(item)
                    identity = fingerprint(item)
                    name = item.get("name") or key
                else:
                    path = context["path"]
                    key = str(path)
                    identity = list(context["signature"][:3])
                    name = path.name
                attempts, exhausted = self._retry_failure(
                    key, context["kind"], identity, name, "Telegram链接尚未全部发送成功"
                )
                if exhausted:
                    logger.error(f"自动生成ED2K链接：{name}：Telegram投递连续失败{attempts}次，达到重试上限({self._retry_limit})")
                    continue
                if context["kind"] == "cloud":
                    self._queue_cloud_file(context["item"], delay=300, batch_id=retry_batch)
                else:
                    self._queue_event(context["path"], delay=60, batch_id=retry_batch)
            self._seal_batch(retry_batch)

        waiting_contexts = {
            id(context): context for _, context, _ in waiting
        }
        self._finish_batch_group(
            batch_id, group_key, entries,
            retain=tuple(waiting_contexts.values()),
            next_due=min((deadline for _, _, deadline in waiting), default=None),
        )

    def _finish_batch_group(self, batch_id, group_key, entries, *, retain=(), next_due=None):
        with self._condition:
            batch = self._batches.get(batch_id)
            if batch:
                retained = {id(context) for context in retain}
                for key, context in entries:
                    if batch["contexts"].get(key) is context and id(context) not in retained:
                        batch["contexts"].pop(key, None)
                batch["group_flushing"].discard(group_key)
                complete = batch["group_expected"].get(group_key, set()).issubset(
                    batch["group_results"].get(group_key, set()))
                remaining = any(batch["groups"].get(key) == group_key for key in batch["contexts"])
                if not complete or remaining:
                    batch["group_flushed"].discard(group_key)
                    if next_due is not None:
                        batch["group_flush_at"][group_key] = time.monotonic() + max(0, next_due - time.time())
                    else:
                        delay = self._batch_delivery_delay(group_key)
                        batch["group_flush_at"][group_key] = time.monotonic() + delay
                else:
                    batch["group_flushed"].add(group_key)
                if batch["sealed"] and batch["group_flushed"] >= set(batch["group_expected"]):
                    self._batches.pop(batch_id, None)

    def _live_batch(self) -> str:
        with self._condition:
            now = time.monotonic()
            expired = self._live_batch_id and now >= self._live_batch_until
            missing = self._live_batch_id and self._live_batch_id not in self._batches
            old_batch = self._live_batch_id if expired or missing else None
            if old_batch:
                self._live_batch_id = None
        if old_batch:
            self._seal_batch(old_batch)
        with self._condition:
            if not self._live_batch_id or self._live_batch_id not in self._batches:
                self._live_batch_id = self._new_batch("local-live")
            self._live_batch_until = time.monotonic() + 10
            return self._live_batch_id

    def _batch_item_name(self, key: str, item=None) -> str:
        if item is not None:
            return str(item.get("name") or item.get("path") or key) if isinstance(item, dict) else str(item)
        pending = self._pending.get(key)
        if isinstance(pending, tuple) and len(pending) > 1 and isinstance(pending[1], dict):
            return str(pending[1].get("name") or pending[1].get("path") or key)
        return Path(key).name if not key.startswith("cloud:") else key

    def _retry_state_path(self) -> Path:
        return Path(self.get_data_path()) / "retry_failures.json"

    def _load_cancelled_tasks(self):
        try:
            entries = json.loads((Path(self.get_data_path()) / "cancelled_tasks.json").read_text(encoding="utf-8"))
            if not isinstance(entries, dict) or any(
                not isinstance(key, str) or not isinstance(value, dict) or not isinstance(value.get("identity"), list)
                for key, value in entries.items()
            ):
                raise ValueError("invalid cancelled task state")
            return entries
        except FileNotFoundError:
            return {}
        except (OSError, ValueError, TypeError):
            logger.error("自动生成ED2K链接：取消任务状态无法读取，已停止启动任务；请检查 cancelled_tasks.json 后重新保存设置")
            raise

    @staticmethod
    def _task_identity(key, signature):
        if key.startswith("cloud:"):
            from .cloud_storage import fingerprint
            return fingerprint(signature)
        return list(signature)

    @classmethod
    def _task_id(cls, key, signature):
        value = [key, cls._task_identity(key, signature)]
        return hashlib.sha256(json.dumps(value, ensure_ascii=False).encode()).hexdigest()

    def _task_cancelled(self, key, signature):
        with self._condition:
            cancelled = self._cancelled_tasks.get(key)
            return bool(cancelled and cancelled["identity"] == self._task_identity(key, signature))

    def cancel_task(self, task_id):
        with self._condition:
            entry = next(((key, signature) for key, (_, signature) in self._pending.items()
                          if not key.startswith("__") and self._task_id(key, signature) == task_id), None)
            if entry is None:
                return {"ok": False, "message": "任务已开始处理、已完成或已变化，请刷新队列"}
            key, signature = entry
            if key == self._active_work_key or (self._movie_hash_job and self._movie_hash_job["key"] == key):
                return {"ok": False, "message": "任务已开始计算，不能作为等待任务取消"}
            if any(key in batch["contexts"] and batch["groups"].get(key) in batch["group_flushing"]
                   for batch in self._batches.values()):
                return {"ok": False, "message": "任务正在完成发送或删源，请刷新队列"}
            cancelled = {**self._cancelled_tasks, key: {
                "identity": self._task_identity(key, signature), "cancelled_at": time.time(),
            }}
            try:
                self._atomic_write(Path(self.get_data_path()) / "cancelled_tasks.json",
                                   json.dumps(cancelled, ensure_ascii=False, indent=2))
            except OSError:
                return {"ok": False, "message": "取消状态保存失败，任务未取消，请检查数据目录权限"}
            self._cancelled_tasks = cancelled
            self._pending.pop(key, None)
            self._pending_batches.pop(key, None)
            for batch in self._batches.values():
                if key in batch["expected"]:
                    batch["contexts"].pop(key, None)
                    self._mark_batch_item_result(batch, key)
            self._clear_retry_failure(key)
            self._condition.notify_all()
        return {"ok": True, "message": "已取消；自动监控、补扫及重启不会重新处理此文件，文件身份变化后视为新任务"}

    def _load_retry_failures(self) -> dict:
        try:
            state = json.loads(self._retry_state_path().read_text(encoding="utf-8"))
            entries = state.get("entries", {})
            if not isinstance(entries, dict):
                raise ValueError("retry entries must be an object")
            return {key: item for key, item in entries.items()
                    if isinstance(key, str) and isinstance(item, dict)
                    and isinstance(item.get("attempts"), int) and item["attempts"] > 0}
        except FileNotFoundError:
            return {}
        except (OSError, ValueError, TypeError):
            logger.warning("自动生成ED2K链接：读取失败任务重试状态失败，将重新计数")
            return {}

    def _save_retry_failures(self) -> None:
        try:
            with self._retry_state_lock:
                self._atomic_write(
                    self._retry_state_path(),
                    json.dumps({"entries": self._retry_failures}, ensure_ascii=False, indent=2),
                )
        except OSError as failure:
            logger.warning(f"自动生成ED2K链接：保存失败任务重试状态失败（{type(failure).__name__}）")

    def _clear_retry_failure(self, key: str) -> None:
        if self._retry_failures.pop(key, None) is not None:
            self._local_failures.pop(key, None)
            self._cloud_failures.pop(key, None)
            self._save_retry_failures()

    def _clear_retry_failures(self, source: str) -> None:
        removed = [key for key, state in self._retry_failures.items() if state.get("source") == source]
        if not removed:
            return
        for key in removed:
            self._retry_failures.pop(key, None)
            self._local_failures.pop(key, None)
            self._cloud_failures.pop(key, None)
        self._save_retry_failures()

    def _retry_failure(self, key: str, source: str, identity, name: str, error: str) -> tuple[int, bool]:
        previous = self._retry_failures.get(key, {})
        attempts = previous.get("attempts", 0) + 1 if previous.get("identity") == identity else 1
        exhausted = attempts > self._retry_limit
        self._retry_failures[key] = {
            "source": source, "identity": identity, "name": name,
            "attempts": attempts, "error": str(error)[:500],
            "failed_at": time.time(), "exhausted": exhausted,
        }
        (self._local_failures if source == "local" else self._cloud_failures)[key] = attempts
        self._save_retry_failures()
        return attempts, exhausted

    @staticmethod
    def _mark_batch_item_result(batch, key: str) -> None:
        batch["results"].add(key)
        if key in batch["groups"]:
            group_key = batch["groups"][key]
            batch["group_results"].setdefault(group_key, set()).add(key)

    def _batch_delivery_delay(self, group_key, *, ordinary_delivery=False) -> float:
        aggregate_delay = (
            self._telegram_aggregate_window
            if self._telegram_enabled and self._telegram_aggregate and group_key is not None
            else 0
        )
        delays = []
        if self._telegram_enabled:
            delays.append(max(float(self._telegram_forward_delay), float(aggregate_delay)))
        if ordinary_delivery:
            delays.append(float(self._orphan_telegram_forward_delay))
        return min((delay for delay in delays if delay > 0), default=0)

    def _needs_deferred_forward(self, record: dict) -> bool:
        normal_delivery = self._telegram_enabled
        ordinary_delivery = self._orphan_delivery_enabled(record)
        return bool(
            (normal_delivery and (self._telegram_aggregate or self._telegram_forward_delay > 0))
            or (ordinary_delivery and self._orphan_telegram_forward_delay > 0)
        )

    def _orphan_delivery_enabled(self, record: dict) -> bool:
        kind = record.get("upload_kind")
        return bool(
            (kind == "ordinary" and self._ordinary_upload_telegram_enabled)
            or (kind == "instant" and self._instant_upload_forward_eligible(record))
        )

    def _instant_upload_forward_eligible(self, record: dict) -> bool:
        if not self._instant_upload_telegram_enabled or not self._instant_upload_forward_since:
            return False
        try:
            return float(record.get("generated_at", 0)) >= self._instant_upload_forward_since
        except (TypeError, ValueError):
            return False

    def _forward_delay_seconds(self, record: dict) -> int:
        ordinary_delivery = self._orphan_delivery_enabled(record)
        if not self._telegram_enabled and not ordinary_delivery:
            return 0
        group_key = (
            telegram_aggregate_key(record.get("name", ""))
            if self._telegram_enabled and self._telegram_aggregate else None
        )
        link_delay = float(self._telegram_forward_delay) if self._telegram_enabled else 0
        orphan_delay = float(self._orphan_telegram_forward_delay) if ordinary_delivery else 0
        return int(min((delay for delay in (link_delay, orphan_delay) if delay > 0), default=0))

    def _remember_forward_delay(self, record: dict) -> int:
        link_delay = 0
        if self._telegram_enabled:
            link_delay = self._telegram_forward_delay
        orphan_delay = (
            self._orphan_telegram_forward_delay
            if self._orphan_delivery_enabled(record) else 0
        )
        if link_delay > 0:
            record["telegram_forward_delay_seconds"] = int(link_delay)
        else:
            record.pop("telegram_forward_delay_seconds", None)
        if orphan_delay > 0:
            record["ordinary_upload_telegram_forward_delay_seconds"] = int(orphan_delay)
        else:
            record.pop("ordinary_upload_telegram_forward_delay_seconds", None)
        if link_delay > 0 or orphan_delay > 0:
            record["telegram_forward_ready_at"] = time.time()
        else:
            record.pop("telegram_forward_ready_at", None)
        return min((delay for delay in (link_delay, orphan_delay) if delay > 0), default=0)

    def _defer_batch_context(self, key: str, context: dict, name: str, batch_id=None) -> None:
        created = batch_id is None or batch_id not in self._batches
        if created:
            batch_id = self._new_batch("telegram-delivery")
        batch_id = self._register_batch_item(batch_id, key, name)
        with self._condition:
            batch = self._batches.get(batch_id)
            if not batch:
                return
            group_key = batch["groups"][key]
            context["batch_group"] = group_key
            context["link_due_at"] = time.monotonic() + (
                self._telegram_forward_delay if self._telegram_enabled else 0
            )
            context["orphan_due_at"] = time.monotonic() + (
                self._orphan_telegram_forward_delay if context.get("ordinary_delivery") else 0
            )
            batch["contexts"][key] = context
            self._mark_batch_item_result(batch, key)
            batch["group_flush_at"][group_key] = max(
                batch["group_flush_at"].get(group_key, 0),
                time.monotonic() + self._batch_delivery_delay(
                    group_key,
                    ordinary_delivery=bool(context.get("ordinary_delivery")),
                ),
            )
            if created:
                batch["sealed"] = True
            self._condition.notify_all()

    def _register_batch_item(self, batch_id: str, key: str, name: str = None, *, merge=True) -> str:
        with self._condition:
            batch = self._batches.get(batch_id)
            if batch:
                item_name = name or self._batch_item_name(key)
                group_key = telegram_aggregate_key(item_name) if self._telegram_aggregate else ("__single__", key)
                target_batch_id = self._merge_batch_for_group(batch_id, group_key) if merge and key not in batch["expected"] else batch_id
                if target_batch_id != batch_id:
                    batch = self._batches.get(target_batch_id)
                if batch:
                    new_item = key not in batch["group_expected"].get(group_key, set()) or group_key in batch["group_flushed"]
                    if key in batch["groups"]:
                        previous_group = batch["groups"][key]
                        batch["group_results"].get(previous_group, set()).discard(key)
                        if previous_group != group_key:
                            batch["group_expected"].get(previous_group, set()).discard(key)
                    batch["results"].discard(key)
                    batch["contexts"].pop(key, None)
                    batch["expected"].add(key)
                    batch["groups"][key] = group_key
                    batch["group_expected"].setdefault(group_key, set()).add(key)
                    batch["group_results"].setdefault(group_key, set())
                    batch["group_flushed"].discard(group_key)
                    delay = self._batch_delivery_delay(group_key)
                    if new_item:
                        batch["group_flush_at"][group_key] = time.monotonic() + delay
                    return target_batch_id
        return batch_id

    def _discard_pending_event(self, key: str) -> None:
        with self._condition:
            self._pending.pop(key, None)
            completed_batch = self._pending_batches.pop(key, None)
            if completed_batch in self._batches:
                self._mark_batch_item_result(self._batches[completed_batch], key)
            self._condition.notify_all()
        if completed_batch:
            self._maybe_flush_batch(completed_batch)

    def _queue_event(self, path: Path, delay=None, batch_id=None, recovery=None) -> None:
        if self._stopping.is_set():
            return
        try:
            if not self._eligible(path):
                return
            stat = path.stat()
            if recovery is None:
                cache_path = self._paths()[2]
                records = json.loads(cache_path.read_text(encoding="utf-8")) if cache_path.exists() else {}
                recovery = {"records": records}
            record = recovery["records"].get(str(path.resolve()))
            if self._local_upload_mode == "mp" and self._upload_root_for(path):
                receipt = self._mp_upload_receipt(path, stat, allow_recheck=True)
                if not receipt or (receipt["identity"][1] != stat.st_mtime_ns and self._local_upload_terminal(record)):
                    return
            if self._local_upload_terminal(record, path, stat):
                if record.get("upload_terminal") is not True:
                    record["upload_terminal"] = True
                    self._write_results(None, self._paths()[2], recovery["records"])
                self._discard_pending_event(str(path.resolve()))
                self._remove_local_upload_queue(str(path.resolve()))
                return
            if self._upload_root_for(path):
                key = str(path.resolve())
                failure = self._retry_failures.get(key)
                if failure:
                    if failure.get("identity") != [stat.st_size, stat.st_mtime_ns, stat.st_ino]:
                        self._clear_retry_failure(key)
                    elif failure.get("attempts", 0) > self._retry_limit:
                        self._discard_pending_event(key)
                        self._remove_local_upload_queue(key)
                        return
                if self._local_upload_recovery_complete(path, stat, record, recovery):
                    with self._condition:
                        self._pending.pop(key, None)
                        completed_batch = self._pending_batches.pop(key, None)
                        if completed_batch in self._batches:
                            self._mark_batch_item_result(self._batches[completed_batch], key)
                        self._condition.notify_all()
                    if completed_batch:
                        self._maybe_flush_batch(completed_batch)
                    return
                if self._local_upload_verification_complete(
                    path, stat, record, recovery.get("upload_scope"),
                ):
                    self._discard_pending_event(key)
                    self._queue_local_upload(path, record["local_identity"])
                    return
                if self._local_upload_enabled:
                    identity = local_identity(stat)
                    with self._local_upload_queue_lock:
                        queued_upload = self._local_upload_queue.get(key)
                    if queued_upload and queued_upload.get("identity") == identity:
                        self._discard_pending_event(key)
                        return
            elif self._local_recovery_complete(path, stat, record):
                return
            signature = (stat.st_size, stat.st_mtime_ns, stat.st_ino)
            with self._condition:
                if self._task_cancelled(str(path), signature):
                    return
                movie_job = self._movie_hash_job
                if movie_job and movie_job["key"] == str(path) and not movie_job["done"]:
                    if signature == movie_job["signature"]:
                        return
                    batch_id = movie_job["batch_id"] or batch_id
            failure = self._retry_failures.get(str(path))
            if failure:
                if failure.get("identity") != list(signature):
                    self._clear_retry_failure(str(path))
                elif failure.get("attempts", 0) > self._retry_limit:
                    return
            batch_id = batch_id or self._active_batch_id or self._live_batch()
            completed_old = None
            with self._condition:
                if self._task_cancelled(str(path), signature):
                    return
                old_batch = self._pending_batches.get(str(path))
                if old_batch and old_batch != batch_id:
                    old_state = self._batches.get(old_batch)
                    if old_state:
                        self._mark_batch_item_result(old_state, str(path))
                        completed_old = old_batch
                self._pending[str(path)] = (time.monotonic() + (max(1, self._min_age) if delay is None else delay), signature)
                batch_id = self._register_batch_item(batch_id, str(path), path.name)
                self._pending_batches[str(path)] = batch_id
                self._condition.notify()
            if completed_old:
                self._maybe_flush_batch(completed_old)
        except OSError:
            return

    def _local_recovery_complete(self, path, stat, record):
        if (
            not record or record.get("upload_mode") or record.get("source_type") == "cloud"
            or record_problem(record) or record.get("size") != stat.st_size
            or record.get("mtime_ns") != stat.st_mtime_ns
        ):
            return False
        if record.get("inode") is not None and (
            record.get("inode"), record.get("device"), record.get("ctime_ns")
        ) != (stat.st_ino, stat.st_dev, stat.st_ctime_ns):
            return False
        if self._telegram_enabled and (
            not record.get("telegram_sent") or record.get("telegram_target") != self._telegram_target_key()
        ):
            return False
        if self._local_delete_source and not record.get("source_deleted"):
            return False
        return True

    def _pending_order(self, key, entry, position, now):
        due, signature = entry
        ready = due <= now
        completed_movie = self._movie_hash_job and self._movie_hash_job["key"] == key and self._movie_hash_job["done"]
        return (not self._can_process_pending(key, signature), not ready, 0 if ready else due,
                not completed_movie, key != "__cloud_scan__", position)

    def _next_pending_key(self):
        now = time.monotonic()
        candidates = [(self._pending_order(key, entry, position, now), key)
                      for position, (key, entry) in enumerate(self._pending.items())]
        if not candidates:
            return None
        order, key = min(candidates)
        return key if not order[0] else None

    def _can_process_pending(self, key, item):
        job = self._movie_hash_job
        if not job or key.startswith("__"):
            return True
        if key == job["key"]:
            return job["done"]
        name = item.get("name", "") if isinstance(item, dict) else Path(key).name
        path = item.get("path", "") if isinstance(item, dict) else key
        return media_kind(name, path) == "series"

    def _local_hash(self, path, initial):
        key = str(path)
        if not self._movie_series_parallel or self._active_work_key != key or media_kind(path.name, key) != "movie":
            return ed2k_hash(path, self._stopping,
                             progress=lambda done, size: self._update_local_hash_progress(path, done, size))
        identity = (initial.st_size, initial.st_mtime_ns, initial.st_ino, initial.st_dev, initial.st_ctime_ns)
        stopping = self._stopping
        return self._background_movie_hash(
            key, identity, (initial.st_size, initial.st_mtime_ns, initial.st_ino),
            path.name, initial.st_size, "本地",
            lambda progress, on_retry: ed2k_hash(path, stopping, progress=progress),
        )

    def _cloud_hash(self, storage, item, delete_evidence_scope):
        from .cloud_storage import fingerprint, hash_remote, record_key
        reader = CloudHashReader(storage, self._cloud_request_lock)
        stopping = self._stopping
        digest = lambda data: _CryptoMD4.new(data).digest() if _CryptoMD4 else _md4(data)
        def calculate(progress, on_retry):
            return hash_remote(reader, item, stopping, digest, ED2K_PART_SIZE, progress,
                               read_timeout=self._cloud_read_timeout, on_retry=on_retry)
        key = record_key(item)
        if not self._movie_series_parallel or self._active_work_key != key or media_kind(item["name"], item["path"]) != "movie":
            def progress(done, size):
                self._cloud_status.update(bytes_read=done, size=size, reconnecting=False, updated_at=time.time())
                self._flush_due_groups()
            def on_retry(attempt):
                self._cloud_status.update(reconnecting=True, stream_retries=attempt)
                self._flush_due_groups()
            return calculate(progress, on_retry)
        return self._background_movie_hash(
            key, fingerprint(item), dict(item), item["name"], item["size"], "网盘", calculate,
            context={"item": dict(item), "delete_evidence_scope": delete_evidence_scope},
        )

    def _background_movie_hash(self, key, identity, signature, name, size, source, calculate_hash, context=None):
        with self._condition:
            job = self._movie_hash_job
            if job and job["key"] == key and job["done"]:
                if job["identity"] == identity:
                    if job.get("error") is not None:
                        raise job["error"]
                    return job["result"]
                self._movie_hash_job = None
            if self._movie_hash_job is not None:
                raise RuntimeError("电影计算位已被占用")
            job = {
                "key": key, "identity": identity, "done": False, "signature": signature,
                "batch_id": self._active_batch_id, "context": context or {},
                "progress": {"name": name, "size": size, "bytes_read": 0, "source": source,
                             "status": "active", "stage": "电影后台计算 ED2K 哈希",
                             "started_at": time.time()},
            }
            self._movie_hash_job = job
        stopping = self._stopping
        def progress(done, size):
            with self._condition:
                job["progress"].update(bytes_read=done, size=size, updated_at=time.time(),
                                       stage="电影后台计算 ED2K 哈希")
        def on_retry(attempt):
            with self._condition:
                job["progress"].update(stage=f"网盘电影断线重连／续读中（第{attempt}次）", updated_at=time.time())
        def calculate():
            try:
                job["result"] = calculate_hash(progress, on_retry)
            except Exception as failure:
                job["error"] = failure
            finally:
                with self._condition:
                    job["done"] = True
                    job["progress"]["stage"] = "电影计算结束，等待校验与保存"
                    if not stopping.is_set():
                        self._pending.setdefault(key, (time.monotonic(), job["signature"]))
                        self._pending_batches.setdefault(key, job["batch_id"])
                    self._condition.notify_all()
        self._movie_hash_thread = threading.Thread(target=calculate, name="ed2k-movie-hash", daemon=True)
        try:
            self._movie_hash_thread.start()
        except Exception:
            with self._condition:
                self._movie_hash_job = None
            raise
        raise HashDeferred()

    def _work(self) -> None:
        while not self._stopping.is_set():
            self._scan_resourceflow_packs()
            flush = []
            seal = []
            expired = []
            with self._condition:
                now = time.monotonic()
                if self._live_batch_id and now >= self._live_batch_until:
                    seal.append(self._live_batch_id)
                    self._live_batch_id = None
                ready = [batch_id for batch_id, batch in self._batches.items()
                         if not batch["flushing"]
                         and self._ready_batch_groups(batch, now)]
                expired = [batch_id for batch_id, batch in self._batches.items()
                           if not batch["sealed"] and batch["source"] != "cloud-scan"
                           and time.monotonic() >= batch["deadline"]]
                flush.extend(ready)
                flush.extend(expired)
                if flush or seal:
                    key = None
                    signature = None
                elif not self._pending:
                    self._condition.wait(timeout=1)
                    continue
                else:
                    key = self._next_pending_key()
                    if key is None:
                        self._condition.wait(timeout=1)
                        continue
                    due, signature = self._pending[key]
                    remaining = due - time.monotonic()
                    if remaining > 0:
                        self._condition.wait(timeout=min(remaining, 1))
                        continue
                    del self._pending[key]
                    batch_id = self._pending_batches.pop(key, None)
                    self._active_work_key = key
            for batch_id in seal:
                try:
                    self._seal_batch(batch_id)
                except Exception:
                    logger.exception(f"自动生成ED2K链接：批次封口异常，后台工作线程继续运行：{batch_id}")
            for batch_id in flush:
                try:
                    if batch_id in expired:
                        self._expire_batch(batch_id)
                    else:
                        self._maybe_flush_batch(batch_id)
                except Exception:
                    logger.exception(f"自动生成ED2K链接：批次处理异常，后台工作线程继续运行：{batch_id}")
            if key is None:
                continue
            self._active_batch_id = batch_id
            self._active_work_key = key
            self._hash_deferred = False
            try:
                self._work_item(key, signature)
            except Exception as failure:
                logger.exception(f"自动生成ED2K链接：后台任务异常，工作线程继续运行：{self._batch_item_name(key, signature)}")
                if key.startswith("__"):
                    continue
                if key.startswith("cloud:") and isinstance(signature, dict):
                    from .cloud_storage import fingerprint
                    source = "cloud"
                    identity = fingerprint(signature)
                    name = self._batch_item_name(key, signature)
                else:
                    source = "local"
                    identity = list(signature) if isinstance(signature, tuple) else None
                    name = self._batch_item_name(key, signature)
                attempts, exhausted = self._retry_failure(
                    key, source, identity, name, f"{type(failure).__name__}: {failure}"
                )
                if exhausted:
                    logger.error(f"自动生成ED2K链接：{name}：后台任务连续失败{attempts}次，达到重试上限({self._retry_limit})，停止自动重试")
                elif source == "cloud":
                    self._queue_cloud_file(signature, delay=300)
                else:
                    self._queue_event(Path(key), delay=60)
            finally:
                self._active_batch_id = None
                self._active_work_key = None
            if self._hash_deferred:
                continue
            with self._condition:
                if self._movie_hash_job and self._movie_hash_job["key"] == key and self._movie_hash_job["done"]:
                    self._movie_hash_job = None
            with self._condition:
                still_pending = key in self._pending
                state = self._batches.get(batch_id) if batch_id and not still_pending else None
                if state:
                    self._mark_batch_item_result(state, key)
            if state:
                self._maybe_flush_batch(batch_id)

    def _work_item(self, key, signature):
            path = Path(key)
            try:
                if key == "__cloud_scan__":
                    self._cloud_scan_step()
                    return
                if key.startswith("cloud:"):
                    self._process_cloud_file(signature)
                    return
                stat = path.stat()
                if signature != (stat.st_size, stat.st_mtime_ns, stat.st_ino):
                    self._queue_event(path)
                    return
                self._local_active = {
                    "name": path.name, "path": str(path), "size": stat.st_size, "bytes_read": 0,
                    "stage": "正在检查文件", "started_at": time.time(),
                }
                self._process_file(path)
            except HashDeferred:
                self._hash_deferred = True
                if key.startswith("cloud:"):
                    self._cloud_status.update(file="", reconnecting=False)
                return
            except InterruptedError:
                return
            except Exception as err:
                if key == "__cloud_scan__":
                    from .cloud_storage import CloudError
                    detail = str(err) if isinstance(err, CloudError) else f"网盘任务失败（{type(err).__name__}）"
                    self._cloud_status.update(error=detail, file="")
                    logger.warning(f"自动生成ED2K链接：网盘目录补扫失败：{detail}")
                    self._cloud_iterator = None
                    self._cloud_adapter = None
                    self._cloud_status["scanning"] = False
                    self._seal_batch(self._cloud_scan_batch_id)
                    self._cloud_scan_batch_id = None
                    return
                if key.startswith("cloud:"):
                    from .cloud_storage import CloudError
                    detail = str(err) if isinstance(err, CloudError) else f"网盘任务失败（{type(err).__name__}）"
                    self._cloud_status.update(error=detail, file="")
                    filename = signature.get("name", "未知文件") if isinstance(signature, dict) else "未知文件"
                    logger.warning(f"自动生成ED2K链接：{filename}：{detail}")
                    from .cloud_storage import fingerprint
                    identity = fingerprint(signature) if isinstance(signature, dict) else None
                    failures, exhausted = self._retry_failure(key, "cloud", identity, filename, detail)
                    if exhausted:
                        self._cloud_status.update(reconnecting=False, error_key=key, retry_at=None)
                        logger.error(f"自动生成ED2K链接：{filename}：已连续失败{failures}次，达到重试上限({self._retry_limit})，已停止自动重试：{detail}")
                    else:
                        delay = min(3600, 300 * 2 ** min(failures - 1, 3))
                        self._cloud_status.update(reconnecting=False, error_key=key, retry_at=time.time() + delay)
                        self._queue_cloud_file(signature, delay=delay)
                    return
                if isinstance(err, FileNotFoundError):
                    self._empty_files_waiting.discard(key)
                    return
                try:
                    self._record_upload_error(path, err)
                except (OSError, ValueError):
                    logger.warning("自动生成ED2K链接：上传失败状态未能保存，仍保留本地文件")
                identity = list(signature) if isinstance(signature, tuple) else None
                failures, exhausted = self._retry_failure(key, "local", identity, path.name, f"{type(err).__name__}: {err}")
                if exhausted:
                    logger.error(f"自动生成ED2K链接：本地文件处理失败，已连续失败{failures}次，达到重试上限({self._retry_limit})，停止自动重试：{path}：{type(err).__name__}: {err}")
                else:
                    delay = min(300, 60 * 2 ** min(failures - 1, 2))
                    logger.warning(f"自动生成ED2K链接：本地文件处理失败，{delay}秒后重试（第{failures}/{self._retry_limit}次）：{path}：{type(err).__name__}: {err}")
                    self._queue_event(path, delay=delay)
            finally:
                if not key.startswith("cloud:") and key != "__cloud_scan__":
                    self._local_active = None

    def cloud_status(self) -> dict:
        from .cloud_storage import available_storages
        try:
            storages = available_storages()
        except Exception:
            storages = []
        with self._condition:
            pending = sum(key.startswith("cloud:") for key in self._pending)
        return {"ok": True, "storages": storages, "enabled": self._cloud_enabled,
                "pending": pending, "scan_enabled": self._cloud_scan_enabled, "life_enabled": self._cloud_monitor_enabled,
                "life_source": self._cloud_life_source, **self._cloud_status}

    def poll_cloud_events(self) -> None:
        if not self._enabled or not self._cloud_enabled or not self._cloud_monitor_enabled or self._stopping.is_set():
            return
        if time.monotonic() < self._cloud_life_retry_after:
            return
        life_lock = self._cloud_life_lock
        if not life_lock.acquire(blocking=False):
            return
        stopping = self._stopping
        try:
            from .cloud_storage import CloudStorage, CloudError
            storage = self._cloud_adapter or CloudStorage(self._cloud_storage)
            backlog_full = self._cloud_life_source == "shared" and len(self._cloud_life_candidates) > 448
            with self._cloud_request_lock:
                events = [] if backlog_full else storage.life_events(self._cloud_life_source, after_id=self._cloud_life_cursor, since_time=self._cloud_life_started)
            if stopping.is_set() or stopping is not self._stopping:
                return
            parsed = []
            for event in events:
                try:
                    parsed.append((int(event["id"]), int(event["type"]), float(event.get("update_time") or 0), event))
                except (ValueError, TypeError, KeyError):
                    continue
            new = [entry for entry in parsed if entry[0] > self._cloud_life_cursor and entry[2] >= self._cloud_life_started]
            if parsed:
                self._cloud_life_cursor = max(self._cloud_life_cursor, max(entry[0] for entry in parsed))
            self._cloud_status.update(life_last_poll=time.time(), life_truncated=backlog_full or len(events) >= 64)
            latest = getattr(storage, "life_source_latest", None)
            if self._cloud_life_source == "shared" and isinstance(latest, (int, float)):
                self._cloud_status["life_source_latest"] = latest
                self._cloud_status["life_source_notice"] = "复用事件库已有15分钟未出现新记录；可能暂无事件，也可能115插件正等待整理任务或监听延迟。最近检查不代表115端实时同步；定时补扫仍独立生效。" if time.time() - latest > 900 else ""
            now = time.monotonic()
            for file_id, candidate in list(self._cloud_life_candidates.items()):
                if candidate["expires"] <= now or candidate["attempts"] >= 10:
                    self._cloud_life_candidates.pop(file_id, None)
                    reason = candidate.get("reason") or "文件详情尚未就绪"
                    if reason not in CLOUD_LIFE_SILENT_SKIP_REASONS:
                        logger.info(f"自动生成ED2K链接：生活事件文件复查到期，未加入计算队列：文件ID {file_id}；最后原因：{reason}；如确认符合条件可手动补扫")
            for _, event_type, _, event in sorted(new, key=lambda entry: entry[0]):
                try:
                    file_id = str(int(event["file_id"]))
                    is_file = int(event["file_category"]) != 0
                except (KeyError, TypeError, ValueError):
                    continue
                if event_type == 22:
                    self._cloud_life_candidates.pop(file_id, None)
                    continue
                if not is_file:
                    continue
                candidate = self._cloud_life_candidates.get(file_id)
                if event_type in {20, 24} and candidate:
                    candidate["event"] = event
                    candidate["due"] = min(candidate["due"], now)
                elif event_type in {1, 2, 5, 6, 14, 23}:
                    if candidate:
                        candidate["event"] = event
                    elif len(self._cloud_life_candidates) < 512:
                        self._cloud_life_candidates[file_id] = {"event": event, "expires": now + 900, "attempts": 0, "due": now}
                    else:
                        logger.warning("自动生成ED2K链接：生活事件待复查文件达到512项上限，请按需手动补扫")
            queued = 0
            checks = 0
            ready_items = []
            lookup_failures = 0
            lookup_retry_delays = []
            for file_id, candidate in sorted(self._cloud_life_candidates.items(), key=lambda entry: entry[1]["due"]):
                if checks >= 8 or stopping.is_set() or stopping is not self._stopping:
                    break
                if candidate["due"] > now:
                    continue
                checks += 1
                candidate["attempts"] += 1
                candidate["due"] = now + 60
                try:
                    with self._cloud_request_lock:
                        item = storage.item_from_life_event(candidate["event"])
                except Exception as failure:
                    if stopping.is_set() or stopping is not self._stopping:
                        return
                    lookup_failures += 1
                    retry_delay = min(300, 60 * 2 ** min(candidate["attempts"] - 1, 3))
                    candidate["due"] = now + retry_delay
                    candidate["reason"] = str(failure) if isinstance(failure, CloudError) else f"生活事件文件路径查询失败（{type(failure).__name__}）"
                    candidate["lookup_failed"] = True
                    lookup_retry_delays.append(retry_delay)
                    if candidate["attempts"] == 1:
                        logger.info(f"自动生成ED2K链接：生活事件文件路径查询暂时失败，单文件退避复查：文件ID {file_id}（{type(failure).__name__}）")
                    continue
                if stopping.is_set() or stopping is not self._stopping:
                    return
                candidate.pop("lookup_failed", None)
                reason = self._cloud_item_skip_reason(item) if item else "文件路径或详情尚未就绪"
                candidate["reason"] = reason
                label = item.get("name") if item else None
                label = label or f"文件ID {file_id}"
                if item and not reason:
                    ready_items.append(item)
                    self._cloud_life_candidates.pop(file_id, None)
                elif candidate["attempts"] >= 10:
                    self._cloud_life_candidates.pop(file_id, None)
                    if reason not in CLOUD_LIFE_SILENT_SKIP_REASONS:
                        logger.info(f"自动生成ED2K链接：生活事件文件复查10次未加入队列：{label}（文件ID {file_id}）；原因：{reason}；如确认符合条件可手动补扫")
                elif candidate["attempts"] == 1 and reason not in CLOUD_LIFE_SILENT_SKIP_REASONS:
                    logger.info(f"自动生成ED2K链接：新增事件暂未加入队列，保留限次复查：{label}（文件ID {file_id}）；原因：{reason}")
            life_batch_id = self._new_batch("cloud-life") if ready_items else None
            with self._condition:
                for item in sorted(ready_items, key=lambda item: filename_order(item["path"])):
                    if self._queue_cloud_file(item, batch_id=life_batch_id):
                        queued += 1
            if life_batch_id:
                self._seal_batch(life_batch_id)
            self._cloud_status["life_events"] += queued
            self._cloud_life_failures = 0
            self._cloud_life_retry_after = 0
            if lookup_failures:
                self._cloud_status.update(
                    life_error=f"{lookup_failures}个新增事件的文件路径暂时查询失败，已单独退避复查；其他候选继续处理",
                    life_retry_at=time.time() + min(lookup_retry_delays),
                )
            else:
                self._cloud_status.update(life_error="", life_retry_at=None)
        except Exception as failure:
            if stopping is self._stopping and not stopping.is_set():
                self._cloud_status["life_error"] = str(failure) if isinstance(failure, CloudError) else f"生活事件读取失败（{type(failure).__name__}），定时补扫仍可用"
                self._cloud_life_failures = min(5, self._cloud_life_failures + 1)
                delay = min(3600, 300 * 2 ** (self._cloud_life_failures - 1))
                self._cloud_life_retry_after = time.monotonic() + delay
                self._cloud_status["life_retry_at"] = time.time() + delay
        finally:
            life_lock.release()

    def _cloud_succeeded(self, key):
        self._clear_retry_failure(key)
        if self._cloud_status.get("error_key") == key:
            self._cloud_status.update(error="", error_key="", retry_at=None)

    def queue_cloud_scan(self, retry_failed=False) -> dict:
        if not self._enabled or not self._cloud_enabled or self._worker is None:
            return {"ok": False, "message": "请先启用插件，并保存网盘来源、目录和增量计划"}
        if retry_failed:
            self._clear_retry_failures("cloud")
        with self._condition:
            if not self._cloud_status["scanning"] and "__cloud_scan__" not in self._pending:
                self._pending["__cloud_scan__"] = (time.monotonic(), None)
                self._condition.notify_all()
        return {"ok": True, "message": "网盘增量扫描已加入后台队列；不会删除网盘文件，首次读取会消耗完整文件流量"}

    def _queue_cloud_file(self, item: dict, delay=0, batch_id=None) -> bool:
        from .cloud_storage import fingerprint, record_key
        if self._stopping.is_set():
            return False
        key = record_key(item)
        if self._task_cancelled(key, item):
            return False
        with self._condition:
            movie_job = self._movie_hash_job
            if movie_job and movie_job["key"] == key and not movie_job["done"]:
                if fingerprint(item) == movie_job["identity"]:
                    return True
                batch_id = movie_job["batch_id"] or batch_id
        failure = self._retry_failures.get(key)
        if failure:
            if failure.get("identity") != fingerprint(item):
                self._clear_retry_failure(key)
            elif failure.get("attempts", 0) > self._retry_limit:
                return False
        batch_id = batch_id or self._active_batch_id
        created_batch = False
        if batch_id is None:
            with self._condition:
                batch_id = self._pending_batches.get(key)
            if batch_id is None:
                batch_id = self._new_batch("cloud-retry")
                created_batch = True
        with self._condition:
            if self._task_cancelled(key, item):
                return False
            if key not in self._pending:
                self._pending[key] = (time.monotonic() + delay, item)
                batch_id = self._register_batch_item(batch_id, key, self._batch_item_name(key, item))
                self._pending_batches[key] = batch_id
                queued = True
            else:
                queued = False
            self._condition.notify_all()
        if created_batch:
            self._seal_batch(batch_id)
        return queued

    def _cloud_item_is_eligible(self, item: dict) -> bool:
        return not self._cloud_item_skip_reason(item)

    def _cloud_item_skip_reason(self, item: dict) -> str:
        from .cloud_storage import allowed_roots, record_key
        if not allowed_roots(item, self._cloud_storage, self._cloud_folder):
            return "不在所选网盘存储或监控目录"
        if self._task_cancelled(record_key(item), item):
            return "用户已取消任务"
        if not allowed_roots(item, self._cloud_storage, self._cloud_folder, self._cloud_recursive):
            return "子目录未开启监控"
        try:
            size = int(item.get("size") or 0)
        except (TypeError, ValueError):
            return "文件大小无效"
        suffix = Path(item.get("name") or item.get("path") or "").suffix.lower()
        extensions = self._extension_set()
        if size <= 0:
            return "文件大小尚为0，等待写入或元数据更新"
        if size < minimum_file_bytes(self._min_file_size):
            return "小于生成链接最小文件大小"
        if suffix in {".part", ".tmp", ".!qb", ".crdownload"}:
            return "临时下载文件，等待完成"
        if extensions and suffix.lstrip(".") not in extensions:
            return "扩展名不符合过滤设置"
        return ""

    def _cloud_scan_step(self) -> None:
        from .cloud_storage import CloudStorage, CloudError, monitor_roots
        if self._stopping.is_set() or not self._cloud_enabled:
            return
        if self._cloud_iterator is None:
            self._cloud_scan_batch_id = self._new_batch("cloud-scan")
            self._cloud_adapter = CloudStorage(self._cloud_storage)
            adapter = self._cloud_adapter
            roots = monitor_roots(self._cloud_folder, cloud=True, recursive=self._cloud_recursive)

            def walk_roots():
                for root in roots:
                    if self._stopping.is_set():
                        return
                    try:
                        yield from adapter.walk(root, self._cloud_recursive, self._stopping)
                    except CloudError as failure:
                        self._cloud_status["error"] = f"目录 {root}：{failure}"
                        logger.warning(f"自动生成ED2K链接：网盘目录补扫未完成：{root}：{failure}")
                        yield None

            self._cloud_iterator = walk_roots()
            self._cloud_status.update(scanning=True, error="")
        with self._condition:
            count = sum(key.startswith("cloud:") for key in self._pending)
        if count < 512:
            for index in range(min(32, 512 - count)):
                try:
                    with self._cloud_request_lock:
                        item = next(self._cloud_iterator)
                except StopIteration:
                    self._cloud_iterator = None
                    self._cloud_status.update(scanning=False, last_scan=time.time())
                    self._seal_batch(self._cloud_scan_batch_id)
                    self._cloud_scan_batch_id = None
                    return
                if item is None:
                    break
                if self._cloud_item_is_eligible(item):
                    self._queue_cloud_file(item, batch_id=self._cloud_scan_batch_id)
        with self._condition:
            self._pending["__cloud_scan__"] = (time.monotonic() + 1, None)

    def _process_cloud_file(self, item: dict) -> None:
        from .cloud_storage import CloudStorage, CloudError, fingerprint, fingerprint_matches, record_key, legacy_record_key
        if not self._cloud_enabled or self._stopping.is_set() or not self._cloud_item_is_eligible(item):
            return
        stopping = self._stopping
        import datetime
        delete_scope_at_start = self._cloud_delete_scope if self._cloud_delete_source and self._cloud_delete_enabled else ""
        modified = item.get("modify_time")
        if isinstance(modified, (int, float)):
            modified_at = modified / 1000 if modified > 10_000_000_000 else modified
        elif isinstance(modified, str):
            try:
                modified_at = float(modified)
                if modified_at > 10_000_000_000:
                    modified_at /= 1000
            except ValueError:
                try:
                    modified_at = datetime.datetime.fromisoformat(modified.replace("Z", "+00:00")).timestamp()
                except ValueError:
                    modified_at = None
        else:
            modified_at = None
        if self._min_age and modified_at is not None and modified_at + self._min_age > time.time():
            self._queue_cloud_file(item, delay=max(60, min(self._min_age, int(modified_at + self._min_age - time.time()))))
            return
        if self._min_age and modified_at is None:
            observation_key = record_key(item)
            now = time.monotonic()
            observed = self._cloud_observed.get(observation_key)
            if not observed or observed[0] != fingerprint(item):
                if len(self._cloud_observed) >= 2048:
                    self._cloud_observed.pop(next(iter(self._cloud_observed)))
                self._cloud_observed[observation_key] = (fingerprint(item), now)
                self._queue_cloud_file(item, delay=max(60, self._min_age))
                return
            if now - observed[1] < self._min_age:
                self._queue_cloud_file(item, delay=max(1, int(self._min_age - (now - observed[1]))))
                return
        with self._lock:
            storage = self._cloud_adapter or CloudStorage(self._cloud_storage)
            _, output, cache_path = self._paths()
            output = output if self._output_enabled else None
            records = json.loads(cache_path.read_text(encoding="utf-8")) if cache_path.exists() else {}
            if self._skip_uploaded_cloud(storage, item, records):
                self._cloud_succeeded(record_key(item))
                return
            key = record_key(item)
            record = records.get(key)
            old_key = legacy_record_key(item)
            key_migrated = record is None and old_key in records
            if key_migrated:
                record = records.pop(old_key)
                records[key] = record
            if record and (record.get("source_deleted") or record.get("cloud_delete_state") in {"inflight", "uncertain"}):
                return
            unchanged = record and not record_problem(record) and fingerprint_matches(record.get("cloud_fingerprint"), item) and record.get("hash_version") == 2
            migrated = unchanged and (key_migrated or record.get("cloud_fingerprint") != fingerprint(item))
            if migrated:
                record["cloud_fingerprint"] = fingerprint(item)
            if unchanged and (not self._telegram_enabled or (record.get("telegram_sent") and record.get("telegram_target") == self._telegram_target_key())):
                if output is not None or migrated:
                    self._write_results(output, cache_path, records)
                self._cloud_succeeded(key)
                self._maybe_delete_cloud_source(storage, item, record, output, cache_path, records, stopping)
                return
            with self._cloud_request_lock:
                fresh = storage.fresh(item)
            if fingerprint(fresh) != fingerprint(item):
                self._queue_cloud_file(fresh, delay=max(60, self._min_age))
                return
            item = fresh
            self._cloud_status.update(file=item["name"], bytes_read=0, size=item["size"], error="", reconnecting=False, stream_retries=0)
            delete_evidence_scope = ""
            if not unchanged:
                movie_job = self._movie_hash_job
                cached_movie = movie_job and movie_job["key"] == key and movie_job["done"] and movie_job["identity"] == fingerprint(item)
                if cached_movie:
                    evidence = movie_job["context"]
                    delete_evidence_scope = evidence.get("delete_evidence_scope", "")
                    item = {**item, "sha1": evidence.get("item", {}).get("sha1")}
                elif delete_scope_at_start and delete_scope_at_start == self._cloud_delete_scope and item["storage"] == "115网盘Plus":
                    try:
                        with self._cloud_request_lock:
                            if storage.delete_scope(self._cloud_folder, self._cloud_recursive) == delete_scope_at_start:
                                item = {**item, "sha1": storage.file_sha1(item)}
                                delete_evidence_scope = delete_scope_at_start
                    except Exception as failure:
                        logger.warning(f"自动生成ED2K链接：未获得删源所需SHA1或账号证据，仅生成链接并保留网盘源文件：{item['name']}（{type(failure).__name__}）")
                file_hash = self._cloud_hash(storage, item, delete_evidence_scope)
                if stopping is not self._stopping or stopping.is_set():
                    return
                record = {"name": item["name"], "size": item["size"], "link": ed2k_link(item["name"], file_hash, item["size"]),
                          "source_type": "cloud", "storage": item["storage"], "source_path": item["path"],
                          "cloud_fingerprint": fingerprint(item), "generated_at": time.time(), "source_deleted": False,
                          "hash_version": 2, "telegram_sent": False, "telegram_target": ""}
                if record_problem(record):
                    raise CloudError("网盘链接校验失败，不保存或发送")
                if delete_evidence_scope and delete_evidence_scope == self._cloud_delete_scope and stopping is self._stopping and not stopping.is_set():
                    try:
                        scope = storage.delete_scope(self._cloud_folder, self._cloud_recursive)
                        sha1 = item.get("sha1")
                        if scope == self._cloud_delete_scope and isinstance(sha1, str) and re.fullmatch(r"[0-9a-fA-F]{40}", sha1):
                            record.update(cloud_delete_scope=scope, cloud_sha1=sha1.lower(), cloud_delete_note="等待所选输出完成后校验删源")
                    except CloudError:
                        pass
                records = json.loads(cache_path.read_text(encoding="utf-8")) if cache_path.exists() else {}
                if key_migrated:
                    records.pop(old_key, None)
                records[key] = record
                self._cloud_status["completed"] += 1
                logger.info(f"自动生成ED2K链接：网盘文件生成完成：{item['storage']}：{item['name']}")
            self._write_results(output, cache_path, records)
            if self._needs_deferred_forward(record) and self._active_batch_id in self._batches:
                delay = self._remember_forward_delay(record)
                self._write_results(output, cache_path, records)
                with self._condition:
                    batch = self._batches.get(self._active_batch_id)
                    if batch:
                        batch["contexts"][key] = {"kind": "cloud", "item": item, "storage": storage,
                            "output": output, "cache_path": cache_path,
                            "batch_group": batch["groups"].get(key),
                            "link_due_at": time.monotonic() + (
                                self._telegram_forward_delay if self._telegram_enabled else 0
                            ),
                            "orphan_due_at": time.monotonic() + (
                                self._orphan_telegram_forward_delay
                                if self._orphan_delivery_enabled(record) else 0
                            )}
                        self._mark_batch_item_result(batch, key)
                        group_key = batch["groups"].get(key)
                        if group_key is not None:
                            batch["group_flush_at"][group_key] = max(
                                batch["group_flush_at"].get(group_key, 0),
                                time.monotonic() + delay,
                            )
                        self._condition.notify_all()
                if self._needs_deferred_forward(record):
                    self._cloud_observed.pop(record_key(item), None)
                    self._cloud_status["reconnecting"] = False
                    self._cloud_status["file"] = ""
                    return
            if self._needs_deferred_forward(record):
                self._remember_forward_delay(record)
                self._write_results(output, cache_path, records)
                self._defer_batch_context(
                    key,
                    {"kind": "cloud", "item": item, "storage": storage,
                     "output": output, "cache_path": cache_path,
                     "ordinary_delivery": self._orphan_delivery_enabled(record)},
                    item["name"],
                )
                self._cloud_observed.pop(record_key(item), None)
                self._cloud_status["reconnecting"] = False
                self._cloud_status["file"] = ""
                return
            if self._telegram_aggregate:
                candidates = self._aggregate_candidates(record, cache_path, records)
                if candidates:
                    self._notify_records(candidates, checkpoint=lambda: self._write_results(output, cache_path, records))
                else:
                    record.setdefault("telegram_aggregate_waiting_since", time.time())
                    self._write_results(output, cache_path, records)
            else:
                self._notify_record(Path(item["name"]), record, checkpoint=lambda: self._write_results(output, cache_path, records))
            self._write_results(output, cache_path, records)
            self._cloud_observed.pop(record_key(item), None)
            self._cloud_status["reconnecting"] = False
            self._cloud_status["file"] = ""
            if self._telegram_enabled and not record.get("telegram_sent"):
                attempts, exhausted = self._retry_failure(
                    key, "cloud", fingerprint(item), item["name"], "Telegram链接尚未全部发送成功"
                )
                if exhausted:
                    logger.error(f"自动生成ED2K链接：{item['name']}：Telegram投递连续失败{attempts}次，达到重试上限({self._retry_limit})")
                else:
                    delay = self._telegram_aggregate_window if self._telegram_aggregate else 300
                    self._queue_cloud_file(item, delay=delay)
            else:
                self._cloud_succeeded(key)
                self._maybe_delete_cloud_source(storage, item, record, output, cache_path, records, stopping)

    def _maybe_delete_cloud_source(self, storage, item, record, output, cache_path, records, stopping):
        if self._uploaded_record(item, records):
            return
        from .cloud_storage import CloudError, transient_read_error
        if stopping is not self._stopping or stopping.is_set() or not self._cloud_delete_source or not self._cloud_delete_enabled:
            return
        if item.get("storage") != "115网盘Plus" or not self._cloud_delete_scope or record.get("cloud_delete_scope") != self._cloud_delete_scope:
            return
        if record_problem(record) or record.get("source_deleted") or record.get("cloud_delete_state") in {"inflight", "uncertain", "blocked"}:
            return
        if output is None and not self._telegram_enabled:
            return
        if self._telegram_enabled and (not record.get("telegram_sent") or record.get("telegram_target") != self._telegram_target_key()):
            return
        if record.get("cloud_delete_attempts", 0) >= 3:
            return
        if record.get("cloud_delete_check_attempts", 0) >= 3:
            return
        if record.get("cloud_delete_retry_at", 0) > time.time():
            self._queue_cloud_file(item, delay=max(1, record["cloud_delete_retry_at"] - time.time()))
            return
        try:
            with self._cloud_request_lock:
                current = storage.prepare_delete(item, record.get("cloud_sha1"), self._cloud_folder, self._cloud_recursive, self._cloud_delete_scope)
        except Exception as failure:
            if transient_read_error(failure):
                attempts = record.get("cloud_delete_check_attempts", 0) + 1
                delay = 300 * 2 ** (attempts - 1)
                note = "删源前查询网络超时或连接失败，尚未发送删除请求"
                note += "；稍后重新校验" if attempts < 3 else "；已达3次上限，保留源文件"
                record.update(cloud_delete_state="check_retry", cloud_delete_note=note,
                              cloud_delete_check_attempts=attempts, cloud_delete_check_error=type(failure).__name__,
                              cloud_delete_retry_at=time.time() + delay, delete_failed=True)
                self._write_results(output, cache_path, records)
                if attempts < 3 and stopping is self._stopping and not stopping.is_set():
                    self._queue_cloud_file(item, delay=delay)
                logger.warning(f"自动生成ED2K链接：{note}：{item['name']}（{type(failure).__name__}，校验{attempts}/3）")
                return
            note = str(failure) if isinstance(failure, CloudError) else f"删源前查询异常（{type(failure).__name__}），未发送删除请求"
            record.update(cloud_delete_state="blocked", cloud_delete_note=note, delete_failed=True)
            self._write_results(output, cache_path, records)
            logger.warning(f"自动生成ED2K链接：网盘删源校验未通过，保留文件：{item['name']}（{type(failure).__name__}）")
            return
        if stopping is not self._stopping or stopping.is_set():
            return
        record.pop("cloud_delete_check_attempts", None)
        record.pop("cloud_delete_check_error", None)
        record.update(cloud_delete_state="inflight", cloud_delete_note="删除请求处理中，异常中断后不自动重删", cloud_delete_requested_at=time.time(), cloud_delete_attempts=record.get("cloud_delete_attempts", 0) + 1)
        self._write_results(output, cache_path, records)
        try:
            with self._cloud_request_lock:
                deleted = storage.delete_prepared(current, self._cloud_folder, self._cloud_recursive, self._cloud_delete_scope, stopping)
        except Exception as failure:
            record.update(cloud_delete_state="uncertain", cloud_delete_note="删除结果未确认，请到115核实；不会自动重删", delete_failed=True)
            logger.warning(f"自动生成ED2K链接：网盘删除结果未确认，暂停重试：{item['name']}（{type(failure).__name__}）")
        else:
            if deleted is True:
                record.update(source_deleted=True, deleted_at=time.time(), delete_method="cloud_auto", cloud_delete_state="deleted", cloud_delete_note="115接口确认删除成功")
                record.pop("delete_failed", None)
                record.pop("cloud_delete_retry_at", None)
                logger.info(f"自动生成ED2K链接：115源文件删除成功，链接及记录已保留：{item['name']}")
            else:
                record.update(cloud_delete_state="failed", cloud_delete_note="115接口未确认成功，最多尝试3次", delete_failed=True, cloud_delete_retry_at=time.time() + 300)
                logger.warning(f"自动生成ED2K链接：115明确返回删除失败，保留链接记录：{item['name']}；尝试{record['cloud_delete_attempts']}/3，重试前再次核验文件身份")
                if record["cloud_delete_attempts"] < 3:
                    self._queue_cloud_file(item, delay=300)
        self._write_results(output, cache_path, records)

    def _extension_set(self) -> set[str]:
        return {item.strip().lower().lstrip(".") for item in self._extensions.split(",") if item.strip()}

    def _telegram_target_key(self) -> str:
        targets = self._telegram_targets()
        keys = sorted(self._telegram_delivery_key(*target) for target in targets)
        return hashlib.sha256("|".join(keys).encode("utf-8")).hexdigest()

    def _telegram_targets(self):
        from .telegram_targets import telegram_targets
        return telegram_targets(self._telegram_chat_id, self._telegram_thread_id)

    def _ordinary_upload_telegram_targets_list(self):
        from .telegram_targets import telegram_targets
        return telegram_targets(
            self._ordinary_upload_telegram_targets, self._ordinary_upload_telegram_thread_id,
        )

    def _ordinary_upload_telegram_target_key(self) -> str:
        keys = sorted(self._telegram_delivery_key(*target) for target in self._ordinary_upload_telegram_targets_list())
        return hashlib.sha256("|".join(keys).encode("utf-8")).hexdigest()

    def _notify_ordinary_upload_record(self, record: dict, checkpoint=None) -> None:
        with self._telegram_delivery_guard([record], "ordinary_upload_telegram", checkpoint) as persist:
            self._deliver_ordinary_upload_record(record, persist)

    def _deliver_ordinary_upload_record(self, record: dict, checkpoint=None) -> None:
        targets = self._ordinary_upload_telegram_targets_list()
        if not targets:
            return
        deliveries = record.setdefault("ordinary_upload_telegram_deliveries", {})
        target_key = self._ordinary_upload_telegram_target_key()
        for target in targets:
            delivery_key = self._telegram_delivery_key(*target)
            if deliveries.get(delivery_key):
                continue
            if self._send_telegram_user(Path(record.get("name") or "普通上传链接"), record["link"], target=target):
                deliveries[delivery_key] = True
                if checkpoint is not None:
                    checkpoint()
        record["ordinary_upload_telegram_sent"] = all(
            deliveries.get(self._telegram_delivery_key(*target)) for target in targets
        )
        record["ordinary_upload_telegram_target"] = target_key if record["ordinary_upload_telegram_sent"] else ""

    def _telegram_delivery_key(self, destination: str, thread_id) -> str:
        from .user_account import TelegramUserAccount
        identity = TelegramUserAccount(Path(self.get_data_path())).identity()
        value = f"user|{identity}|{destination.lower()}|{thread_id or ''}"
        return hashlib.sha256(value.encode("utf-8")).hexdigest()

    def _send_telegram(self, path: Path, link: str, target=None) -> bool:
        if not self._telegram_enabled:
            return True
        if target is None:
            return self._send_telegram_user(path, link)
        return self._send_telegram_user(path, link, target=target)

        # if self._telegram_mode == "user":
        #     return self._send_telegram_user(path, link)
        # if not self._telegram_token or not self._telegram_chat_id:
        #     logger.warning("自动生成ED2K链接：Telegram 通知已启用，但 Bot Token 或 Chat ID 为空")
        #     return False
        # if TelegramBotApi is None:
        #     logger.warning("自动生成ED2K链接：当前 MoviePilot 未提供 Telegram Bot API")
        #     return False
        # if time.monotonic() < self._telegram_retry_after:
        #     return False
        # bot = None
        # try:
        #     destination = telegram_destination(self._telegram_chat_id)
        #     thread_id = int(self._telegram_thread_id) if self._telegram_thread_id else None
        #     try:
        #         from app.runtime.settings import get_runtime_setting
        #         proxy = get_runtime_setting("PROXY")
        #     except ImportError:
        #         from app.core.config import settings
        #         proxy = settings.PROXY
        #     bot = TelegramBotApi(self._telegram_token, proxy=proxy)
        #     bot.send_message(
        #         destination,
        #         f"自动生成 ED2K 链接\n文件：{path.name}\n\n{link}",
        #         disable_web_page_preview=True,
        #         message_thread_id=thread_id,
        #     )
        #     logger.info(f"自动生成ED2K链接：Telegram 通知已发送：{path.name}")
        #     return True
        # except Exception as err:
        #     cooldown = 300 if getattr(err, "error_code", None) in (400, 401, 403) or isinstance(err, ValueError) else 60
        #     self._telegram_retry_after = time.monotonic() + cooldown
        #     detail = str(err).replace(self._telegram_token, "[REDACTED]")
        #     hint = (str(err) if isinstance(err, ValueError) else telegram_error_hint(err)).replace(self._telegram_token, "[REDACTED]")
        #     logger.warning(f"自动生成ED2K链接：Telegram 发送失败：{type(err).__name__}: {detail}；{hint}；保留源文件，{cooldown}秒后允许重试；修改配置保存后立即解除冷却")
        #     return False
        # finally:
        #     if bot is not None:
        #         try:
        #             bot.close()
        #         except Exception:
        #             logger.warning("自动生成ED2K链接：关闭 Telegram 连接失败")

    def _send_telegram_user(self, path: Path, link: str, target=None) -> bool:
        if time.monotonic() < self._telegram_retry_after:
            return False
        retry_key = target or (self._telegram_chat_id, self._telegram_thread_id)
        if time.monotonic() < self._telegram_target_retry.get(retry_key, 0):
            return False
        try:
            from .user_account import TelegramUserAccount
            try:
                from app.runtime.settings import get_runtime_setting
                proxy = get_runtime_setting("PROXY")
            except ImportError:
                from app.core.config import settings
                proxy = settings.PROXY
            destination, thread_id = target or self._telegram_targets()[0]
            account = TelegramUserAccount(Path(self.get_data_path()), proxy=proxy)
            remaining = max(0, 3 - (time.monotonic() - self._telegram_user_last_send))
            if self._stopping.wait(remaining):
                return False
            self._telegram_user_last_send = time.monotonic()
            account.send(destination, link, thread_id=thread_id)
            self._telegram_target_retry.pop(retry_key, None)
            logger.info(f"自动生成ED2K链接：已使用 Telegram 个人账号发送至 {destination}：{path.name}")
            return True
        except Exception as err:
            from .user_account import UserAccountError
            detail = str(err) if isinstance(err, (UserAccountError, ValueError)) else f"个人账号发送异常（{type(err).__name__}）"
            cooldown = max(60, int(getattr(err, "retry_after", 300)))
            if getattr(err, "account_wide", False):
                self._telegram_retry_after = time.monotonic() + cooldown
            self._telegram_target_retry[retry_key] = time.monotonic() + cooldown
            logger.warning(f"自动生成ED2K链接：Telegram 个人账号发送失败（目标 {retry_key[0]}）：{detail}；保留源文件，{cooldown}秒后允许重试，不会退回 Bot 模式")
            return False

    def _send_telegram_text(self, text: str, target=None, path_name="聚合链接") -> bool:
        return self._send_telegram(Path(path_name), text, target=target)

    def _notify_record(self, path: Path, record: dict, checkpoint=None) -> None:
        if record.get("upload_mode") and not record.get("upload_verified"):
            return
        if not self._telegram_enabled:
            return
        with self._telegram_delivery_guard([record], "telegram", checkpoint) as persist:
            self._deliver_record(path, record, persist)

    @contextmanager
    def _telegram_delivery_guard(self, records, channel, checkpoint):
        store = self._telegram_delivery_store
        if store is None:
            raise ValueError("Telegram投递凭据不可用，保留源文件并停止发送")
        with store.lock:
            targets = (self._telegram_targets() if channel == "telegram"
                       else self._ordinary_upload_telegram_targets_list())
            target_key = (self._telegram_target_key() if channel == "telegram"
                          else self._ordinary_upload_telegram_target_key())
            for record in records:
                completed = store.restore(record, channel)
                deliveries = record[f"{channel}_deliveries"]
                for destination, thread_id in targets:
                    delivery_key = self._telegram_delivery_key(destination, thread_id)
                    if target_key in completed or self._legacy_telegram_delivered(
                            destination, thread_id, completed, len(targets), channel):
                        deliveries[delivery_key] = True
                sent = bool(targets) and all(
                    deliveries.get(self._telegram_delivery_key(*target)) for target in targets
                )
                record[f"{channel}_sent"] = sent
                record[f"{channel}_target"] = target_key if sent else ""
            store.checkpoint(records, (channel,))

            def persist():
                store.checkpoint(records, (channel,))
                if checkpoint is not None:
                    checkpoint()

            yield persist
            store.checkpoint(records, (channel,))

    def _legacy_telegram_delivered(self, destination, thread_id, completed, count, channel):
        if channel != "telegram" or not completed:
            return False
        from .user_account import TelegramUserAccount
        identity = TelegramUserAccount(Path(self.get_data_path())).identity()
        aliases = {destination, destination.lstrip("@"), f"https://t.me/{destination.lstrip('@')}", f"t.me/{destination.lstrip('@')}"}
        if destination.startswith("@"):
            for host in ("t.me", "telegram.me", "www.t.me"):
                for scheme in ("http://", "https://"):
                    address = f"{scheme}{host}/{destination.lstrip('@')}"
                    aliases.update({address, f"{address}/"})
        if count == 1:
            aliases.add(self._telegram_chat_id)
        return any(
            hashlib.sha256(f"user|{identity}|{alias}|{thread_id or ''}".encode("utf-8")).hexdigest() in completed
            for alias in aliases
        )

    def _deliver_record(self, path: Path, record: dict, checkpoint=None) -> None:
        target_key = self._telegram_target_key()
        if record.get("telegram_sent") and record.get("telegram_target") == target_key:
            return
        targets = self._telegram_targets()
        deliveries = record.setdefault("telegram_deliveries", {})
        record["telegram_sent"] = False
        record["telegram_target"] = ""
        for target in targets:
            delivery_key = self._telegram_delivery_key(*target)
            if deliveries.get(delivery_key):
                continue
            sent = self._send_telegram(path, record["link"]) if len(targets) == 1 else self._send_telegram(path, record["link"], target=target)
            if sent:
                deliveries[delivery_key] = True
                if checkpoint is not None:
                    checkpoint()
        record["telegram_sent"] = all(deliveries.get(self._telegram_delivery_key(*target)) for target in targets)
        record["telegram_target"] = target_key if record["telegram_sent"] else ""

    def _notify_records(self, records: list, checkpoint=None) -> None:
        records = [record for record in records if not record.get("upload_mode") or record.get("upload_verified")]
        if not records:
            return
        if not self._telegram_enabled:
            return
        with self._telegram_delivery_guard(records, "telegram", checkpoint) as persist:
            self._deliver_records(records, persist)

    def _deliver_records(self, records: list, checkpoint=None) -> None:
        targets = self._telegram_targets()
        if not targets:
            return
        deliveries_by_link = {}
        for record in records:
            deliveries = deliveries_by_link.setdefault(record["link"], {})
            deliveries.update(record.setdefault("telegram_deliveries", {}))
            record["telegram_deliveries"] = deliveries
        grouped = {}
        for record in records:
            key = telegram_aggregate_key(record.get("name", "")) if self._telegram_aggregate else None
            grouped.setdefault(key or ("__single__", id(record)), []).append(record)
        target_key = self._telegram_target_key()
        for group in grouped.values():
            group.sort(key=lambda item: filename_order(item.get("name", "")))
            chunks = telegram_message_chunks(group)
            for target in targets:
                delivery_key = self._telegram_delivery_key(*target)
                pending = list({
                    item["link"]: item for item in group
                    if not item["telegram_deliveries"].get(delivery_key)
                }.values())
                if not pending:
                    continue
                for chunk in telegram_message_chunks(pending):
                    text = "\n".join(item["link"] for item in chunk)
                    sent = self._send_telegram_text(text, target=target)
                    if not sent:
                        break
                    for item in chunk:
                        item["telegram_deliveries"][delivery_key] = True
                        if checkpoint:
                            checkpoint()
        for record in records:
            deliveries = record["telegram_deliveries"]
            record["telegram_sent"] = all(deliveries.get(self._telegram_delivery_key(*target)) for target in targets)
            record["telegram_target"] = target_key if record["telegram_sent"] else ""
            if record["telegram_sent"]:
                record.pop("telegram_aggregate_waiting_since", None)

    def _aggregate_candidates(self, record, cache_path, records=None):
        if not self._telegram_aggregate:
            return [record]
        if records is None:
            try:
                records = json.loads(cache_path.read_text(encoding="utf-8")) if cache_path.exists() else {}
            except (OSError, ValueError):
                return [record]
        key = telegram_aggregate_key(record.get("name", ""))
        if key is None:
            return [record]
        candidates = [item for item in records.values()
                      if not item.get("telegram_sent")
                      and (not item.get("upload_mode") or item.get("upload_verified"))
                      and telegram_aggregate_key(item.get("name", "")) == key
                      and not record_problem(item)
                      and time.time() - float(item.get("generated_at", time.time())) <= self._telegram_aggregate_window]
        candidates = [item for item in candidates if item.get("link") != record.get("link")]
        candidates.append(record)
        if len(candidates) == 1:
            waiting_since = float(record.get("telegram_aggregate_waiting_since", record.get("generated_at", time.time())))
            if time.time() - waiting_since < self._telegram_aggregate_window:
                return []
        candidates.sort(key=lambda item: filename_order(item.get("name", "")))
        return candidates

    def _iter_files(self, folder: Path):
        if self._recursive:
            iterator = os.walk(folder)
            for root, directories, filenames in iterator:
                directories.sort(key=filename_order)
                for filename in sorted(filenames, key=filename_order):
                    yield Path(root) / filename
        else:
            for item in sorted(folder.iterdir(), key=lambda item: filename_order(item.name)):
                if item.is_file():
                    yield item

    @staticmethod
    def _atomic_write(path: Path, text: str) -> None:
        import tempfile
        path.parent.mkdir(parents=True, exist_ok=True)
        for attempt in range(3):
            temporary = None
            try:
                with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, prefix=".ed2k-write-", delete=False) as handle:
                    temporary = Path(handle.name)
                    handle.write(text)
                    handle.flush()
                    os.fsync(handle.fileno())
                os.replace(temporary, path)
                return
            except OSError as failure:
                if failure.errno != getattr(errno, "ESTALE", 116) or attempt == 2:
                    raise
                time.sleep(0.1 * (attempt + 1))
            finally:
                if temporary is not None:
                    try:
                        temporary.unlink(missing_ok=True)
                    except OSError:
                        pass

    def _write_results(self, output: Optional[Path], cache_path: Path, records: dict) -> None:
        self._atomic_write(cache_path, json.dumps(records, ensure_ascii=False, indent=2))
        if output is not None:
            links = sorted({item["link"] for item in records.values() if not record_problem(item)
                            and (not item.get("upload_mode") or item.get("upload_verified"))})
            self._atomic_write(output, "\n".join(links) + ("\n" if links else ""))

    def _refresh_link_names(self) -> None:
        folder, output, cache_path = self._paths()
        if not cache_path.exists():
            return
        records = json.loads(cache_path.read_text(encoding="utf-8"))
        changed = False
        for record in records.values():
            parts = record["link"].split("|")
            if len(parts) != 6 or parts[:2] != ["ed2k://", "file"]:
                continue
            parts[2] = ed2k_filename(record.get("name") or unquote(parts[2]))
            link = "|".join(parts)
            if link != record["link"]:
                record["link"] = link
                changed = True
        if changed or (records and self._output_enabled):
            self._write_results(output if self._output_enabled else None, cache_path, records)

    def _process_file(self, path: Path) -> None:
        with self._lock:
            if self._stopping.is_set() or not self._eligible(path):
                return
            folder, output, cache_path = self._paths()
            output = output if self._output_enabled else None
            stat = path.stat()
            records = json.loads(cache_path.read_text(encoding="utf-8")) if cache_path.exists() else {}
            key = str(path.resolve())
            record = records.get(key)
            if self._local_upload_terminal(record, path, stat):
                if record.get("upload_terminal") is not True:
                    record["upload_terminal"] = True
                    self._write_results(output, cache_path, records)
                self._remove_local_upload_queue(key)
                return
            if self._task_cancelled(str(path), (stat.st_size, stat.st_mtime_ns, stat.st_ino)):
                return
            if stat.st_size <= 0:
                key = str(path)
                if key not in self._empty_files_waiting:
                    self._empty_files_waiting.add(key)
                    logger.info(f"自动生成ED2K链接：本地文件暂为0字节，保留文件并等待写入后复查：{path.name}")
                self._queue_event(path, delay=max(60, self._min_age))
                return
            self._empty_files_waiting.discard(str(path))
            if stat.st_size < minimum_file_bytes(self._min_file_size):
                if self._delete_small_files and self._upload_root_for(path) is None:
                    if stat.st_mtime + self._min_age > time.time():
                        self._queue_event(path)
                        return
                    if not self._stopping.is_set():
                        self._unlink_source(path, stat)
                        logger.info(f"自动生成ED2K链接：低于最小大小阈值，按独立开关删除本地源文件（未生成或发送链接）：{path}")
                return
            stable_since = stat.st_mtime
            if self._local_upload_mode != "mp" and self._upload_root_for(path):
                stable_since = max(stable_since, stat.st_ctime)
            if stable_since + self._min_age > time.time():
                self._queue_event(path)
                return
            if self._upload_root_for(path):
                if self._local_upload_mode == "mp" and self._mp_upload_receipt(path, stat) is None:
                    if not self._revalidate_mp_receipt(path, stat, record):
                        return
                self._process_local_upload(path, stat, output, cache_path)
                return
            if record and record.get("upload_mode") and not record.get("upload_verified"):
                return
            signature = (stat.st_size, stat.st_mtime_ns, stat.st_ino, stat.st_dev)
            unchanged = record and not record_problem(record) and (record.get("size"), record.get("mtime_ns")) == signature[:2]
            if unchanged and record.get("inode") is not None:
                unchanged = (record.get("inode"), record.get("device"), record.get("ctime_ns")) == (stat.st_ino, stat.st_dev, stat.st_ctime_ns)
            legacy_boundary = record and stat.st_size > 0 and stat.st_size % ED2K_PART_SIZE == 0 and record.get("hash_version") != 2
            if unchanged and not legacy_boundary and not self._local_delete_source:
                if not self._telegram_enabled or (record.get("telegram_sent") and record.get("telegram_target") == self._telegram_target_key()):
                    self._clear_retry_failure(key)
                    return
            if not unchanged or legacy_boundary:
                if self._local_active:
                    self._local_active["stage"] = "正在计算 ED2K 哈希"
                file_hash = self._local_hash(path, stat)
                final = path.stat()
                if signature != (final.st_size, final.st_mtime_ns, final.st_ino, final.st_dev) or stat.st_ctime_ns != final.st_ctime_ns:
                    self._queue_event(path)
                    return
                record = {"size": stat.st_size, "mtime_ns": stat.st_mtime_ns, "name": path.name,
                          "link": ed2k_link(path, file_hash, size=stat.st_size), "hash_version": 2, "telegram_sent": False, "telegram_target": "",
                          "inode": stat.st_ino, "device": stat.st_dev, "ctime_ns": stat.st_ctime_ns,
                          "generated_at": time.time(), "source_deleted": False}
                if record_problem(record):
                    logger.warning(f"自动生成ED2K链接：大小或哈希校验失败，保留源文件：{path.name}")
                    self._queue_event(path, delay=60)
                    return
                records = json.loads(cache_path.read_text(encoding="utf-8")) if cache_path.exists() else {}
                records[key] = record
                logger.info(f"自动生成ED2K链接：生成完成：{path}")
            self._write_results(output, cache_path, records)
            if self._resourceflow_pack_contains_path(path):
                # Package members are forwarded together by the durable manifest
                # after every file link has been validated.
                self._scan_resourceflow_packs(force=True)
                return
            if self._local_active:
                self._local_active["stage"] = "正在完成链接投递与后续处理"
            if self._needs_deferred_forward(record) and self._active_batch_id in self._batches:
                delay = self._remember_forward_delay(record)
                self._write_results(output, cache_path, records)
                with self._condition:
                    batch = self._batches.get(self._active_batch_id)
                    if batch:
                        batch["contexts"][key] = {"kind": "local", "path": path, "signature": signature,
                            "output": output, "cache_path": cache_path,
                            "batch_group": batch["groups"].get(key),
                            "link_due_at": time.monotonic() + (
                                self._telegram_forward_delay if self._telegram_enabled else 0
                            ),
                            "orphan_due_at": time.monotonic() + (
                                self._orphan_telegram_forward_delay
                                if self._orphan_delivery_enabled(record) else 0
                            )}
                        self._mark_batch_item_result(batch, key)
                        group_key = batch["groups"].get(key)
                        if group_key is not None:
                            batch["group_flush_at"][group_key] = max(
                                batch["group_flush_at"].get(group_key, 0),
                                time.monotonic() + delay,
                            )
                        self._condition.notify_all()
                if self._needs_deferred_forward(record):
                    return
            if self._needs_deferred_forward(record):
                self._remember_forward_delay(record)
                self._write_results(output, cache_path, records)
                self._defer_batch_context(
                    key,
                    {"kind": "local", "path": path, "signature": signature,
                     "output": output, "cache_path": cache_path,
                     "ordinary_delivery": self._orphan_delivery_enabled(record)},
                    path.name,
                )
                return
            if self._telegram_aggregate:
                candidates = self._aggregate_candidates(record, cache_path, records)
                if candidates:
                    self._notify_records(candidates, checkpoint=lambda: self._write_results(output, cache_path, records))
                else:
                    record.setdefault("telegram_aggregate_waiting_since", time.time())
                    self._write_results(output, cache_path, records)
            else:
                self._notify_record(path, record, checkpoint=lambda: self._write_results(output, cache_path, records))
            self._write_results(output, cache_path, records)
            self._scan_resourceflow_packs()
            delivered = not self._telegram_enabled or record.get("telegram_sent")
            if not delivered:
                attempts, exhausted = self._retry_failure(
                    key, "local", list(signature[:3]), path.name, "Telegram链接尚未全部发送成功"
                )
                if exhausted:
                    logger.error(f"自动生成ED2K链接：{path.name}：Telegram投递连续失败{attempts}次，达到重试上限({self._retry_limit})")
                else:
                    delay = self._telegram_aggregate_window if self._telegram_aggregate else 60
                    self._queue_event(path, delay=delay)
            else:
                self._clear_retry_failure(key)
            if self._local_delete_source and delivered and (output is not None or self._telegram_enabled):
                if record.get("upload_mode"):
                    self._delete_uploaded_local(path, record, output, cache_path, records)
                    return
                final = path.stat()
                if signature == (final.st_size, final.st_mtime_ns, final.st_ino, final.st_dev) and stat.st_ctime_ns == final.st_ctime_ns and not self._stopping.is_set():
                    try:
                        self._unlink_source(path, final)
                    except OSError:
                        record["delete_failed"] = True
                        self._write_results(output, cache_path, records)
                        raise
                    record["source_deleted"] = True
                    record["deleted_at"] = time.time()
                    record.pop("delete_failed", None)
                    self._write_results(output, cache_path, records)
                    logger.info(f"自动生成ED2K链接：已删除源文件：{path}")

    def _update_local_hash_progress(self, path: Path, bytes_read: int, size: int) -> None:
        active = self._local_active
        if active and active.get("name") == path.name:
            active.update(bytes_read=bytes_read, size=size, phase="hash", progress_known=True,
                          stage="正在计算 ED2K 哈希", updated_at=time.time())
        self._flush_due_groups()

    def _progress_snapshot(self) -> dict:
        with self._condition:
            now_monotonic = time.monotonic()
            now_wall = time.time()
            active = dict(self._local_active) if self._local_active else None
            upload_active = dict(self._upload_active) if self._upload_active else None
            pending = [(self._pending_order(key, entry, position, now_monotonic), key, entry)
                       for position, (key, entry) in enumerate(self._pending.items())]
            worker_alive = bool(self._worker and self._worker.is_alive())
            cloud_status = dict(self._cloud_status)
            movie_job = self._movie_hash_job
            movie_progress = dict(movie_job["progress"]) if movie_job else None
        items = []
        uploading_movie = active and active.get("phase") == "upload" and movie_job and active.get("path") == movie_job["key"]
        if movie_progress and not uploading_movie:
            items.append(movie_progress)
        if active and (not movie_job or active.get("path") != movie_job["key"] or uploading_movie):
            items.append({**active, "source": "本地", "status": "active"})
        upload_records = {}
        if upload_active or self._local_upload_queue:
            try:
                cache_path = self._paths()[2]
                upload_records = json.loads(cache_path.read_text(encoding="utf-8")) if cache_path.exists() else {}
            except (OSError, ValueError):
                upload_records = {}
        if upload_active:
            active_record = upload_records.get(upload_active.get("path"), {})
            verified = bool(active_record.get("upload_verified"))
            items.append({
                **upload_active,
                "source": (
                    "网盘已核验" if verified else "MP回执后处理"
                ) if self._local_upload_mode == "mp" else "本地上传",
                "status": "active",
            })
        with self._local_upload_queue_lock:
            upload_queue = sorted(
                self._local_upload_queue.items(),
                key=lambda entry: (entry[1].get("queued_at", 0), entry[0]),
            )
        for position, (key, entry) in enumerate(upload_queue, 1):
            if upload_active and upload_active.get("path") == key:
                continue
            record = upload_records.get(key, {})
            verified = bool(record.get("upload_verified"))
            items.append({
                "id": hashlib.sha256(key.encode()).hexdigest(), "name": Path(key).name,
                "size": entry.get("identity", [None])[0], "bytes_read": 0,
                "stage": (
                    "网盘已核验，等待投递／删源处理"
                    if verified else "等待网盘文件核验与链接投递"
                ) if self._local_upload_mode == "mp" else f"等待独立{self._upload_label()}上传通道",
                "source": (
                    "网盘已核验" if verified else "MP回执后处理"
                ) if self._local_upload_mode == "mp" else "本地上传",
                "status": "queued", "queue_position": position, "can_cancel": False,
            })
        if cloud_status.get("file"):
            items.append({
                "name": cloud_status["file"], "size": cloud_status.get("size", 0),
                "bytes_read": cloud_status.get("bytes_read", 0),
                "stage": "网盘断线重连／续读中" if cloud_status.get("reconnecting") else "正在读取并计算 ED2K 哈希",
                "source": "网盘", "status": "active",
                "updated_at": cloud_status.get("updated_at"),
            })
        queued = []
        with self._local_upload_queue_lock:
            upload_queue_keys = {
                os.path.normcase(os.path.abspath(key))
                for key in self._local_upload_queue
            }
        upload_active_key = (
            os.path.normcase(os.path.abspath(upload_active.get("path")))
            if upload_active and upload_active.get("path") else None
        )
        for order, key, (due, signature) in pending:
            if key.startswith("__"):
                continue
            if movie_job and key == movie_job["key"]:
                continue
            if key.startswith("cloud:"):
                if not isinstance(signature, dict):
                    continue
                name = signature.get("name") or key
                size = signature.get("size", 0)
                source = "网盘"
            else:
                name = Path(key).name
                size = signature[0] if isinstance(signature, tuple) and signature else 0
                source = "本地"
                if active and active.get("path") == key:
                    continue
                normalized_key = os.path.normcase(os.path.abspath(key))
                if normalized_key in upload_queue_keys or normalized_key == upload_active_key:
                    continue
            eligible = not order[0]
            queued.append((order, {
                "id": self._task_id(key, signature), "can_cancel": True,
                "name": name, "size": size, "bytes_read": 0,
                "stage": "等待处理" if eligible else "等待电影任务完成（仅剧集可并行）",
                "source": source, "status": "queued",
                "due_at": now_wall + max(0, due - now_monotonic),
            }))
        queued.sort(key=lambda entry: entry[0])
        for position, (_, item) in enumerate(queued, 1):
            item["queue_position"] = position
            items.append(item)
        pending_keys = {key for _, key, _ in pending}
        failed_tasks = []
        for key, failure in self._retry_failures.items():
            if failure.get("attempts", 0) <= self._retry_limit or key in pending_keys:
                continue
            failed_tasks.append({
                "name": failure.get("name") or key,
                "size": 0,
                "bytes_read": 0,
                "stage": f"已停止自动重试（失败{failure['attempts']}次）",
                "source": "网盘" if failure.get("source") == "cloud" else "本地",
                "status": "failed",
                "attempts": failure.get("attempts", 0),
                "error": failure.get("error", ""),
                "failed_at": failure.get("failed_at"),
            })
        if cloud_status.get("scanning") and not cloud_status.get("file"):
            items.append({"name": "网盘监控目录", "size": 0, "bytes_read": 0,
                          "stage": "正在扫描目录并发现文件", "source": "网盘", "status": "active"})
        return {
            "items": items[:100],
            "failed_tasks": failed_tasks[:100],
            "pending": len(pending),
            "worker_alive": worker_alive or bool(self._local_upload_worker and self._local_upload_worker.is_alive()),
        }

    def scan(self, retry_failed=False, upload_only=False) -> None:
        if (not self._folder and not self._local_upload_enabled) or self._stopping.is_set():
            return
        if retry_failed:
            self._clear_retry_failures("local")
            self._clear_retry_failures("local_upload")
        folder, output, cache_path = self._paths()
        with self._lock:
            records = json.loads(cache_path.read_text(encoding="utf-8")) if cache_path.exists() else {}
            if retry_failed and upload_only:
                self._reset_upload_attempts(cache_path, records)
            if self._output_enabled:
                self._write_results(output, cache_path, records)
        batch_id = self._new_batch("local-scan")
        recovery = {"records": records}
        mp_upload = self._local_upload_enabled and self._local_upload_mode == "mp"
        if mp_upload:
            from .cloud_storage import monitor_roots
            folders = [] if upload_only else [Path(root) for root in monitor_roots(self._folder)]
            with self._upload_receipt_lock:
                receipt_sources = list(self._upload_receipts())
        else:
            folders = self._local_roots(upload_only=upload_only)
            receipt_sources = []
        for folder in folders:
            if not folder.is_dir():
                logger.warning(f"自动生成ED2K链接：目录不存在：{folder}")
                continue
            for path in self._iter_files(folder):
                if self._stopping.is_set():
                    return
                self._queue_event(path, batch_id=batch_id, recovery=recovery)
        for source in sorted(receipt_sources, key=filename_order):
            if self._stopping.is_set():
                return
            path = Path(source)
            if path.is_absolute() and self._upload_root_for(path):
                self._queue_event(path, batch_id=batch_id, recovery=recovery)
        self._seal_batch(batch_id)
        if mp_upload and upload_only:
            logger.info("自动生成ED2K链接：仅补扫已有MP上传成功回执的文件；未上传文件不计算")
        else:
            logger.info("自动生成ED2K链接：本地增量补扫已入队，已有链接不会重复计算")

    def get_service(self) -> List[Dict[str, Any]]:
        if not self._enabled:
            return []
        services = []
        if self._folder and self._scan_enabled:
            services.append({"id": "Ed2kFolderWatcher", "name": "扫描本地文件夹并生成 ED2K", "trigger": CronTrigger.from_crontab(self._cron), "func": self.scan})
        if self._local_upload_enabled:
            services.append({"id": "Ed2kFolderWatcherUpload", "name": "MP上传成功回执补扫" if self._local_upload_mode == "mp" else "本地计算上传增量补扫", "trigger": CronTrigger.from_crontab(DEFAULT_CRON), "func": lambda: self.scan(upload_only=True)})
        if self._cloud_enabled:
            if self._cloud_scan_enabled:
                services.append({"id": "Ed2kFolderWatcherCloud", "name": "网盘定时增量补扫", "trigger": CronTrigger.from_crontab(self._cloud_cron), "func": self.queue_cloud_scan})
            if self._cloud_monitor_enabled:
                services.append({"id": "Ed2kFolderWatcherLife", "name": "115生活事件新增文件监控", "trigger": CronTrigger.from_crontab("* * * * *"), "func": self.poll_cloud_events})
        return services

    def get_api(self) -> List[Dict[str, Any]]:
        from .web_api import build_routes
        return build_routes(self)

    def get_native_page(self) -> List[dict]:
        snapshot = self.recent_records()
        if not snapshot.get("ok"):
            return [{"component": "VAlert", "props": {"type": "error", "variant": "tonal"},
                     "text": snapshot.get("message") or "读取生成记录失败，请稍后刷新。"}]

        def button(label: str, path: str, method: str = "POST") -> dict:
            return {
                "component": "VBtn",
                "props": {"color": "primary", "variant": "tonal", "class": "ma-1"},
                "text": label,
                "events": {"click": {"api": f"plugin/Ed2kFolderWatcher/{path}", "method": method}},
            }

        progress = snapshot.get("progress") or []
        records = snapshot.get("items") or []
        content = [
            {"component": "VCardTitle", "text": "自动生成ED2K链接"},
            {"component": "VCardSubtitle", "text": "进度与最近生成记录"},
            {"component": "VCardActions", "content": [
                button("刷新", "records", "GET"),
                button("立即本地增量扫描", "local/run"),
                button("立即网盘增量扫描", "cloud/run"),
            ]},
            {"component": "VAlert", "props": {"type": "info", "variant": "tonal"},
             "text": f"工作线程：{'运行中' if snapshot.get('worker_alive') else '未运行'}；"
                     f"处理中与等待任务：{len(progress)}；生成记录：{snapshot.get('total', 0)}"},
            {"component": "VCardTitle", "text": "正在处理与等待队列"},
        ]
        if progress:
            for item in progress[:100]:
                size = item.get("size")
                size_text = f"{int(size):,} B" if isinstance(size, (int, float)) else "大小未知"
                position = item.get("queue_position")
                position_text = f" · No.{position}" if position else ""
                content.append({
                    "component": "VAlert",
                    "props": {"type": "info" if item.get("status") == "active" else "warning",
                              "variant": "tonal", "class": "mb-2"},
                    "text": f"{item.get('name') or '未知文件'}\n"
                            f"{item.get('source') or '任务'} · {size_text}{position_text} · "
                            f"{item.get('stage') or '等待处理'}",
                })
        else:
            content.append({"component": "VAlert", "props": {"type": "success", "variant": "tonal"},
                            "text": "当前没有等待处理的任务。"})

        content.append({"component": "VCardTitle", "text": "最近生成记录"})
        if records:
            for item in records:
                status = item.get("display_status") or {}
                status_label = status.get("label") or "状态待确认"
                source_status = {
                    "deleted": "源文件已删除",
                    "retained": "源文件保留",
                    "delete_failed": "删除失败，源文件保留",
                    "delete_uncertain": "删除结果未确认",
                }.get(item.get("source_status"), "")
                size = item.get("size")
                size_text = f"{int(size):,} B" if isinstance(size, (int, float)) else "大小未知"
                content.append({
                    "component": "VCard",
                    "props": {"class": "mb-2"},
                    "content": [
                        {"component": "VCardTitle", "text": item.get("name") or "未知文件"},
                        {"component": "VCardSubtitle",
                         "text": " · ".join(filter(None, (size_text, status_label, source_status)))},
                        {"component": "VCardText", "text": item.get("link") or "未生成有效链接"},
                    ],
                })
        else:
            content.append({"component": "VAlert", "props": {"type": "info", "variant": "tonal"},
                            "text": "暂无生成记录。"})

        if snapshot.get("failed_tasks"):
            content.append({"component": "VCardTitle", "text": "失败且已停止自动重试"})
            for task in snapshot["failed_tasks"][:50]:
                content.append({
                    "component": "VAlert",
                    "props": {"type": "error", "variant": "tonal", "class": "mb-2"},
                    "text": f"{task.get('name') or '未知文件'} · 失败 {task.get('attempts', 0)} 次"
                            + (f"\n{task.get('error')}" if task.get("error") else ""),
                })
        return [{"component": "VCard", "content": [{"component": "VCardText", "content": content}]}]

    def get_native_form(self) -> dict:
        form, defaults = self.get_form()
        return {"form": form, "defaults": defaults}

    def get_page(self) -> Optional[List[dict]]:
        return [{"component": "VAlert", "props": {"type": "info", "variant": "tonal"},
                 "text": "最近生成的 ED2K 链接记录请使用新版查看页面；修改配置请在插件卡片三个点菜单中选择设置。"}]

    @staticmethod
    def _record_id(path: str, record: dict) -> str:
        value = [path, record.get("size"), record.get("mtime_ns"), record.get("link"), record.get("generated_at")]
        return hashlib.sha256(json.dumps(value, ensure_ascii=False).encode("utf-8")).hexdigest()

    def _source_matches(self, path: Path, record: dict) -> bool:
        if record.get("source_type") == "cloud":
            return False
        if record.get("upload_mode") and not record.get("upload_verified"):
            return False
        if record_problem(record) or record.get("source_deleted") is True or not self._eligible(path):
            return False
        current = path.stat()
        if (record.get("size"), record.get("mtime_ns")) != (current.st_size, current.st_mtime_ns):
            return False
        if record.get("inode") is not None:
            return (record.get("inode"), record.get("device"), record.get("ctime_ns")) == (current.st_ino, current.st_dev, current.st_ctime_ns)
        return True

    def _unlink_source(self, path: Path, expected) -> None:
        root = self._local_root_for(path)
        if root is None:
            raise ValueError("源文件不在当前监控目录，取消删除")
        folder = root.resolve()
        try:
            relative = path.absolute().relative_to(root.absolute())
        except ValueError:
            relative = path.absolute().relative_to(folder)
        if not relative.parts or ".." in relative.parts:
            raise ValueError("源文件路径不安全")
        descriptor = os.open(folder, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            for component in relative.parts[:-1]:
                child = os.open(component, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=descriptor)
                os.close(descriptor)
                descriptor = child
            current = os.stat(relative.name, dir_fd=descriptor, follow_symlinks=False)
            if not stat_module.S_ISREG(current.st_mode) or (current.st_size, current.st_mtime_ns, current.st_ctime_ns, current.st_ino, current.st_dev) != (expected.st_size, expected.st_mtime_ns, expected.st_ctime_ns, expected.st_ino, expected.st_dev):
                raise ValueError("源文件已变化或不是普通文件，取消删除")
            os.unlink(relative.name, dir_fd=descriptor)
        finally:
            os.close(descriptor)

    def delete_source(self, record_id: str) -> dict:
        with self._lock:
            try:
                folder, output, cache_path = self._paths()
                records = json.loads(cache_path.read_text(encoding="utf-8"))
                if not isinstance(records, dict) or any(not isinstance(record, dict) for record in records.values()):
                    raise ValueError("记录格式错误")
                entry = next(((path, record) for path, record in records.items() if self._record_id(path, record) == record_id), None)
                if entry is None:
                    return {"ok": False, "message": "记录不存在或已更新，请刷新后重试"}
                key, record = entry
                path = Path(key)
                if not self._source_matches(path, record):
                    return {"ok": False, "message": "源文件不存在、已变化、链接无效或不在当前监控目录，拒绝删除"}
                expected = path.stat()
                file_hash = ed2k_hash(path, self._stopping)
                if file_hash.lower() != record["link"].split("|")[4].lower():
                    return {"ok": False, "message": "源文件内容与链接不一致，拒绝删除，请重新生成"}
                output = output if self._output_enabled else None
                self._write_results(output, cache_path, records)
                try:
                    self._unlink_source(path, expected)
                except OSError:
                    record["delete_failed"] = True
                    self._write_results(output, cache_path, records)
                    raise
                record["source_deleted"] = True
                record["deleted_at"] = time.time()
                record["delete_method"] = "manual"
                record.pop("delete_failed", None)
                self._write_results(output, cache_path, records)
                logger.info(f"自动生成ED2K链接：用户手动删除源文件：{path.name}")
                return {"ok": True, "message": "源文件已删除，ED2K 链接及记录已保留"}
            except (OSError, ValueError, TypeError, InterruptedError) as failure:
                logger.warning(f"自动生成ED2K链接：手动删除未完成：{type(failure).__name__}")
                return {"ok": False, "message": "删除未完成，请刷新核对实际状态并检查日志、文件权限或文件是否变化"}

    def _record_delivery_context(self, channel, record=None):
        enabled = self._telegram_enabled if channel == "telegram" else (
            self._orphan_delivery_enabled(record or {})
        )
        if not enabled:
            return {"enabled": False}
        try:
            targets = (self._telegram_targets() if channel == "telegram"
                       else self._ordinary_upload_telegram_targets_list())
            keyed = [(target, self._telegram_delivery_key(*target)) for target in targets]
            target_key = hashlib.sha256("|".join(sorted(key for _, key in keyed)).encode("utf-8")).hexdigest()
            return {"enabled": True, "targets": keyed, "target_key": target_key}
        except (OSError, ValueError, TypeError):
            return {"enabled": True, "error": True}

    def recent_records(self) -> dict:
        from .record_status import delivery_status, workflow_summary
        cache_path = Path(self.get_data_path()) / "records.json"
        try:
            progress = self._progress_snapshot()
            records = json.loads(cache_path.read_text(encoding="utf-8")) if cache_path.exists() else {}
            if not isinstance(records, dict) or any(not isinstance(record, dict) for record in records.values()):
                raise ValueError()
            ordered = sorted(enumerate(records.items()),
                             key=lambda item: (float(item[1][1].get("generated_at") or 0), item[0]), reverse=True)
            items = []
            for index, (path, record) in ordered[:100]:
                if record.get("source_deleted") is True:
                    source_status = "deleted"
                elif record.get("cloud_delete_state") in {"inflight", "uncertain"}:
                    source_status = "delete_uncertain"
                elif record.get("delete_failed"):
                    source_status = "delete_failed"
                elif record.get("source_deleted") is False:
                    source_status = "retained"
                else:
                    source_status = "unknown"
                problem = record_problem(record)
                upload_state = record.get("upload_state", "")
                if record.get("upload_mode") and record.get("upload_verified"):
                    workflow_status = "upload_verified"
                elif upload_state in {"upload_queued", "queued"}:
                    workflow_status = "upload_queued"
                elif upload_state == "waiting_mp":
                    workflow_status = "waiting_mp"
                elif upload_state in {"checking_instant", "preparing", "uploading", "verifying"}:
                    workflow_status = "upload_active"
                elif upload_state == "failed":
                    workflow_status = "upload_failed"
                elif upload_state in {"computed", "rapid_checked"}:
                    workflow_status = "computed_waiting_upload"
                else:
                    workflow_status = "link_ready"
                try:
                    can_delete = self._source_matches(Path(path), record)
                except (OSError, ValueError):
                    can_delete = False
                delivery = {
                    channel: delivery_status(
                        record, channel, self._record_delivery_context(channel, record), self._telegram_delivery_store,
                                             self._legacy_telegram_delivered)
                    for channel in ("telegram", "ordinary_upload_telegram")
                }
                failure = self._retry_failures.get(path)
                if failure:
                    identity = record.get("cloud_fingerprint") if record.get("source_type") == "cloud" else [
                        record.get("size"), record.get("mtime_ns"), record.get("inode"),
                    ]
                    if failure.get("identity") != identity:
                        failure = None
                display_status = workflow_summary(
                    record, problem, delivery["telegram"], delivery["ordinary_upload_telegram"],
                    self._ordinary_upload_telegram_enabled,
                    self._instant_upload_forward_eligible(record), failure,
                )
                items.append({"name": record.get("name") or Path(path).name, "size": record.get("size"), "link": record.get("link", ""),
                              "id": self._record_id(path, record), "can_delete": can_delete,
                              "link_valid": not problem, "link_error": problem,
                              "generated_at": record.get("generated_at"), "source_status": source_status,
                              "source_type": record.get("source_type", "local"), "storage": record.get("storage", "local"),
                              "source_path": record.get("source_path", path),
                              "upload_state": record.get("upload_state", ""), "upload_note": record.get("upload_note", ""),
                              "upload_mode": record.get("upload_mode", ""),
                              "upload_verified": record.get("upload_verified", False),
                              "display_status": display_status,
                              "upload_kind": record.get("upload_kind", ""),
                              "ordinary_upload_telegram_sent": record.get("ordinary_upload_telegram_sent", False),
                              "ordinary_upload_telegram_enabled": self._ordinary_upload_telegram_enabled,
                              "instant_upload_telegram_enabled": self._instant_upload_forward_eligible(record),
                              "telegram_sent": record.get("telegram_sent", False),
                              "workflow_status": workflow_status,
                              "upload_first_error": record.get("upload_first_error", ""),
                              "upload_path": record.get("upload_cloud_item", {}).get("path", ""),
                              "upload_cloud_copy_deleted": record.get("upload_cloud_copy_deleted", False),
                              "upload_cloud_delete_note": record.get("upload_cloud_delete_note", ""),
                              "deleted_at": record.get("deleted_at"), "cloud_delete_state": record.get("cloud_delete_state", ""), "cloud_delete_note": record.get("cloud_delete_note", "")})
            return {"ok": True, "items": items, "total": len(records), "limit": 100,
                    "local_delete_source_enabled": self._local_delete_source,
                    "local_upload_delete_source_enabled": self._local_upload_delete_source,
                    "cloud_delete_source_enabled": self._cloud_delete_source,
                    "cloud_delete_enabled": self._cloud_delete_enabled,
                    "progress": progress["items"], "pending": progress["pending"],
                    "worker_alive": progress["worker_alive"], "failed_tasks": progress["failed_tasks"]}
        except (OSError, ValueError, TypeError):
            return {"ok": False, "message": "读取生成记录失败，原记录已保留，请检查日志或文件权限"}

    def stop_service(self) -> None:
        if self._stopping is not None:
            self._stopping.set()
        if self._local_upload_queue_wake is not None:
            self._local_upload_queue_wake.set()
        if self._condition is not None:
            with self._condition:
                self._condition.notify_all()
        if self._observer is not None:
            self._observer.stop()
            self._observer.join()
            self._observer = None
        if self._worker is not None and self._worker is not threading.current_thread():
            self._worker.join()
            self._worker = None
        if self._movie_hash_thread is not None and self._movie_hash_thread is not threading.current_thread():
            self._movie_hash_thread.join()
            self._movie_hash_thread = None
        if self._local_upload_worker is not None and self._local_upload_worker is not threading.current_thread():
            self._local_upload_worker.join()
            self._local_upload_worker = None
        self._movie_hash_job = None
        if self._web_login is not None:
            self._web_login.close()
            self._web_login = None

    def _save_config(self) -> None:
        fields = ("enabled", "movie_series_parallel", "folder", "recursive", "cron", "output", "output_enabled", "monitor_enabled", "scan_enabled", "extensions", "min_age", "min_file_size", "local_delete_source", "cloud_delete_source", "delete_small_files", "cloud_delete_enabled", "telegram_enabled", "telegram_aggregate", "telegram_aggregate_window", "telegram_forward_delay", "orphan_telegram_forward_delay", "telegram_mode", "telegram_chat_id", "telegram_thread_id", "ordinary_upload_telegram_enabled", "instant_upload_telegram_enabled", "ordinary_upload_telegram_targets", "ordinary_upload_telegram_thread_id", "cloud_enabled", "cloud_scan_enabled", "cloud_storage", "cloud_folder", "cloud_recursive", "cloud_cron", "cloud_read_timeout", "cloud_monitor_enabled", "cloud_life_source")
        config = {name: getattr(self, f"_{name}") for name in fields + UPLOAD_FIELDS + ("retry_limit",)}
        config.update(telegram_token=self._telegram_token, onlyonce=self._onlyonce,
                      instant_upload_forward_since=self._instant_upload_forward_since,
                      cloud_delete_scope=self._cloud_delete_scope,
                      local_upload_cloud_delete_scope=self._local_upload_cloud_delete_scope)
        self.update_config(config)

    def get_form(self) -> Tuple[List[dict], Dict[str, Any]]:
        def field(component: str, model: str, label: str, **props: Any) -> dict:
            if "persistent_hint" in props:
                props["persistent-hint"] = props.pop("persistent_hint")
            props.update({"model": model, "label": label, "class": "mb-5"})
            return {"component": component, "props": props}

        return [{"component": "VForm", "content": [
            {"component": "VCardTitle", "text": "通用设置"},
            field("VSwitch", "enabled", "启用插件"),
            field("VSwitch", "output_enabled", "生成本地 TXT 文件", hint="本地与网盘链接合并输出；关闭仍保留内部记录。", persistent_hint=True),
            field("VSwitch", "include_subdirectories", "包含子目录", hint="本地与网盘共用；旧配置不一致时请先选择再保存。", persistent_hint=True),
            field("VSwitch", "movie_series_parallel", "电影/剧集两路并发", hint="本地与网盘共用；开启最多同时计算一部电影和一项剧集，关闭则所有文件单路。", persistent_hint=True),
            field("VTextField", "output", "TXT 输出路径", placeholder="留空自动选择 ed2k.txt 路径"),
            field("VTextField", "extensions", "处理文件扩展名", placeholder="留空处理全部文件，例如 mkv,mp4,flac"),
            field("VTextField", "min_age", "公共稳定等待秒数", type="number", hint="本地和网盘共用，请选择上传完成目录。", persistent_hint=True),
            field("VTextField", "min_file_size_gb", "生成链接最小文件大小（GB）", type="number", step="any", min=0, placeholder="例如0.5、1、1.5，仅填数值", hint="小于此值不生成、不转发；留空或0不限，单位GB。", persistent_hint=True),
            field("VTextField", "retry_limit", "失败后自动重试次数", type="number", min=0, max=10, hint="0表示不自动重试；最多10次，不含首次处理。达到上限后保留失败记录，可手动增量补扫重试。", persistent_hint=True),
            {"component": "VCardTitle", "text": "本地计算，上传115"},
            field("VSwitch", "local_upload_enabled", "启用本地计算上传115"),
            field("VSelect", "local_upload_mode", "上传方式", items=[{"title": "使用现有MP整理上传（复制）", "value": "mp"}, {"title": "调用115插件直接上传（不整理）", "value": "direct"}, {"title": "调用CloudDrive2插件直接上传（不整理）", "value": "clouddrive"}]),
            field("VTextField", "local_upload_folder", "本地计算上传目录", hint="多个目录用英文逗号分隔；自动监控新增文件，包含子目录及过滤沿用通用设置。", persistent_hint=True),
            field("VTextField", "local_upload_target", "上传目标目录（直传模式）", hint="115模式填115绝对路径；CloudDrive2模式填其115挂载点下完整路径（含挂载点名称），不填NAS挂载路径。", persistent_hint=True),
            field("VTextField", "local_upload_rate", "直传速度上限（MiB/s）", type="number", min=0, max=128, hint="默认8，0不限速；仅限制本插件向115或CloudDrive2传输，CloudDrive2到网盘的速度由其设置控制。", persistent_hint=True),
            field("VSwitch", "local_upload_delete_source", "输出成功后删除本地源文件", hint="仅本模块生效；115上传核验及所选输出全部成功后再次校验本地身份再删除。", persistent_hint=True),
            field("VSwitch", "local_upload_delete_cloud_copy", "网盘副本删除", hint="仅115插件直传支持；CloudDrive2模式不删除网盘副本。", persistent_hint=True),
            {"component": "VAlert", "props": {"type": "info"}, "text": "先计算本地ED2K与SHA1，再上传并核验后转发。MP模式只接收成功回执；CloudDrive2复用已登录插件，等待云端完成与SHA1一致，缺少SHA1则保留本地文件。CloudDrive2上传类型未知，不触发孤本转发。"},
            {"component": "VCardTitle", "text": "本地监控"},
            field("VTextField", "folder", "本地监控目录", placeholder="/downloads/complete,/media/movies", hint="容器内绝对路径，多个用英文逗号分隔，最多32个。", persistent_hint=True),
            field("VSwitch", "monitor_enabled", "本地实时监控文件"),
            field("VSwitch", "local_delete_source", "输出成功后删除本地源文件", hint="仅本地监控生效；所选输出全部成功且文件身份未变化后删除。", persistent_hint=True),
            field("VSwitch", "delete_small_files", "低于阈值文件自动删源", hint="稳定等待后直接删除低于阈值的非空本地文件，不生成、不发送；不可恢复。", persistent_hint=True),
            field("VSwitch", "scan_enabled", "本地定时增量补扫"),
            field("VTextField", "cron", "本地补扫计划", hint="默认每 10 分钟：*/10 * * * *", persistent_hint=True),
            {"component": "VCardTitle", "text": "网盘监控"},
            field("VSwitch", "cloud_enabled", "启用网盘增量生成"),
            field("VSwitch", "cloud_delete_source", "输出成功后删除网盘源文件", hint="仅网盘监控生效；开启后即授权当前115账号及所选目录范围；CloudDrive监控不提供删源。", persistent_hint=True),
            field("VSelect", "cloud_storage", "网盘存储", items=[{"title": "115网盘Plus", "value": "115网盘Plus"}, {"title": "CloudDrive储存", "value": "CloudDrive储存"}]),
            field("VTextField", "cloud_folder", "网盘监控目录", placeholder="/电影,/电视剧", hint="同一存储内的绝对路径，多个用英文逗号分隔，最多32个。", persistent_hint=True),
            field("VSwitch", "cloud_monitor_enabled", "115生活事件监控（近实时）", hint="仅处理开启后的新增事件，不扫描已有文件；每分钟检查。", persistent_hint=True),
            field("VTextField", "cloud_cron", "网盘补扫计划", hint="仅开启网盘定时增量补扫时生效，默认每10分钟。", persistent_hint=True),
            field("VTextField", "cloud_read_timeout", "网盘读取超时（秒）", type="number", hint="30至1800秒，默认300。", persistent_hint=True),
            field("VSwitch", "cloud_scan_enabled", "网盘定时增量补扫", hint="开启后才按网盘补扫计划执行；关闭不影响手动补扫或生活事件触发。", persistent_hint=True),
            field("VSelect", "cloud_life_source", "生活事件来源", items=[{"title": "复用115插件监听（不额外请求生活接口）", "value": "shared"}, {"title": "独立轮询（每分钟一次生活接口）", "value": "direct"}]),
            {"component": "VCardTitle", "text": "ED2K链接自动转发"},
            field("VSwitch", "telegram_enabled", "发送 ED2K 链接到 Telegram"),
            field("VSwitch", "telegram_aggregate", "聚合转发", hint="同剧名同季数链接合并为一条换行消息。", persistent_hint=True),
            field("VTextField", "telegram_aggregate_window", "聚合转发延迟等待秒数", type="number", min=0, max=3600, hint="同剧同季新增文件重置等待；到期先发已完成链接，剩余后续补发，默认600秒。", persistent_hint=True),
            field("VTextField", "telegram_forward_delay", "链接延迟转发秒数", type="number", min=0, max=86400, hint="链接生成及上传核验完成后等待指定秒数再发送；0表示不额外延迟。聚合等待较长时按较长时间执行。", persistent_hint=True),
            # field("VSelect", "telegram_mode", "Telegram 发送方式", items=[{"title": "Bot Token（机器人）", "value": "bot"}, {"title": "个人账号（Telethon）", "value": "user"}]),
            # field("VTextField", "telegram_token", "Telegram Bot Token", type="password"),
            {"component": "VAlert", "props": {"type": "info", "variant": "tonal", "class": "mb-5"}, "text": "仅使用个人账号发送，可在插件页面完成授权；请使用可信网络或 HTTPS。"},
            field("VTextarea", "telegram_chat_id", "Telegram 接收目标（多个）", rows=1, placeholder="每行一个 @用户名、数字 Chat ID 或公开 t.me 链接", hint="支持换行、逗号或分号分隔；指定群组话题可填 @群组|话题ID，最多50个目标。", persistent_hint=True),
            field("VTextField", "telegram_thread_id", "Telegram 话题线程 ID", placeholder="普通私聊、群组、频道留空", hint="仅用于带话题的超级群组。", persistent_hint=True),
            {"component": "VCardTitle", "text": "FUCK孤本"},
            field("VSwitch", "ordinary_upload_telegram_enabled", "普通上传完成后独立转发"),
            field("VSwitch", "instant_upload_telegram_enabled", "秒传完成后独立转发"),
            field("VTextarea", "ordinary_upload_telegram_targets", "孤本专用接收目标（多个）", rows=1, placeholder="@孤本接收机器人, @频道用户名", hint="普通上传或已确认秒传并完成大小与SHA1核验后，按对应开关发送；MP模式依据115插件上传回执判断，回执缺失时不发送。", persistent_hint=True),
            field("VTextField", "ordinary_upload_telegram_thread_id", "默认话题线程 ID（可选）", placeholder="不使用默认话题时留空", hint="指定单个目标话题可在目标后加 |话题ID。", persistent_hint=True),
            field("VTextField", "orphan_telegram_forward_delay", "孤本延迟转发秒数", type="number", min=0, max=86400, hint="孤本转存独立等待时间；不影响常规ED2K链接转发。0表示不额外延迟。", persistent_hint=True),
            field("VSwitch", "onlyonce", "保存后立即扫描一次"),
        ]}], {"enabled": False, "movie_series_parallel": self._movie_series_parallel, "folder": "", "recursive": True, "include_subdirectories": self._recursive if self._recursive == self._cloud_recursive else None, "monitor_enabled": True, "scan_enabled": False, "output_enabled": True, "output": "", "extensions": "", "min_age": 60, "min_file_size": "", "min_file_size_gb": minimum_gb_value(self._min_file_size), "retry_limit": self._retry_limit, "local_delete_source": False, "local_upload_delete_source": False, "local_upload_delete_cloud_copy": False, "cloud_delete_source": False, "delete_small_files": False, "cloud_delete_enabled": False, "telegram_enabled": False, "telegram_aggregate": False, "telegram_aggregate_window": 600, "telegram_forward_delay": self._telegram_forward_delay, "orphan_telegram_forward_delay": self._orphan_telegram_forward_delay, "telegram_mode": "user", "telegram_chat_id": "", "telegram_thread_id": "", "ordinary_upload_telegram_enabled": False, "instant_upload_telegram_enabled": False, "ordinary_upload_telegram_targets": "", "ordinary_upload_telegram_thread_id": "", "cron": DEFAULT_CRON, "onlyonce": False, "cloud_enabled": False, "cloud_scan_enabled": False, "cloud_storage": "115网盘Plus", "cloud_folder": "", "cloud_recursive": True, "cloud_cron": DEFAULT_CRON, "cloud_read_timeout": 300, "cloud_monitor_enabled": False, "cloud_life_source": "shared", "local_upload_enabled": False, "local_upload_mode": "mp", "local_upload_folder": "", "local_upload_target": "", "local_upload_rate": self._local_upload_rate}
