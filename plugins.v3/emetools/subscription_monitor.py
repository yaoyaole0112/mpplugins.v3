"""Independent Telegram user-account monitor for MoviePilot subscriptions."""

import asyncio
import re
import threading
import time
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from types import SimpleNamespace

from app.sdk.logging import logger
from app.runtime.settings import get_runtime_setting
from .record_history import recent_records

try:
    from telethon import TelegramClient, events
    from telethon.errors import (AuthKeyDuplicatedError, ChatForwardsRestrictedError,
                                 SessionPasswordNeededError)
    from telethon.sessions import StringSession
except ImportError:
    TelegramClient = events = StringSession = SessionPasswordNeededError = AuthKeyDuplicatedError = None
    ChatForwardsRestrictedError = None


def normalize_channel(value):
    value = str(value or "").strip()
    value = re.sub(r"^https?://(?:www\.)?t\.me/", "", value, flags=re.I).strip("/@")
    if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]{4,31}", value):
        raise ValueError("请输入公开频道的 @用户名或 t.me/频道链接")
    return value.lower()


def matches_subscription(text, sub):
    """Conservative match: title or explicit TMDB ID, then reject conflicting metadata."""
    text = text or ""
    title = re.split(r"\n\s*\n", text.strip(), maxsplit=1)[0][:120]
    name = (sub.get("name") or "").strip()
    media_id = str(sub.get("media_id") or "") if str(sub.get("media_source") or "").lower().endswith(("tmdb", "themoviedb")) else ""
    named = bool(name and re.search(re.escape(name), text, re.I))
    if named and len(name) <= 3:
        named = bool(
            re.search(
                rf"《\s*{re.escape(name)}\s*》|"
                rf"(?<![\w\u3400-\u9fff]){re.escape(name)}"
                rf"(?![\w\u3400-\u9fff]).{{0,30}}(?:[Ss]\d+|第\s*\d+\s*[季集])",
                title, re.I,
            ) or re.search(
                rf"(?:影视|剧名|片名|标题)\s*[:：]\s*《?\s*{re.escape(name)}\s*》?"
                rf"(?![\w\u3400-\u9fff])",
                text, re.I,
            )
        )
    id_hit = bool(media_id and re.search(
        rf"(?:(?:tmdb|themoviedb)\s*(?:id)?\s*[:：#]?\s*|themoviedb\.org/(?:tv|movie)/){re.escape(media_id)}\b",
        text, re.I))
    if not (named or id_hit):
        return False
    declared_id = re.search(r"(?:tmdb|themoviedb)\s*[:：]?\s*(\d+)", text, re.I)
    if declared_id and media_id and declared_id.group(1) != media_id:
        return False
    year = str(sub.get("year") or "")
    declared_year = re.search(r"\b(?:19|20)\d{2}\b", title)
    if year and declared_year and declared_year.group() != year:
        return False
    kind = str(sub.get("type") or "").lower()
    if ("电影" in kind or "movie" in kind) and re.search(r"电视剧|剧集|\btv\b|\bseries\b", title, re.I):
        return False
    if ("电视剧" in kind or "剧集" in kind or kind == "tv") and re.search(r"电影|影片|\bmovie\b|\bfilm\b", title, re.I):
        return False
    season = sub.get("season")
    if season is not None and ("电视剧" in kind or "剧集" in kind or kind == "tv"):
        try:
            number = int(season)
        except (TypeError, ValueError):
            return False
        check = text
        if not re.search(rf"\b[Ss]0*{number}(?!\d)|第\s*{number}\s*季", check):
            return False
    return True


def matches_keyword(text, keywords, blacklist):
    try:
        if any(re.search(pattern, text or "", re.I) for pattern in blacklist):
            return False
        return any(re.search(pattern, text or "", re.I) for pattern in keywords)
    except re.error:
        return False


class SubscriptionMonitor:
    """Telethon client belongs to one dedicated event loop; no cross-loop client access."""

    def __init__(self, plugin):
        self.plugin = plugin
        self.loop = None
        self.thread = None
        self.client = None
        self.code_hash = None
        self.phone = None
        self.channel_ids = {"sub": set(), "kw": set()}
        self._channel_entities = {}
        self._poll_failures = {}
        self._poll_errors = {}
        saved_titles = self.plugin.get_data("monitor_channel_titles") or {}
        self.channel_titles = {scope: dict(saved_titles.get(scope) or {}) for scope in ("sub", "kw")} if isinstance(saved_titles, dict) else {"sub": {}, "kw": {}}
        saved_hits = recent_records(self.plugin.get_data("monitor_hits") or [], limit=40)
        self.hits = deque(saved_hits, maxlen=40)
        # Keep de-duplication across MoviePilot/plugin restarts.  Telegram can
        # deliver the same post once through the live handler and again through
        # the one-minute backfill, so the key must use the canonical numeric
        # peer id rather than the raw ``chat_id`` representation.
        self._seen = set()
        self._seen_order = deque()
        self._forwarding = set()
        self._load_seen()
        self._last_msg_ids = {}
        self._load_checkpoints()
        self._subscriptions = []
        self._last_refresh = 0
        self._subscription_task = None
        self._subscription_executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="emetools-subscriptions")
        self._subscription_retry_after = 0
        self._subscription_failures = 0
        self._subscription_error = ""
        self._subscription_timeout = 12
        self._watchdog = None
        self.last_error = ""
        self.last_event = ""
        self.last_poll = ""
        self._forward_bot_username = ""
        self._forward_bot_token = ""
        # Backfill must never replay posts that already existed when this
        # monitor instance started (especially on the first upgrade before a
        # persistent seen-list has been written).
        self._monitor_started_at = time.time()

    def _save_hits(self):
        try:
            self.plugin.save_data("monitor_hits", list(self.hits))
        except Exception as exc:
            logger.warning("媒体增强 Telegram：保存命中记录失败：%s", type(exc).__name__)

    @staticmethod
    def _message_key(chat_id, message_id):
        value = int(chat_id or 0)
        text = str(value)
        peer_id = int(text[4:]) if text.startswith("-100") else abs(value)
        return peer_id, int(message_id)

    def _load_seen(self):
        try:
            saved = self.plugin.get_data("monitor_seen_messages") or []
        except Exception:
            saved = []
        if not isinstance(saved, list):
            return
        for item in saved[-3000:]:
            try:
                key = (int(item[0]), int(item[1]))
            except (TypeError, ValueError, IndexError):
                continue
            if key not in self._seen:
                self._seen.add(key)
                self._seen_order.append(key)

    def _mark_seen(self, key):
        if key in self._seen:
            return
        self._seen.add(key)
        self._seen_order.append(key)
        while len(self._seen_order) > 3000:
            self._seen.discard(self._seen_order.popleft())
        try:
            self.plugin.save_data("monitor_seen_messages", [list(item) for item in self._seen_order])
        except Exception as exc:
            logger.warning("媒体增强 Telegram：保存消息去重记录失败：%s", type(exc).__name__)

    def _load_checkpoints(self):
        try:
            saved = self.plugin.get_data("monitor_checkpoints") or {}
            if isinstance(saved, dict):
                self._last_msg_ids = {str(k): int(v) for k, v in saved.items() if int(v) > 0}
        except (TypeError, ValueError, AttributeError):
            self._last_msg_ids = {}

    def _save_checkpoints(self):
        try:
            self.plugin.save_data("monitor_checkpoints", dict(self._last_msg_ids))
        except Exception as exc:
            logger.warning("媒体增强 Telegram：保存频道游标失败：%s", type(exc).__name__)

    def _advance_checkpoint(self, chat_id, message_id):
        key = str(self._message_key(chat_id, message_id)[0])
        msg_id = int(message_id)
        if msg_id > self._last_msg_ids.get(key, 0):
            self._last_msg_ids[key] = msg_id
            self._save_checkpoints()

    def _channel_display_name(self, peer_id):
        entity = self._channel_entities.get(peer_id)
        if entity is not None:
            title = str(getattr(entity, "title", None) or "").strip()
            username = str(getattr(entity, "username", None) or "").strip()
            if title:
                return title
            if username:
                return f"@{username.lstrip('@')}"
        for titles in self.channel_titles.values():
            for channel, title in titles.items():
                if str(channel).strip() and title:
                    configured = str(channel).strip().lstrip("@").lower()
                    shown = str(title).strip()
                    if configured and shown and configured == shown.lstrip("@").lower():
                        return f"@{shown.lstrip('@')}"
        return str(peer_id)

    def _ensure_loop(self):
        if self.thread and self.thread.is_alive():
            return
        ready = threading.Event()

        def run():
            self.loop = asyncio.new_event_loop()
            asyncio.set_event_loop(self.loop)
            ready.set()
            self.loop.run_forever()
            self.loop.close()

        self.thread = threading.Thread(target=run, name="EmeToolsTelegram", daemon=True)
        self.thread.start()
        ready.wait(5)

    async def call(self, coro):
        self._ensure_loop()
        return await asyncio.wrap_future(asyncio.run_coroutine_threadsafe(coro, self.loop))

    async def _close_client(self):
        client, self.client = self.client, None
        if client:
            try:
                await client.disconnect()
            except Exception:
                logger.debug("媒体增强 Telegram：关闭旧客户端失败", exc_info=True)

    async def _connect(self, fresh=False):
        if TelegramClient is None:
            raise ValueError("未安装 telethon，请重新安装插件依赖并重启 MoviePilot")
        if not self.plugin._tg_api_id or not self.plugin._tg_api_hash:
            raise ValueError("请先在设置中保存 Telegram API ID 和 API Hash")
        if self.client is None:
            logger.info("媒体增强 Telegram：初始化用户账号监听客户端")
            session = "" if fresh else self.plugin._tg_session
            self.client = TelegramClient(StringSession(session), int(self.plugin._tg_api_id), self.plugin._tg_api_hash)
            self.client.add_event_handler(self._on_message, events.NewMessage(incoming=True))
        if not self.client.is_connected():
            logger.info("媒体增强 Telegram：开始连接 Telegram")
            try:
                await self.client.connect()
            except AuthKeyDuplicatedError:
                await self._close_client()
                raise
            logger.info("媒体增强 Telegram：连接成功")
        return self.client

    async def _authorized(self):
        client = await self._connect()
        if not await client.is_user_authorized():
            raise ValueError("请先登录 Telegram 账号")
        return client

    async def send_text_to_bot(self, username, text):
        username = str(username or "").strip().lstrip("@")
        if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]{4,31}", username):
            raise ValueError("请输入目标 Telegram Bot 用户名")
        text = str(text or "").strip()
        if not text:
            raise ValueError("Telegram 消息不能为空")
        client = await self._authorized()
        entity = await client.get_entity(username)
        if not getattr(entity, "bot", False):
            raise ValueError("目标 Telegram 用户不是 Bot")
        message = await client.send_message(entity, text, parse_mode=None, link_preview=False)
        return {"ok": True, "message_id": getattr(message, "id", None)}

    async def send_code(self, phone):
        if not re.fullmatch(r"\+\d{7,15}", phone or ""):
            raise ValueError("手机号需为国际格式，例如 +8613800000000")
        try:
            client = await self._connect()
            result = await client.send_code_request(phone)
        except AuthKeyDuplicatedError:
            logger.warning("媒体增强 Telegram：旧登录 session 已被重复使用，改用全新临时 session 请求验证码")
            await self._close_client()
            client = await self._connect(fresh=True)
            result = await client.send_code_request(phone)
        self.phone, self.code_hash = phone, result.phone_code_hash
        self.last_error = ""
        logger.info("媒体增强 Telegram：登录验证码已请求（手机号及验证码不记录）")
        return {"ok": True, "message": "验证码已发送，请在 Telegram 中查看"}

    async def sign_in(self, code="", password=""):
        if not self.phone or not self.code_hash:
            raise ValueError("请先发送验证码")
        client = await self._connect()
        try:
            if password:
                await client.sign_in(password=password)
            else:
                if not re.fullmatch(r"\d{4,8}", code):
                    raise ValueError("请输入 Telegram 验证码")
                await client.sign_in(phone=self.phone, code=code, phone_code_hash=self.code_hash)
        except SessionPasswordNeededError:
            return {"ok": False, "password_required": True, "message": "请输入二步验证密码"}
        self.plugin._tg_session = client.session.save()
        self.plugin._persist()
        self.code_hash = None
        self.last_error = ""
        logger.info("媒体增强 Telegram：账号登录成功，session 已保存")
        return {"ok": True, "message": "Telegram 登录成功"}

    async def logout(self):
        for scope in ("sub", "kw"):
            self.plugin._monitor_config[scope]["enabled"] = False
            self.channel_ids[scope].clear()
        if self.client:
            await self.client.log_out()
            self.client = None
        self.plugin._tg_session = ""
        self.plugin._persist()
        logger.info("媒体增强 Telegram：已退出登录并停止监控")
        return {"ok": True}

    async def start(self, scope):
        logger.info("媒体增强 Telegram：准备启动 %s 监控", scope)
        client = await self._authorized()
        config = self.plugin._monitor_config[scope]
        if not config["channels"]:
            raise ValueError("请先配置监控频道")
        if scope == "kw" and not config["keywords"]:
            raise ValueError("请先配置关键词")
        if not self.plugin._tg_forward_token:
            raise ValueError("请先在设置中配置转发 Bot Token")
        ids = set()
        titles = {}
        for channel in config["channels"]:
            entity = await client.get_entity(channel)
            peer_id = int(entity.id)
            ids.add(peer_id)
            self._channel_entities[peer_id] = entity
            titles[str(channel)] = str(getattr(entity, "title", None) or getattr(entity, "username", None) or channel)
            checkpoint_key = str(peer_id)
            if checkpoint_key not in self._last_msg_ids:
                latest = await client.get_messages(entity, limit=1)
                if latest:
                    self._last_msg_ids[checkpoint_key] = int(latest[0].id)
                    logger.info("媒体增强 Telegram：初始化频道游标，频道ID=%s，消息ID=%s",
                                peer_id, latest[0].id)
            logger.info("媒体增强 Telegram：%s 已解析频道 @%s（ID %d）", scope, channel, entity.id)
        self._save_checkpoints()
        self.channel_ids[scope] = ids
        self.channel_titles[scope] = titles
        self.plugin.save_data("monitor_channel_titles", self.channel_titles)
        self.plugin._monitor_config[scope]["enabled"] = True
        self.plugin._persist()
        if self._watchdog is None or self._watchdog.done():
            self._watchdog = asyncio.create_task(self._poll_channels())
        logger.info("媒体增强 Telegram：%s 监控已启动，共监听 %d 个频道", scope, len(ids))
        return {"ok": True}

    async def stop(self, scope):
        self.channel_ids[scope].clear()
        self.plugin._monitor_config[scope]["enabled"] = False
        self.plugin._persist()
        logger.info("媒体增强 Telegram：%s 监控已停止", scope)
        return {"ok": True}

    async def resume(self):
        if not self.plugin._enabled or not self.plugin._tg_session:
            return
        for scope in ("sub", "kw"):
            if self.plugin._monitor_config[scope]["enabled"]:
                try:
                    await self.start(scope)
                except Exception as exc:
                    self.last_error = f"{scope} 监控恢复失败：{type(exc).__name__}"
                    logger.warning("媒体增强 %s 监控恢复失败: %s", scope, type(exc).__name__)
        if any(self.plugin._monitor_config[scope]["enabled"] for scope in ("sub", "kw")):
            if self._watchdog is None or self._watchdog.done():
                self._watchdog = asyncio.create_task(self._poll_channels())

    async def shutdown(self):
        logger.info("媒体增强 Telegram：停止频道轮询并断开连接")
        if self._watchdog:
            self._watchdog.cancel()
            self._watchdog = None
        if self._subscription_task and not self._subscription_task.done():
            self._subscription_task.cancel()
            await asyncio.gather(self._subscription_task, return_exceptions=True)
        self._subscription_executor.shutdown(wait=False, cancel_futures=True)
        if self.client:
            await self.client.disconnect()
            self.client = None
        self.channel_ids = {"sub": set(), "kw": set()}
        self._channel_entities.clear()

    async def status(self):
        retained_hits = recent_records(list(self.hits), limit=40)
        if retained_hits != list(self.hits):
            self.hits = deque(retained_hits, maxlen=40)
            self._save_hits()
        # A connected MTProto transport can be waiting for a login code (or
        # hold a revoked auth key). Only authorization proves login succeeded.
        logged = False
        if (self.client and self.client.is_connected()) or (self.plugin._tg_session and self.plugin._tg_api_id):
            try:
                await asyncio.wait_for(self._authorized(), timeout=8)
                logged = True
            except ValueError as exc:
                if not self.code_hash:
                    self.last_error = str(exc)
            except AuthKeyDuplicatedError:
                self.last_error = "Telegram 旧会话被重复使用，请点击“发送验证码”重新登录"
            except Exception as exc:
                self.last_error = f"Telegram 状态检查失败：{type(exc).__name__}"
        if logged:
            # Also resolve channels from a stopped scope; both tabs should
            # show the actual Telegram title without starting monitoring.
            changed = False
            for scope in ("sub", "kw"):
                for channel in self.plugin._monitor_config[scope].get("channels", []):
                    if channel in self.channel_titles[scope]:
                        continue
                    try:
                        entity = await asyncio.wait_for(self.client.get_entity(channel), timeout=5)
                        title = getattr(entity, "title", None) or getattr(entity, "username", None)
                        if title:
                            self.channel_titles[scope][channel] = str(title)
                            changed = True
                    except Exception as exc:
                        logger.warning("媒体增强 Telegram：读取频道名称失败，频道=%s，错误=%s", channel, type(exc).__name__)
            if changed:
                self.plugin.save_data("monitor_channel_titles", self.channel_titles)
        poll_warnings = {
            scope: "；".join(self._poll_errors[peer_id] for peer_id in sorted(self.channel_ids[scope])
                             if peer_id in self._poll_errors)
            if self.plugin._monitor_config[scope]["enabled"] else ""
            for scope in ("sub", "kw")
        }
        return {"configured": bool(self.plugin._tg_api_id and self.plugin._tg_api_hash), "logged_in": logged,
                "dependency_ready": TelegramClient is not None, "hits": list(self.hits),
                "last_error": self.last_error, "last_event": self.last_event,
                "poll_warnings": poll_warnings,
                "last_poll": self.last_poll,
                "listening_channels": {scope: len(self.channel_ids[scope]) for scope in ("sub", "kw")},
                "channel_titles": {scope: dict(self.channel_titles[scope]) for scope in ("sub", "kw")},
                "subscription_count": len(self._subscriptions),
                "subscription_warning": self._subscription_error,
                "subscription_refreshing": bool(self._subscription_task and not self._subscription_task.done()),
                "sub": dict(self.plugin._monitor_config["sub"]), "kw": dict(self.plugin._monitor_config["kw"])}

    async def _poll_channels(self):
        """Backfill recent channel posts, including messages missed during a disconnect."""
        while any(self.plugin._monitor_config[scope]["enabled"] for scope in ("sub", "kw")):
            stage = "连接 Telegram"
            try:
                if self.plugin._monitor_config["sub"]["enabled"] and (not self._last_refresh or time.monotonic() - self._last_refresh > 300):
                    await self._refresh_subscriptions()
                for scope in ("sub", "kw"):
                    if self.plugin._monitor_config[scope]["enabled"] and not self.channel_ids[scope]:
                        stage = f"恢复 {scope} 监控"
                        await self.start(scope)
                stage = "连接 Telegram"
                client = await asyncio.wait_for(self._authorized(), timeout=12)
                checked = 0
                recent = 0
                failures = 0
                for peer_id in sorted(self.channel_ids["sub"] | self.channel_ids["kw"]):
                    try:
                        # Use the entity resolved at startup; resolving a bare
                        # numeric ID on every call can fail after reconnects.
                        entity = self._channel_entities.get(peer_id, peer_id)
                        min_id = self._last_msg_ids.get(str(peer_id), 0)
                        messages = await asyncio.wait_for(
                            client.get_messages(entity, min_id=min_id, limit=50, reverse=True), timeout=20)
                        checked += 1
                        for message in messages:
                            if message.id <= min_id:
                                continue
                            if message.raw_text:
                                processed = await self._on_message(SimpleNamespace(chat_id=message.chat_id or -int(f"100{peer_id}"),
                                                                                   id=message.id, raw_text=message.raw_text, message=message))
                                if processed is False:
                                    break
                                recent += 1
                            self._advance_checkpoint(peer_id, message.id)
                        if peer_id in self._poll_failures:
                            logger.info("媒体增强 Telegram：频道ID=%s 补漏恢复", peer_id)
                            del self._poll_failures[peer_id]
                        self._poll_errors.pop(peer_id, None)
                    except asyncio.CancelledError:
                        raise
                    except Exception as exc:
                        failures += 1
                        self._poll_errors[peer_id] = (
                            f"频道 {peer_id} 读取超时，Telegram 连接暂时不稳定；下轮自动补漏（游标保留）"
                            if isinstance(exc, TimeoutError) else
                            f"频道 {peer_id} 补漏失败：{type(exc).__name__}（下轮重试，游标保留）")
                        now = time.monotonic()
                        last_warning = self._poll_failures.get(peer_id, 0)
                        if not last_warning or now - last_warning >= 300:
                            logger.warning("媒体增强 Telegram：频道ID=%s 读取新消息失败：%s；其他频道继续，下轮重试",
                                           peer_id, type(exc).__name__)
                            self._poll_failures[peer_id] = now
                self.last_poll = datetime.now().strftime("%m-%d %H:%M:%S")
                logger.info("媒体增强 Telegram：频道补漏完成，成功频道=%d，失败频道=%d，新消息=%d，订阅=%d，累计命中=%d",
                            checked, failures, recent, len(self._subscriptions), len(self.hits))
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                self.last_error = f"频道补漏 {stage} 失败：{type(exc).__name__}"
                logger.warning("媒体增强 Telegram：频道补漏 %s 失败：%s", stage, type(exc).__name__)
            await asyncio.sleep(60)

    async def _refresh_subscriptions(self):
        if self._subscription_task and not self._subscription_task.done():
            return bool(self._last_refresh)
        if time.monotonic() < self._subscription_retry_after:
            return bool(self._last_refresh)
        self._subscription_task = asyncio.create_task(self._load_subscriptions())
        try:
            return await asyncio.wait_for(asyncio.shield(self._subscription_task), timeout=self._subscription_timeout)
        except TimeoutError:
            if self._subscription_task.done() and not self._subscription_task.cancelled():
                return self._subscription_task.result()
            self._subscription_failed("读取超时，后台查询仍在等待完成")
            return bool(self._last_refresh)

    def _subscription_failed(self, reason):
        self._subscription_failures += 1
        delay = min(300, 30 * 2 ** min(self._subscription_failures - 1, 4))
        self._subscription_retry_after = time.monotonic() + delay
        fallback = f"继续使用上次成功读取的 {len(self._subscriptions)} 条订阅" if self._last_refresh else "暂缓订阅匹配，保留消息等待补漏"
        self._subscription_error = f"读取 MoviePilot 订阅失败：{reason}；{fallback}，自动恢复中"
        logger.warning("媒体增强读取订阅暂未完成：%s；%s；最早 %d 秒后重试，同一时间仅保留一个查询",
                       reason, fallback, delay)

    async def _load_subscriptions(self):
        try:
            subscriptions = await asyncio.get_running_loop().run_in_executor(
                self._subscription_executor, self.plugin._subscription_items)
            self._subscriptions = subscriptions
            self._last_refresh = time.monotonic()
            self._subscription_retry_after = 0
            self._subscription_failures = 0
            self._subscription_error = ""
            if self.last_error.startswith(("读取 MoviePilot 订阅失败", "获取MoviePilot订阅失败")):
                self.last_error = ""
            logger.info("媒体增强 Telegram：已同步 MoviePilot 订阅 %d 条", len(self._subscriptions))
            return True
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            self._subscription_failed(type(exc).__name__)
            return bool(self._last_refresh)

    async def resolve_forward_bot(self):
        """复用转发 Bot 配置，按宿主 HTTPS 代理解析目标用户名。"""
        import httpx
        token = self.plugin._tg_forward_token
        if token != self._forward_bot_token or not self._forward_bot_username:
            proxies = get_runtime_setting("PROXY", None)
            proxy = proxies.get("https") if isinstance(proxies, dict) else proxies
            async with httpx.AsyncClient(proxy=proxy, timeout=15) as http:
                response = await http.get(f"https://api.telegram.org/bot{token}/getMe")
                result = response.json()
            if not result.get("ok") or not result.get("result", {}).get("username"):
                raise ValueError("转发 Bot Token 无效")
            self._forward_bot_username = str(result["result"]["username"])
            self._forward_bot_token = token
            logger.info("媒体增强 Telegram：已按 MP 网络配置解析转发 Bot（代理=%s）", bool(proxy))
        return await self.client.get_entity(self._forward_bot_username)

    async def _deliver_message(self, bot, event, peer_id):
        entity = self._channel_entities.get(peer_id)
        restricted = (getattr(event.message, "noforwards", False) is True or
                      getattr(entity, "noforwards", False) is True)
        if not restricted:
            try:
                await self.client.forward_messages(bot, event.message)
                return "原消息转发"
            except Exception as exc:
                if ChatForwardsRestrictedError is None or not isinstance(exc, ChatForwardsRestrictedError):
                    raise
        await self.client.send_message(bot, event.raw_text,
                                       formatting_entities=getattr(event.message, "entities", None),
                                       parse_mode=None, link_preview=False)
        return "频道限制转发，已发送正文与链接（不含附件）"

    async def _on_message(self, event):
        fill = getattr(self.plugin, "_fill", None)
        if fill and fill.busy is True:
            return False
        peer_id = int(str(event.chat_id)[4:]) if str(event.chat_id).startswith("-100") else abs(int(event.chat_id or 0))
        scopes = [scope for scope in ("sub", "kw") if self.plugin._monitor_config[scope]["enabled"] and peer_id in self.channel_ids[scope]]
        if not scopes or not event.raw_text:
            return
        self.last_event = datetime.now().strftime("%m-%d %H:%M:%S")
        key = self._message_key(event.chat_id, event.id)
        if key in self._seen:
            return
        if key in self._forwarding:
            return False
        text = event.raw_text
        # Never log full posts: they can contain private links, credentials or user data.
        logger.info("媒体增强 Telegram：收到频道消息，频道ID=%s，消息ID=%s，监控=%s，正文=%d 字",
                    event.chat_id, event.id, "/".join(scopes), len(text))
        names = []
        subscriptions_ready = True
        if "sub" in scopes:
            if not self._last_refresh or time.monotonic() - self._last_refresh > 300:
                subscriptions_ready = await self._refresh_subscriptions()
            if subscriptions_ready:
                names.extend(sub["name"] for sub in self._subscriptions if matches_subscription(text, sub))
        if "kw" in scopes and matches_keyword(text, self.plugin._monitor_config["kw"]["keywords"], self.plugin._monitor_config["kw"]["blacklist"]):
            names.append("关键词匹配")
        if not names:
            if not subscriptions_ready or ("sub" in scopes and self._subscription_error):
                return False
            logger.info("媒体增强 Telegram：频道ID=%s 消息ID=%s 未命中（已比较订阅=%d）",
                        event.chat_id, event.id, len(self._subscriptions) if "sub" in scopes else 0)
            self._mark_seen(key)
            self._advance_checkpoint(event.chat_id, event.id)
            return
        logger.info("媒体增强 Telegram：频道ID=%s 消息ID=%s 命中 %d 项：%s，开始转发",
                    event.chat_id, event.id, len(names), ", ".join(re.sub(r"[\r\n\x00-\x1f]", " ", str(name))[:55]
                                                             for name in names[:5]))
        if key in self._seen:
            return
        if key in self._forwarding:
            return False
        self._forwarding.add(key)
        try:
            bot = await self.resolve_forward_bot()
            fill = getattr(self.plugin, "_fill", None)
            if fill and fill.busy is True:
                logger.info("媒体增强 Telegram：补全交互期间暂缓频道转发，保留未处理记录")
                return False
            delivery = await self._deliver_message(bot, event, peer_id)
            self._mark_seen(key)
            self._advance_checkpoint(event.chat_id, event.id)
            self.hits.appendleft({"time": datetime.now().strftime("%m-%d %H:%M:%S"),
                                  "timestamp": time.time(),
                                  "channel": self._channel_display_name(peer_id), "matches": names,
                                  "delivery": delivery})
            self._save_hits()
            self.last_error = ""
            logger.info("媒体增强 Telegram：频道ID=%s 消息ID=%s 已转发到指定 Bot，方式=%s", event.chat_id, event.id, delivery)
        except Exception as exc:
            self.last_error = f"转发失败：{type(exc).__name__}"
            logger.warning("媒体增强 Telegram：频道ID=%s 消息ID=%s 转发失败：%s（不记录 Bot Token）",
                           event.chat_id, event.id, type(exc).__name__)
            return False
        finally:
            self._forwarding.discard(key)
