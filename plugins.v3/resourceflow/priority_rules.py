"""MoviePilot priority-rule discovery and evaluation for ResourceFlow."""

from __future__ import annotations

from copy import deepcopy
from hashlib import sha256
import json
import re
from typing import Any

from app.application.rules import RuleHelper
from app.application.classification.reference import classification_category_resolver_snapshot
from app.modules.filter import FilterModule
from app.domain.context import MediaInfo, TorrentInfo
from app.schemas.types import MediaType

_CNSUB_BROKEN_SEPARATOR = r"([\s,.-\[])(chs|cht)(|[\s,.-\]])"
_CNSUB_FIXED_SEPARATOR = r"([\s,.\-\[])(chs|cht)(|[\s,.\-\]])"
_EXPLICIT_FPS = re.compile(
    r"(?<!\d)\d{2,3}(?:\.\d+)?\s*FPS\b|\bFPS\s*\d{2,3}(?:\.\d+)?",
    re.IGNORECASE,
)
_HIGH_FRAME_RATE = re.compile(r"\bHFR\b|HIGH[\s._-]*FRAME[\s._-]*RATE|高帧率", re.IGNORECASE)
_QUALITY_FIELD_MARKERS = {
    "fps": re.compile(r"(?<!\d)\d{2,3}(?:\.\d+)?\s*FPS\b|\bFPS\s*\d{2,3}(?:\.\d+)?|\d{2,3}\s*帧(?:/秒)?", re.I),
    "resolution": re.compile(r"(?<![A-Z0-9])(?:4320|2160|1440|1080|720)[PI]?(?![A-Z0-9])|(?<![A-Z0-9])(?:8K|4K|UHD)(?![A-Z0-9])", re.I),
    "effects": re.compile(r"(?<![A-Z0-9])(?:HDR(?:10(?:\+)?|VIVID)?|DV|DOVI|DOLBY[ ._-]*VISION|HLG|SDR)(?![A-Z0-9])|杜比视界", re.I),
    "codec": re.compile(r"(?<![A-Z0-9])(?:H[ ._-]?26[45]|X26[45]|HEVC|AVC|AV1|VP9)(?![A-Z0-9])", re.I),
    "source": re.compile(r"(?<![A-Z0-9])(?:WEB[ ._-]?(?:DL|RIP)|BLU[ ._-]?RAY|HDTV|REMUX|BDMV|DVD)(?![A-Z0-9])", re.I),
    "subtitles": re.compile(r"(?<![A-Z0-9])(?:CHS|CHT|中字|中文字幕|简体|繁体|简繁|SUB(?:TITLE)?S?)(?![A-Z0-9])", re.I),
    "audio": re.compile(r"(?<![A-Z0-9])(?:ATMOS|DTS(?:-?HD)?|TRUEHD|FLAC|ALAC|APE|WAV|PCM|AAC|DDP?)(?![A-Z0-9])|无损音频|全景声", re.I),
    "3d": re.compile(r"(?<![A-Z0-9])3D(?![A-Z0-9])", re.I),
}
_QUALITY_TOKEN_MARKERS = {
    "fps": ("FPS", "帧率", "帧频"),
    "resolution": ("4K", "8K", "2160", "1080", "720", "分辨率", "UHD"),
    "effects": ("HDR", "DOLBY", "DV", "DOVI", "SDR", "HLG", "杜比"),
    "codec": ("H264", "H265", "HEVC", "AVC", "AV1", "VP9", "编码"),
    "source": ("WEB", "BLU", "BLURAY", "REMUX", "HDTV", "BDMV", "DVD", "来源"),
    "subtitles": ("CNSUB", "SPECSUB", "字幕", "CHS", "CHT"),
    "audio": ("ATMOS", "AUDIO", "HIRES", "LOSSLESS", "FLAC", "ALAC", "APE", "WAV", "音频", "配音"),
    "3d": ("3D",),
}


def needs_detail_frame_rate(selected_groups: dict[str, str], title: str, description: str = "") -> bool:
    """Only inspect detail pages for ambiguous HFR candidates when priority filtering is active."""
    if not isinstance(selected_groups, dict) or not selected_groups:
        return False
    evidence = f"{title or ''} {description or ''}"
    return bool(_HIGH_FRAME_RATE.search(evidence) and not _EXPLICIT_FPS.search(evidence))


def media_region(media) -> str:
    """Use one region per file, preserving the source order of co-productions."""
    for field in ("origin_country", "production_countries"):
        values = getattr(media, field, None)
        for value in values if isinstance(values, (list, tuple)) else (values,):
            if isinstance(value, dict):
                value = value.get("iso_3166_1")
            elif not isinstance(value, str):
                value = getattr(value, "iso_3166_1", None)
            if isinstance(value, str) and re.fullmatch("[a-zA-Z]{2}", value.strip()):
                code = value.strip().upper()
                if code not in {"XX", "ZZ"}:
                    return code
    return "UNKNOWN"


def _uses_region(groups, module):
    return any(
        "RF_REGION_" in str((module.rule_set.get(token) or {}).get(key, "")).upper()
        for group in groups
        for token in re.findall(r"[A-Za-z0-9]+", group.rule_string or "")
        for key in ("include", "exclude")
    )


def priority_detail_fields(selected_groups: dict[str, str], *, groups=None, rule_set=None) -> list[str]:
    """Find quality fields referenced by selected MP rule groups for detail-page fallback."""
    if not isinstance(selected_groups, dict) or not selected_groups:
        return []
    if groups is None or rule_set is None:
        module = FilterModule()
        _init_filter_module(module)
        groups = RuleHelper.get_rule_groups()
        rule_set = getattr(module, "rule_set", {}) or {}
    names = set(selected_groups.values())
    result = set()
    for group in groups or []:
        if str(getattr(group, "name", "") or "") not in names:
            continue
        rule_string = str(getattr(group, "rule_string", "") or "")
        token_ids = re.findall(r"[A-Za-z][A-Za-z0-9]*|[0-9]+[A-Za-z][A-Za-z0-9]*", rule_string)
        for token in token_ids:
            definition = rule_set.get(token) or {}
            if not definition.get("include"):
                continue
            token_upper = token.upper()
            includes = definition["include"]
            patterns = [includes] if isinstance(includes, str) else includes
            blob = " ".join(str(item) for item in patterns if "RF_REGION_" not in str(item).upper()).upper()
            if not blob:
                continue
            matched = "fps" if token_upper.endswith("FPS") else next(
                (field for field, markers in _QUALITY_TOKEN_MARKERS.items()
                 if token_upper in markers or any(
                     marker in blob if re.search(r"[^A-Z0-9]", marker)
                     else re.search(rf"(?<![A-Z0-9]){re.escape(marker)}(?![A-Z0-9])", blob)
                     for marker in markers
                 )),
                None,
            )
            result.add(matched or "custom")
    return sorted(result)


def needs_detail_quality_evidence(fields: list[str], evidence: str) -> bool:
    """Request a detail page only when a selected quality field is absent in current evidence."""
    if not fields:
        return False
    text = evidence or ""
    return any(
        field == "custom" or
        field in _QUALITY_FIELD_MARKERS and not _QUALITY_FIELD_MARKERS[field].search(text)
        for field in fields
    )


def parse_detail_quality_evidence(html: str) -> str:
    """Extract bounded visible text around a MediaInfo section, avoiding the rest of the page."""
    from bs4 import BeautifulSoup

    soup = BeautifulSoup((html or "")[:1_000_000], "html.parser")
    for tag in soup.select("script, style, noscript"):
        tag.decompose()
    label = re.compile(r"media\s*info|媒体信息|媒體資訊|媒体参数", re.IGNORECASE)
    candidates = []
    for node in soup.find_all(string=label):
        parent = node.parent
        for _ in range(5):
            if not parent:
                break
            text = parent.get_text("\n", strip=True)
            has_quality_marker = any(
                marker.search(text) for marker in _QUALITY_FIELD_MARKERS.values()
            )
            if len(text) >= 80 or len(text) >= 30 and has_quality_marker:
                candidates.append(text)
                if len(text) >= 500:
                    break
            parent = parent.parent
    if not candidates:
        return ""
    # Prefer the smallest complete ancestor to avoid pulling in page navigation/comments.
    complete = [item for item in candidates if len(item) >= 250]
    return min(complete or candidates, key=len)[:5000]


def selected_detail_quality_evidence(detail_text: str, fields: list[str]) -> str:
    """Keep only explicitly labeled MediaInfo values for selected quality fields."""
    selected = {str(field).strip().lower() for field in fields or []}
    aliases = {
        "fps": ("frame rate", "framerate", "帧率", "幀率", "帧频", "幀頻"),
        "resolution": ("resolution", "解析度", "分辨率"),
        "effects": (
            "hdr format", "dolby vision", "hdr vivid", "color primaries",
            "transfer characteristics", "dynamic range", "特效", "动态范围", "動態範圍",
        ),
        "codec": ("video codec", "video format", "视频编码", "視訊編碼"),
        "source": ("source", "来源", "來源"),
        "subtitles": ("subtitle", "subtitles", "字幕"),
        "audio": ("audio codec", "audio format", "音频格式", "音訊格式", "音轨", "音軌"),
        "3d": ("3d format", "3d", "立体", "立體"),
    }
    accepted = {
        re.sub(r"[\W_]+", "", alias.casefold()): field
        for field, values in aliases.items() if field in selected
        for alias in values
    }
    if not accepted or not detail_text:
        return ""

    def normalize_label(value: str) -> str:
        return re.sub(r"[\W_]+", "", value.casefold())

    lines = []
    in_video_section = False
    raw_lines = [line.strip() for line in re.split(r"[\r\n;；]+", detail_text) if line.strip()]
    index = 0
    while index < len(raw_lines):
        line = raw_lines[index]
        index += 1
        if not line:
            continue
        padded = re.match(r"^([A-Za-z][A-Za-z .]*?)\.+\s*[:：]\s*(.*)$", line)
        if padded:
            line = f"{re.sub(r'[.\\s]+', ' ', padded[1]).strip()}: {padded[2]}"
        match = re.match(r"^\s*([^:：]{1,80})\s*[:：]\s*(.*?)\s*$", line)
        if not match:
            section = re.sub(r"\s+", " ", line).strip().casefold()
            if section in {"video", "video track", "video stream", "视频", "视频轨道", "視訊", "視訊軌道"}:
                in_video_section = True
            elif section in {"audio", "audio track", "audio stream", "字幕", "text", "general", "概要", "常规"}:
                in_video_section = False
            normalized = normalize_label(line.rstrip(":："))
            field = accepted.get(normalized)
            if field and index < len(raw_lines):
                value = raw_lines[index].strip()
                if value and normalize_label(value) not in accepted:
                    lines.append(f"{field}: {value[:180]}")
                    index += 1
            continue
        label = normalize_label(match[1])
        value = match[2].strip()
        if not value:
            continue
        field = accepted.get(label)
        # Generic Format/Codec ID labels are only trustworthy inside a video section.
        if not field and in_video_section and label in {"format", "codecid", "codec"}:
            field = "codec" if "codec" in selected else None
        if field and value:
            lines.append(f"{field}: {value[:180]}")
    return "\n".join(dict.fromkeys(lines))[:1600]


def strip_mediainfo_from_description(description: str) -> str:
    """Remove embedded MediaInfo panels so arbitrary technical metadata is not rule evidence."""
    text = str(description or "")
    if not text:
        return ""

    if "<" in text and ">" in text:
        try:
            from bs4 import BeautifulSoup

            soup = BeautifulSoup(text, "html.parser")
            markers = re.compile(r"^\s*media\s*info(?:\s*/\s*bd\s*info)?\s*$", re.I)
            for node in list(soup.find_all(string=markers)):
                parent = node.parent
                for _ in range(6):
                    if not parent:
                        break
                    panel_text = parent.get_text("\n", strip=True)
                    if any(marker.search(panel_text) for marker in _QUALITY_FIELD_MARKERS.values()):
                        parent.decompose()
                        break
                    parent = parent.parent
            text = str(soup)
        except Exception:
            pass

    # Plain-text MediaInfo blocks are commonly appended after the synopsis. Strip from
    # the heading to the end because the block has no reliable closing delimiter.
    heading = re.search(
        r"(?im)^\s*(?:站点详情页\s*)?media\s*info(?:\s*/\s*bd\s*info)?\s*[:：]?\s*$",
        text,
    )
    if heading:
        text = text[:heading.start()]
    return text[:8000].strip()


def parse_detail_frame_rate(html: str) -> int | float | None:
    """Extract an explicit, plausible FPS value from rendered torrent detail-page text."""
    from bs4 import BeautifulSoup

    text = BeautifulSoup(html or "", "html.parser").get_text(" ", strip=True)
    match = re.search(
        r"(?:帧率|帧频)\s*[:：]?\s*(\d{2,3}(?:\.\d+)?)"
        r"|(?<![\d.])(\d{2,3}(?:\.\d+)?)\s*(?:FPS\b|帧(?:/秒)?)",
        text,
        re.IGNORECASE,
    )
    if not match:
        return None
    try:
        value = float(match.group(1) or match.group(2))
    except (TypeError, ValueError):
        return None
    if not 10 <= value <= 240:
        return None
    return int(value) if value.is_integer() else value


def _dump(value: Any) -> dict:
    if hasattr(value, "model_dump"):
        return value.model_dump()
    return vars(value)


def _init_filter_module(module: FilterModule) -> None:
    """Initialize MoviePilot's filter and correct its built-in CNSUB separator range."""
    module.init_module()
    rule = (getattr(module, "rule_set", {}) or {}).get("CNSUB")
    builtin = getattr(FilterModule, "builtin_rule_set", {}).get("CNSUB", {})
    if not rule or rule != builtin:
        return
    includes = rule.get("include") or []
    rule["include"] = [
        item.replace(_CNSUB_BROKEN_SEPARATOR, _CNSUB_FIXED_SEPARATOR)
        for item in includes
    ]


def groups_payload() -> list[dict]:
    """Return user-defined MoviePilot priority groups for the settings UI."""
    result = []
    for group in RuleHelper.get_rule_groups():
        data = _dump(group)
        if not data.get("name") or not data.get("rule_string"):
            continue
        result.append({
            "name": str(data["name"]),
            "media_type": str(data.get("media_type") or ""),
            "category": str(data.get("category") or ""),
        })
    return result


def group_key(media_type: str, category: str) -> str:
    return f"{media_type.strip()}|{category.strip()}"


def rule_fingerprint(group, filter_module: FilterModule) -> str:
    """Fingerprint the selected group and the rule definitions it currently uses."""
    data = _dump(group)
    rule_set = getattr(filter_module, "rule_set", {}) or {}
    token_ids = set()
    import re

    for token in re.findall(r"[A-Za-z][A-Za-z0-9]*|[0-9]+[A-Za-z][A-Za-z0-9]*",
                            str(data.get("rule_string") or "")):
        if token in rule_set:
            token_ids.add(token)
    snapshot = {
        "group": {
            key: data.get(key)
            for key in ("name", "media_type", "category", "rule_string")
        },
        "rules": {key: rule_set[key] for key in sorted(token_ids)},
    }
    raw = json.dumps(snapshot, ensure_ascii=True, sort_keys=True, separators=(",", ":"))
    return sha256(raw.encode("utf-8")).hexdigest()


def _named_group_fingerprint(groups, filter_module: FilterModule) -> str:
    fingerprints = sorted({
        rule_fingerprint(group, filter_module)
        for group in groups
    })
    if len(fingerprints) == 1:
        return fingerprints[0]
    raw = json.dumps(fingerprints, ensure_ascii=True, separators=(",", ":"))
    return sha256(raw.encode("utf-8")).hexdigest()


def selected_fingerprints(selected_groups: dict[str, str]) -> dict[str, str]:
    """Fingerprint every explicitly selected group by its stable display name."""
    if not selected_groups:
        return {}
    filter_module = FilterModule()
    _init_filter_module(filter_module)
    groups = RuleHelper.get_rule_groups()
    result = {}
    for name in set(selected_groups.values()):
        matches = [group for group in groups if getattr(group, "name", None) == name]
        if not matches:
            raise ValueError(f"MoviePilot 优先级规则组不存在：{name}")
        result[name] = _named_group_fingerprint(matches, filter_module)
    return result


class _SnapshotRuleHelper(RuleHelper):
    def __init__(self, groups):
        self.groups = groups

    def get_rule_groups(self):
        return self.groups


class PriorityRuleSnapshot:
    """Keep MP's evaluator and applicability checks on the same immutable definitions."""

    def __init__(self, selected_groups):
        from app.application.rules import describe_rule_string_error

        module = FilterModule()
        _init_filter_module(module)
        configured = RuleHelper.get_rule_groups()
        groups = []
        self.fingerprints = {}
        for name in sorted(set(selected_groups.values())):
            matches = [group for group in configured if group.name == name]
            if not matches:
                raise ValueError(f"MoviePilot 优先级规则组不存在：「{name}」")
            copied_matches = [deepcopy(group) for group in matches]
            for group in copied_matches:
                issue = describe_rule_string_error(group.rule_string or "", list(module.rule_set))
                if issue:
                    raise ValueError(f"MoviePilot 优先级规则组「{name}」无效：{issue}")
            groups.extend(copied_matches)
            self.fingerprints[name] = _named_group_fingerprint(copied_matches, module)
        module.rulehelper = _SnapshotRuleHelper(groups)
        self.module = module
        self.groups = groups
        self.detail_fields = priority_detail_fields(
            selected_groups, groups=groups, rule_set=module.rule_set,
        )
        self.cache = {
            name: (_uses_region([g for g in groups if g.name == name], module), module, fingerprint)
            for name, fingerprint in self.fingerprints.items()
        }


def evaluate(
    *,
    selected_groups: dict[str, str],
    media,
    torrent_fields: dict[str, Any],
    group_cache: dict | None = None,
    preclassified: bool = False,
    rule_snapshot: PriorityRuleSnapshot | None = None,
    region: str | None = None,
) -> dict | None:
    """Use MoviePilot's own filter engine and return its selected P-level and fingerprint."""
    if not isinstance(selected_groups, dict) or not selected_groups:
        return None

    active_group = ""
    try:
        # `description` can contain a whole PT-page MediaInfo panel. It is not a
        # general-purpose keyword field: only explicitly selected quality evidence,
        # appended by the caller, should be allowed to match from that panel.
        torrent_fields = dict(torrent_fields or {})
        torrent_fields["description"] = strip_mediainfo_from_description(
            torrent_fields.get("description") or ""
        )
        from app.sdk.classification import classify_media

        classified_media = media if preclassified else classify_media(media)
        media_type = str(getattr(getattr(classified_media, "type", None), "value",
                                 getattr(classified_media, "type", "")) or "")
        try:
            category_result = classification_category_resolver_snapshot().resolve_media(classified_media)
            category = (
                "/".join(category_result.path or [])
                if category_result.state in {"resolved", "legacy"} else ""
            )
        except Exception:
            category = ""
        if not category:
            category = str(getattr(classified_media, "category", "") or "")
        media_kind = {"电视剧": "tv", "tv": "tv", "电影": "movie", "movie": "movie"}.get(media_type.lower())
        selected_names = sorted(set(selected_groups.values()))
        if not selected_names:
            return None

        cache = rule_snapshot.cache if rule_snapshot else (group_cache if group_cache is not None else {})
        filter_module_for_lookup = rule_snapshot.module if rule_snapshot else FilterModule()
        if not rule_snapshot:
            _init_filter_module(filter_module_for_lookup)
        configured_groups = rule_snapshot.groups if rule_snapshot else RuleHelper.get_rule_groups()
        groups_by_name = {
            name: [group for group in configured_groups if getattr(group, "name", None) == name]
            for name in selected_names
        }
        applicable = filter_module_for_lookup.rulehelper.get_rule_group_by_media(
            media=classified_media, group_names=selected_names,
        )
        applicable_names = {
            str(getattr(group, "name", "") or "") for group in (applicable or [])
        }
        evaluations = []
        for selected_name in selected_names:
            if selected_name not in applicable_names:
                continue
            active_group = selected_name
            if selected_name in cache:
                uses_region, filter_module, fingerprint = cache[selected_name]
            else:
                filter_module = FilterModule()
                filter_module.init_module()
                fingerprint = _named_group_fingerprint(groups_by_name[selected_name], filter_module)
                uses_region = _uses_region(groups_by_name[selected_name], filter_module)
                cache[selected_name] = (uses_region, filter_module, fingerprint)
            fields = torrent_fields
            if uses_region:
                labels = [label for label in torrent_fields.get("labels") or []
                          if "RF_REGION_" not in str(label).upper()]
                labels.append(f"RF_REGION_{region or media_region(media)}")
                fields = {**torrent_fields, "labels": labels}
            torrent = TorrentInfo(**fields)
            matched = filter_module.filter_torrents([selected_name], [torrent], classified_media)
            if not matched:
                continue
            raw_order = getattr(matched[0], "pri_order", None)
            if type(raw_order) is int and 1 <= raw_order <= 100:
                evaluations.append((raw_order, selected_name, fingerprint))
        if not evaluations and not applicable_names:
            return {
                "matched": False,
                "group": "",
                "fingerprint": "",
                "media_type": media_kind,
                "category": category,
                "reason": "已选 MoviePilot 优先级规则组均不适用于当前媒体类型/类别",
            }
        if not evaluations:
            return {
                "matched": False,
                "group": "",
                "fingerprint": "",
                "media_type": media_kind,
                "category": category,
                "reason": "未命中适用于该媒体类型/类别的已选 MoviePilot 优先级规则",
            }
        # MoviePilot uses 100 for P1, 99 for P2, etc.; higher values are better.
        raw_order, selected_name, fingerprint = max(evaluations, key=lambda item: (item[0], item[1]))
        return {
            "matched": True,
            "group": selected_name,
            "fingerprint": fingerprint,
            "media_type": media_kind,
            "category": category,
            "order": raw_order,
            "priority": 101 - raw_order,
        }
    except Exception as error:
        detail = str(error).strip()
        suffix = f"：{detail[:180]}" if detail else ""
        group_detail = f"规则组「{active_group}」评估失败" if active_group else "规则组准备阶段失败"
        return {
            "matched": False,
            "evaluation_error": True,
            "group": "",
            "fingerprint": "",
            "reason": (
                f"MoviePilot 优先级规则评估失败：{group_detail} "
                f"（{type(error).__name__}{suffix}）；P档未确定"
            ),
        }


def evaluate_context(*, selected_groups, media_context, torrent_fields, group_cache=None, rule_snapshot=None):
    """Evaluate a bounded RPC snapshot using the coordinator's active MP classification."""
    if not isinstance(media_context, dict):
        return {"matched": False, "reason": "缺少媒体分类上下文"}
    allowed = {
        "type", "title", "en_title", "year", "tmdb_id", "media_id", "media_source",
        "category", "library_category", "metadata_category", "canonical_category",
    }
    region = media_context.get("region", "UNKNOWN")
    if not isinstance(region, str) or not re.fullmatch(r"[A-Z]{2}|UNKNOWN", region):
        return {"matched": False, "reason": "媒体地区代码无效"}
    values = {key: value for key, value in media_context.items() if key in allowed}
    canonical_category = values.pop("canonical_category", None)
    if canonical_category is not None:
        if not isinstance(canonical_category, str) or len(canonical_category) > 300:
            return {"matched": False, "reason": "规范媒体类别无效"}
        values["category"] = canonical_category
        values["library_category"] = canonical_category
    raw_type = values.get("type")
    if isinstance(raw_type, str):
        aliases = {"tv": MediaType.TV.value, "movie": MediaType.MOVIE.value}
        try:
            values["type"] = MediaType(aliases.get(raw_type.lower(), raw_type))
        except ValueError:
            return {"matched": False, "reason": f"媒体类型无效：{raw_type}"}
    try:
        media = MediaInfo(**values)
    except Exception as error:
        return {"matched": False, "reason": f"媒体分类上下文无效（{type(error).__name__}）"}
    return evaluate(
        selected_groups=selected_groups,
        media=media,
        torrent_fields=torrent_fields,
        group_cache=group_cache,
        preclassified=bool(canonical_category),
        region=region,
        rule_snapshot=rule_snapshot,
    )


def is_upgrade(candidate: dict, previous: dict) -> bool:
    """A candidate is an upgrade only when it matches the same rule revision and ranks higher."""
    return bool(
        candidate.get("matched")
        and previous.get("priority_group") == candidate.get("group")
        and previous.get("priority_fingerprint") == candidate.get("fingerprint")
        and type(candidate.get("order")) is int
        and type(previous.get("priority_order")) is int
        and candidate["order"] > previous["priority_order"]
    )
