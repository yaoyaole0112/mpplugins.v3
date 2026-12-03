"""MoviePilot priority-rule discovery and evaluation for ResourceFlow."""

from __future__ import annotations

from hashlib import sha256
import json
from typing import Any

from app.application.rules import RuleHelper
from app.modules.filter import FilterModule
from app.schemas import MediaInfo, TorrentInfo


def _dump(value: Any) -> dict:
    if hasattr(value, "model_dump"):
        return value.model_dump()
    return vars(value)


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


def selected_fingerprints(selected_groups: dict[str, str]) -> dict[str, str]:
    """Fingerprint every explicitly selected group for shared-policy compatibility."""
    if not selected_groups:
        return {}
    filter_module = FilterModule()
    filter_module.init_module()
    groups = RuleHelper.get_rule_groups()
    result = {}
    for scope, name in selected_groups.items():
        matches = [group for group in groups if getattr(group, "name", None) == name]
        if len(matches) != 1:
            raise ValueError(f"MoviePilot 优先级规则组不存在或名称重复：{name}")
        group = matches[0]
        group_scope = group_key(
            str(getattr(group, "media_type", None) or ""),
            str(getattr(group, "category", None) or ""),
        )
        if group_scope != scope:
            raise ValueError(f"MoviePilot 优先级规则组媒体类别已变化：{name}")
        result[scope] = rule_fingerprint(group, filter_module)
    return result


def evaluate(
    *,
    selected_groups: dict[str, str],
    media,
    torrent_fields: dict[str, Any],
    group_cache: dict | None = None,
) -> dict | None:
    """Use MoviePilot's own filter engine and return its selected P-level and fingerprint."""
    if not isinstance(selected_groups, dict) or not selected_groups:
        return None

    try:
        from app.sdk.classification import classify_media

        classified_media = classify_media(media)
        media_type = str(getattr(getattr(classified_media, "type", None), "value",
                                 getattr(classified_media, "type", "")) or "")
        category = str(getattr(classified_media, "category", "") or "")
        media_kind = {"电视剧": "tv", "tv": "tv", "电影": "movie", "movie": "movie"}.get(media_type.lower())
        selected_name = (
            selected_groups.get(group_key(media_type, category))
            or selected_groups.get(group_key(media_type, ""))
            or selected_groups.get(group_key("", ""))
        )
        if not selected_name:
            return None

        cache = group_cache if group_cache is not None else {}
        if selected_name in cache:
            group, filter_module, fingerprint = cache[selected_name]
        else:
            groups = [
                group for group in RuleHelper.get_rule_groups()
                if getattr(group, "name", None) == selected_name
            ]
            group = groups[0] if len(groups) == 1 else None
            if not group:
                return None
            filter_module = FilterModule()
            filter_module.init_module()
            # An explicitly selected group must actually apply to this media.
            applicable = filter_module.rulehelper.get_rule_group_by_media(
                media=classified_media, group_names=[selected_name],
            )
            if not applicable:
                return None
            fingerprint = rule_fingerprint(group, filter_module)
            cache[selected_name] = (group, filter_module, fingerprint)

        torrent = TorrentInfo(**torrent_fields)
        matched = filter_module.filter_torrents([selected_name], [torrent], classified_media)
        if not matched:
            return {
                "matched": False,
                "group": selected_name,
                "fingerprint": fingerprint,
                "media_type": media_kind,
                "category": category,
                "reason": "未命中所选 MoviePilot 优先级规则组",
            }
        # MoviePilot uses 100 for P1, 99 for P2, etc.; higher values are better.
        raw_order = getattr(matched[0], "pri_order", None)
        if type(raw_order) is not int or not 1 <= raw_order <= 100:
            return {
                "matched": False,
                "group": selected_name,
                "fingerprint": fingerprint,
                "media_type": media_kind,
                "category": category,
                "reason": "MoviePilot 未返回有效优先级",
            }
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
        return {
            "matched": False,
            "group": "",
            "fingerprint": "",
            "reason": f"MoviePilot 优先级规则评估失败（{type(error).__name__}）",
        }


def evaluate_context(*, selected_groups, media_context, torrent_fields, group_cache=None):
    """Evaluate a bounded RPC snapshot using the coordinator's active MP classification."""
    if not isinstance(media_context, dict):
        return {"matched": False, "reason": "缺少媒体分类上下文"}
    allowed = {
        "type", "title", "en_title", "year", "tmdb_id", "media_id", "media_source",
        "category", "library_category", "metadata_category",
    }
    values = {key: value for key, value in media_context.items() if key in allowed}
    try:
        media = MediaInfo(**values)
    except Exception as error:
        return {"matched": False, "reason": f"媒体分类上下文无效（{type(error).__name__}）"}
    return evaluate(
        selected_groups=selected_groups,
        media=media,
        torrent_fields=torrent_fields,
        group_cache=group_cache,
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
