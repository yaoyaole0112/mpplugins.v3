import re
from datetime import datetime
from typing import Any, Literal, Optional

from pydantic import AliasChoices, BaseModel, ConfigDict, Field, SecretStr, field_validator, model_validator

from .channel_dedup import normalize_title

CHANNEL_DEDUP_ATTRIBUTES = {"resolution", "effects", "codec", "source", "fps", "size"}


def task_spec_dedup_enabled(config):
    """仅迁移旧用途/模式；显式规格开关始终优先。"""
    return config.get("spec_dedup_enabled",
                      config.get("purpose", "share") != "traffic" and config.get("resource_dedup_mode") != "off")


def migrated_identity_policy(config):
    """旧任务策略一致时沿用；冲突时采用严格策略，显式全局值优先。"""
    if "channel_dedup_identity_policy" in config:
        return config["channel_dedup_identity_policy"]
    policies = {
        row.get("identity_policy", "defer")
        for row in config.get("tasks") or []
        if isinstance(row, dict) and task_spec_dedup_enabled(row)
    }
    return "allow" if policies == {"allow"} else "defer"


def _normalize_optional_positive_number(value):
    """把历史配置中的空值和 0 统一转换为未设置。"""
    if value is None or value == "":
        return None
    try:
        if float(value) == 0:
            return None
    except (TypeError, ValueError):
        return value
    return value


class BrushTaskPayload(BaseModel):
    """
    刷流任务新增与更新请求模型
    """

    model_config = ConfigDict(populate_by_name=True, extra="ignore")

    id: Optional[str] = None
    name: str = Field(..., min_length=1, max_length=80)
    enabled: bool = True
    notify: bool = True
    site_id: int = Field(..., gt=0)
    downloader: str = Field(..., min_length=1, max_length=80)
    brush_interval: int = Field(10, ge=1, le=1440)
    check_interval: int = Field(5, ge=1, le=1440)
    cron: Optional[str] = None
    active_time_range: Optional[str] = None
    site_ratio_control: bool = False
    site_ratio_target: Optional[float] = Field(None, gt=0)
    disksize: Optional[float] = Field(None, gt=0)
    maxupspeed: Optional[float] = Field(None, gt=0)
    maxdlspeed: Optional[float] = Field(None, gt=0)
    maxdlcount: Optional[int] = Field(None, gt=0)
    freeleech: Literal["", "free", "2xfree"] = "free"
    hr: Literal["yes", "no"] = "yes"
    include: Optional[str] = None
    exclude: Optional[str] = None
    size: Optional[str] = None
    seeder: Optional[str] = None
    timezone_offset: float = 0
    pubtime: Optional[str] = None
    seed_time: Optional[float] = Field(None, gt=0)
    hr_seed_time: Optional[float] = Field(None, gt=0)
    seed_ratio: Optional[float] = Field(None, gt=0)
    seed_size: Optional[float] = Field(None, gt=0)
    download_time: Optional[float] = Field(None, gt=0)
    seed_avgspeed: Optional[float] = Field(None, gt=0)
    seed_inactivetime: Optional[float] = Field(None, gt=0)
    delete_size_range: Optional[str] = None
    up_speed: Optional[float] = Field(None, gt=0)
    dl_speed: Optional[float] = Field(None, gt=0)
    auto_archive_days: Optional[float] = Field(None, gt=0)
    save_path: Optional[str] = None
    delete_except_tags: Optional[str] = None
    except_subscribe: bool = True
    strict_subscribe_identification: bool = False
    proxy_delete: bool = False
    del_no_free: bool = False
    qb_category: Optional[str] = None
    site_hr_active: bool = False
    recent_episodes_only: bool = False
    recent_episodes_days: int = Field(3, ge=1, le=365)
    spec_dedup_enabled: bool = True
    # None retains the legacy filter; an explicit empty list means unrestricted.
    download_categories: Optional[list[str]] = Field(None, max_length=200)
    download_types: list[Literal["movie", "tv", "short_drama", "variety", "anime", "sports", "documentary", "mv", "music"]] = Field(default_factory=list)
    site_skip_tips: bool = False
    rss_support: bool = False
    tag: Optional[str] = Field(None, validation_alias=AliasChoices("tag", "downloader_tag"))

    @model_validator(mode="before")
    @classmethod
    def migrate_spec_dedup_switch(cls, value):
        if isinstance(value, dict) and "spec_dedup_enabled" not in value and (
            "purpose" in value or "resource_dedup_mode" in value
        ):
            return {**value, "spec_dedup_enabled": task_spec_dedup_enabled(value)}
        return value

    @field_validator(
        "disksize",
        "maxupspeed",
        "maxdlspeed",
        "maxdlcount",
        "site_ratio_target",
        "seed_time",
        "hr_seed_time",
        "seed_ratio",
        "seed_size",
        "download_time",
        "seed_avgspeed",
        "seed_inactivetime",
        "up_speed",
        "dl_speed",
        "auto_archive_days",
        mode="before",
    )
    @classmethod
    def normalize_optional_positive_number(cls, value):
        """兼容旧版用 0 表示未配置的可选正数配置。"""
        return _normalize_optional_positive_number(value)

    @field_validator("name", "downloader")
    @classmethod
    def validate_required_text(cls, value: str) -> str:
        """清理必填文本并拒绝纯空白内容"""
        cleaned = str(value or "").strip()
        if not cleaned:
            raise ValueError("字段不能为空")
        return cleaned

    @field_validator(
        "cron",
        "active_time_range",
        "include",
        "exclude",
        "size",
        "seeder",
        "pubtime",
        "delete_size_range",
        "save_path",
        "delete_except_tags",
        "qb_category",
        "tag",
        mode="before",
    )
    @classmethod
    def normalize_optional_text(cls, value):
        """把空白可选文本统一转换为 None"""
        if value is None:
            return None
        cleaned = str(value).strip()
        return cleaned or None

    @field_validator("tag")
    @classmethod
    def validate_tag(cls, value: Optional[str]) -> Optional[str]:
        """qBittorrent 标签不允许包含逗号"""
        if value and "," in value:
            raise ValueError("下载器标签不能包含逗号")
        return value

    @field_validator("download_categories")
    @classmethod
    def normalize_download_categories(cls, value: Optional[list[str]]) -> Optional[list[str]]:
        if value is None:
            return None
        if any(not re.fullmatch(r"(?:movie|tv|music):[^\r\n]{1,1024}", item) for item in value):
            raise ValueError("MoviePilot 整理分类格式无效")
        return list(dict.fromkeys(value))

    @field_validator("size", "seeder", "pubtime", "delete_size_range")
    @classmethod
    def validate_number_range(cls, value: Optional[str]) -> Optional[str]:
        """校验单值或数字范围配置"""
        if value and not re.fullmatch(r"\d+(?:\.\d+)?(?:-\d+(?:\.\d+)?)?", value):
            raise ValueError("请输入数字或数字范围，例如 10 或 10-80")
        return value

    @field_validator("active_time_range")
    @classmethod
    def validate_active_time_range(cls, value: Optional[str]) -> Optional[str]:
        """校验每日开启时间段格式并允许跨越午夜"""
        if not value:
            return None
        if not re.fullmatch(r"\d{2}:\d{2}-\d{2}:\d{2}", value):
            raise ValueError("开启时间段格式应为 HH:MM-HH:MM")
        start, end = value.split("-", 1)
        datetime.strptime(start, "%H:%M")
        datetime.strptime(end, "%H:%M")
        return value

    @field_validator("include", "exclude")
    @classmethod
    def validate_regex(cls, value: Optional[str]) -> Optional[str]:
        """提前校验选种正则表达式"""
        if value:
            re.compile(value)
        return value

    @model_validator(mode="after")
    def validate_site_ratio_control(self):
        """启用站点分享率控制时要求同时配置有效目标值。"""
        if self.site_ratio_control and self.site_ratio_target is None:
            raise ValueError("启用站点分享率控制时必须设置目标分享率")
        return self


class BrushTaskStatePayload(BaseModel):
    """
    刷流任务启停请求模型
    """

    enabled: bool


SHARED_SLOW_DOWNLOAD_DEFAULTS = {
    "shared_slow_download_minutes": 15,
    "shared_min_download_kib_s": 100,
}


class ResourceFlowSettingsPayload(BaseModel):
    """
    刷流插件全局设置请求模型
    """

    enabled: bool = True
    show_sidebar_nav: bool = True
    global_disksize: Optional[float] = Field(None, gt=0)
    global_maxdlcount: Optional[int] = Field(None, gt=0)
    global_maxupspeed: Optional[float] = Field(None, gt=0)
    global_maxdlspeed: Optional[float] = Field(None, gt=0)
    global_proxy_delete: bool = False
    global_torrent_blacklist_enabled: bool = False
    hide_priority_filter_records: bool = False
    global_delete_size_range: Optional[str] = None
    shared_slow_download_minutes: int = Field(SHARED_SLOW_DOWNLOAD_DEFAULTS["shared_slow_download_minutes"], ge=1, le=1440)
    shared_min_download_kib_s: int = Field(SHARED_SLOW_DOWNLOAD_DEFAULTS["shared_min_download_kib_s"], ge=0, le=1048576)
    recent_missing_date_tolerance_days: int = Field(7, ge=1, le=30)
    recent_air_timezone_grace_days: int = Field(2, ge=0, le=14)
    recent_missing_date_ai_enabled: bool = False
    recent_ai_api_base_url: Optional[str] = Field(None, max_length=500)
    recent_ai_model: Optional[str] = Field(None, max_length=200)
    recent_ai_api_key: Optional[SecretStr] = Field(None, max_length=2000)
    recent_ai_api_key_clear: bool = False
    douban_only_action: Literal["exclude", "download"] = "exclude"

    @field_validator("recent_ai_api_base_url", mode="before")
    @classmethod
    def validate_recent_ai_api_base_url(cls, value):
        if value is None or not str(value).strip():
            return None
        from urllib.parse import urlsplit

        cleaned = str(value).strip().rstrip("/")
        parsed = urlsplit(cleaned)
        if (parsed.scheme not in {"https", "http"} or not parsed.hostname
                or parsed.username or parsed.password or parsed.query or parsed.fragment):
            raise ValueError("AI API 地址必须是有效的 HTTP(S) Base URL，不能包含账号、查询参数或片段")
        if parsed.scheme != "https" and parsed.hostname not in {"localhost", "127.0.0.1", "::1"}:
            raise ValueError("AI API 除本机服务外必须使用 HTTPS")
        return cleaned

    @field_validator("recent_ai_model", "recent_ai_api_key", mode="before")
    @classmethod
    def normalize_recent_ai_text(cls, value):
        if value is None:
            return None
        if isinstance(value, SecretStr):
            value = value.get_secret_value()
        cleaned = str(value).strip()
        return cleaned or None

    @model_validator(mode="before")
    @classmethod
    def clear_global_delete_size_range_when_disabled(cls, data):
        """关闭全局动态删种时忽略隐藏阈值，确保无效草稿不会阻止保存。"""
        if not isinstance(data, dict):
            return data
        enabled = data.get("global_proxy_delete", False)
        if enabled not in (False, None, 0, "", "0", "false", "False"):
            return data
        normalized = dict(data)
        normalized["global_delete_size_range"] = None
        return normalized

    @field_validator(
        "global_disksize",
        "global_maxdlcount",
        "global_maxupspeed",
        "global_maxdlspeed",
        mode="before",
    )
    @classmethod
    def normalize_optional_positive_number(cls, value):
        """兼容全局限额中用于表示不限的空值和 0。"""
        return _normalize_optional_positive_number(value)

    @field_validator("global_delete_size_range", mode="before")
    @classmethod
    def normalize_global_delete_size_range(cls, value):
        """清理全局动态删种阈值中的空白值。"""
        if value is None:
            return None
        cleaned = str(value).strip()
        return cleaned or None

    @field_validator("global_delete_size_range")
    @classmethod
    def validate_global_delete_size_range(cls, value: Optional[str]) -> Optional[str]:
        """校验全局动态删种的单值或区间阈值。"""
        if value and not re.fullmatch(r"\d+(?:\.\d+)?(?:-\d+(?:\.\d+)?)?", value):
            raise ValueError("请输入数字或数字范围，例如 100 或 50-100")
        if value:
            limits = [float(item) for item in value.split("-")]
            if any(item <= 0 for item in limits) or (len(limits) > 1 and limits[0] >= limits[1]):
                raise ValueError("动态删种区间下限必须小于上限")
        return value

    @model_validator(mode="after")
    def validate_global_dynamic_delete(self):
        """启用全局动态删种时要求配置有效体积阈值。"""
        if self.global_proxy_delete and not self.global_delete_size_range:
            raise ValueError("启用全局动态删种时必须设置动态删种阈值")
        return self


class ChannelDedupSettingsPayload(BaseModel):
    """频道重复资源过滤配置。"""

    model_config = ConfigDict(extra="ignore")

    enabled: bool = False
    channels: list[str] = Field(default_factory=list, max_length=50)
    cancel_downloading: bool = False
    inflight_enabled: bool = True
    pack_dedup_enabled: bool = True
    prefer_2160p: bool = True
    pack_policy: Literal["partial", "exclude"] = "partial"
    identity_policy: Literal["defer", "allow"] = "defer"
    attributes: list[str] = Field(default_factory=lambda: ["resolution", "effects", "codec", "source", "fps"])
    priority_groups: dict[str, str] = Field(default_factory=dict, max_length=100)
    # 规则组级仲裁：严格模式逐级升级；并行模式允许同集不同档位同时保留。
    priority_modes: dict[str, Literal["strict_upgrade", "parallel_tiers"]] = Field(
        default_factory=dict, max_length=100
    )
    size_tolerance_pct: float = Field(5, ge=0, le=20)
    unknown_policy: Literal["exclude", "allow"] = "exclude"
    identity_aliases: dict[str, int] = Field(default_factory=dict)
    movie_identity_aliases: dict[str, int] = Field(default_factory=dict)

    @field_validator("priority_groups", mode="before")
    @classmethod
    def validate_priority_groups(cls, value):
        if value in (None, ""):
            return {}
        if not isinstance(value, dict) or len(value) > 100:
            raise ValueError("优先级规则组配置无效")
        result = {}
        for key, name in value.items():
            if (not isinstance(key, str) or len(key) > 160
                    or not isinstance(name, str) or not name.strip() or len(name.strip()) > 100):
                raise ValueError("优先级规则组配置无效")
            selected_name = name.strip()
            result[selected_name] = selected_name
        return result

    @field_validator("priority_modes", mode="before")
    @classmethod
    def validate_priority_modes(cls, value):
        if value in (None, ""):
            return {}
        if not isinstance(value, dict) or len(value) > 100:
            raise ValueError("优先级仲裁模式配置无效")
        result = {}
        for key, mode in value.items():
            if not isinstance(key, str) or not key.strip():
                raise ValueError("优先级仲裁模式配置无效")
            if mode not in {"strict_upgrade", "parallel_tiers"}:
                raise ValueError("优先级仲裁模式只能是 strict_upgrade 或 parallel_tiers")
            result[key.strip()] = mode
        return result

    @field_validator("identity_aliases", "movie_identity_aliases", mode="before")
    @classmethod
    def validate_identity_aliases(cls, value):
        if value is None or value == "":
            return {}
        if isinstance(value, str):
            pairs = []
            for line in value.splitlines():
                if not line.strip():
                    continue
                match = re.fullmatch(r"\s*(.+?)\s*[=＝]\s*(\d+)\s*", line)
                if not match:
                    raise ValueError("身份绑定格式为：名称、TMDB 旧 ID 或 DOUBAN:豆瓣ID = 规范 TMDB ID，每行一项")
                pairs.append((match.group(1), match.group(2)))
        elif isinstance(value, dict):
            pairs = list(value.items())
        else:
            raise ValueError("身份绑定必须是文本或名称到 TMDB ID 的字典")
        if len(pairs) > 200:
            raise ValueError("最多可配置200条媒体身份绑定")
        result, normalized = {}, {}
        id_aliases = {}
        for raw_name, raw_id in pairs:
            if not isinstance(raw_name, str):
                raise ValueError("身份绑定名称必须是文本")
            name = str(raw_name).strip()
            key = normalize_title(name)
            if (not key or len(name) > 200 or isinstance(raw_id, bool)
                    or not re.fullmatch(r"[1-9]\d*", str(raw_id))):
                raise ValueError("身份绑定格式无效：名称或 TMDB ID 无效")
            tmdb_id = int(raw_id)
            if tmdb_id >= 2**53:
                raise ValueError("TMDB ID 超出有效范围")
            if key in normalized and normalized[key] != tmdb_id:
                raise ValueError("同一个身份绑定不能指向不同 TMDB ID")
            normalized[key] = tmdb_id
            result[name] = tmdb_id
            id_match = re.fullmatch(r"(?i)(TMDB|DOUBAN)\s*[:#]?\s*([1-9]\d*)", name)
            if id_match:
                source, raw_source_id = id_match.groups()
                source_id = int(raw_source_id)
                if (len(raw_source_id) > 32 or source == "TMDB"
                        and (source_id >= 2**53 or source_id == tmdb_id)):
                    raise ValueError("媒体身份映射的来源或目标 ID 无效")
                if source == "TMDB":
                    id_aliases[source_id] = tmdb_id
        for source_id in id_aliases:
            visited = set()
            current = source_id
            while current in id_aliases:
                if current in visited:
                    raise ValueError("TMDB 身份映射不能形成循环")
                visited.add(current)
                current = id_aliases[current]
        return result

    @field_validator("channels", mode="before")
    @classmethod
    def normalize_channels(cls, value):
        if isinstance(value, str):
            value = re.split(r"[,\n\r]+", value)
        if value is None:
            return []
        if not isinstance(value, (list, tuple)):
            raise ValueError("频道列表必须是文本或列表")
        channels = []
        for channel in value:
            cleaned = re.sub(r"^https?://(?:www\.)?(?:t\.me|telegram\.me)/", "", str(channel or "").strip(), flags=re.I)
            cleaned = cleaned.strip().strip("/")
            if not cleaned:
                continue
            if cleaned.startswith("+"):
                raise ValueError("仅支持公开频道用户名或当前账号有权限访问的频道 ID")
            normalized = cleaned if cleaned.startswith("-") or cleaned.startswith("@") else f"@{cleaned}"
            if not re.fullmatch(r"(?:@[A-Za-z][A-Za-z0-9_]{3,31}|-[1-9]\d{1,18})", normalized):
                raise ValueError("请输入有效频道用户名、频道链接或负数频道 ID，不支持邀请链接和消息链接")
            channels.append(normalized.lower())
        if len(set(channels)) > 50:
            raise ValueError("最多可监听 50 个频道")
        return list(dict.fromkeys(channels))

    @field_validator("attributes")
    @classmethod
    def validate_attributes(cls, value):
        unknown = set(value) - CHANNEL_DEDUP_ATTRIBUTES
        if unknown:
            raise ValueError("存在不支持的规格项")
        return list(dict.fromkeys(value))

    @model_validator(mode="after")
    def validate_enabled_channels(self):
        if self.enabled and not self.channels:
            raise ValueError("开启频道监听时请至少添加一个频道")
        return self


class ResourceLedgerDeletePayload(BaseModel):
    key: str = Field(..., min_length=64, max_length=64, pattern=r"^[0-9a-f]+$")


class SharedReleaseConfirmPayload(BaseModel):
    request_id: str = Field(..., min_length=32, max_length=32, pattern=r"^[0-9a-f]{32}$")


class DoubanIdentityResolvePayload(BaseModel):
    douban_id: str = Field(..., min_length=1, max_length=32, pattern=r"^\d+$")
    media_type: Literal["movie", "tv"] = "tv"
    media_title: str = Field("", max_length=120)


class ResourcePendingApprovalPayload(BaseModel):
    model_config = ConfigDict(extra="ignore")

    key: str = Field(..., min_length=64, max_length=64, pattern=r"^[0-9a-f]+$")
    tmdb_id: Optional[int] = Field(None, gt=0, lt=2**53)
    media_source: Literal["themoviedb", "douban"] = "themoviedb"
    media_id: Optional[str] = Field(None, min_length=1, max_length=32, pattern=r"^\d+$")
    media_title: str = Field(..., min_length=1, max_length=120)
    media_type: Literal["movie", "tv"] = "tv"
    season: Optional[int] = Field(None, ge=0, le=999)
    episodes: list[int] = Field(default_factory=list, max_length=500)
    specs: dict[str, Any] = Field(default_factory=dict)
    confirmed: bool = False

    @model_validator(mode="after")
    def validate_media_identity(self):
        if self.media_id is None and self.tmdb_id is None:
            raise ValueError("请提供 TMDB 或豆瓣媒体 ID")
        if self.media_source == "themoviedb":
            value = self.media_id or str(self.tmdb_id or "")
            if not value.isdecimal() or not 0 < int(value) < 2**53:
                raise ValueError("TMDB ID 无效")
            self.media_id = value
            self.tmdb_id = int(value)
        elif not self.media_id:
            raise ValueError("豆瓣 ID 无效")
        return self

    @field_validator("media_title")
    @classmethod
    def validate_media_title(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("媒体名称不能为空")
        return cleaned

    @field_validator("episodes")
    @classmethod
    def validate_episodes(cls, value: list[int]) -> list[int]:
        if any(number < 1 or number > 9999 for number in value):
            raise ValueError("集号必须在 1 至 9999 之间")
        return sorted(set(value))
