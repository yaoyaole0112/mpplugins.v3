"""MoviePilot priority-rule discovery and evaluation for ResourceFlow."""

from __future__ import annotations

from hashlib import sha256
import json
import re
from typing import Any

from app.application.rules import RuleHelper, RuleParser
from app.application.classification.reference import classification_category_resolver_snapshot
from app.modules.filter import FilterModule
from app.domain.context import MediaInfo, TorrentInfo
from app.schemas.types import MediaType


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
    """Fingerprint every explicitly selected group by its stable display name."""
    if not selected_groups:
        return {}
    filter_module = FilterModule()
    filter_module.init_module()
    groups = RuleHelper.get_rule_groups()
    result = {}
    for name in set(selected_groups.values()):
        matches = [group for group in groups if getattr(group, "name", None) == name]
        if len(matches) != 1:
            raise ValueError(f"MoviePilot 优先级规则组不存在或名称重复：{name}")
        result[name] = rule_fingerprint(matches[0], filter_module)
    return result


_RULE_LABELS = {
    "4K": "4K/2160p",
    "CNSUB": "中文字幕",
    "HDR": "HDR",
    "DV": "杜比视界",
    "BLU": "蓝光",
}


def _rule_names(filter_module: FilterModule) -> dict[str, str]:
    names = {key: str(value.get("name") or "") for key, value in filter_module.rule_set.items()}
    try:
        for rule in RuleHelper().get_custom_rules():
            if getattr(rule, "id", None):
                names[str(rule.id)] = str(getattr(rule, "name", "") or names.get(str(rule.id), ""))
    except Exception:
        pass
    return names


def _as_rule_tree(value):
    if isinstance(value, (list, tuple)) or hasattr(value, "as_list"):
        items = value.as_list() if hasattr(value, "as_list") else value
        return [_as_rule_tree(item) for item in items]
    return value


def _failed_rule_detail(rule_id: str, torrent: TorrentInfo, media, filter_module: FilterModule, names: dict) -> str:
    label = names.get(rule_id) or _RULE_LABELS.get(rule_id) or rule_id
    rule = filter_module.rule_set.get(rule_id) or {}
    matcher = getattr(filter_module, "_FilterModule__match_rule")
    if matcher(torrent, rule_id, media):
        return ""

    reasons = []

    content = f"{torrent.title} {torrent.description or ''} {' '.join(torrent.labels or [])}"
    match_fields = rule.get("match") or []
    if not isinstance(match_fields, list):
        match_fields = [match_fields]
    selected = []
    for field in match_fields:
        value = getattr(torrent, field, None)
        if isinstance(value, list):
            selected.extend(str(item) for item in value if item)
        elif value:
            selected.append(str(value))
    if selected:
        content = " ".join(selected)

    includes = rule.get("include") or []
    if not isinstance(includes, list):
        includes = [includes]
    try:
        if includes and not any(re.search(str(pattern), content, re.IGNORECASE) for pattern in includes):
            field_names = {
                "title": "标题", "description": "简介", "labels": "标签",
                "subtitle": "副标题", "enclosure": "种子文件名",
            }
            search_fields = "、".join(dict.fromkeys(
                field_names.get(str(field), str(field)) for field in (match_fields or ["title", "description", "labels"])
            ))
            reasons.append(f"未匹配包含关键词（搜索字段：{search_fields}）")
    except re.error:
        reasons.append("包含条件正则无效")

    excludes = rule.get("exclude") or []
    if not isinstance(excludes, list):
        excludes = [excludes]
    try:
        if any(re.search(str(pattern), content, re.IGNORECASE) for pattern in excludes):
            reasons.append("命中排除关键词")
    except re.error:
        reasons.append("排除条件正则无效")

    if rule.get("size_range") and not filter_module._FilterModule__match_size(torrent, rule["size_range"]):
        reasons.append(f"大小不符合 {rule['size_range']} MB")
    if rule.get("seeders") and torrent.seeders < int(rule["seeders"]):
        reasons.append(f"做种数 {torrent.seeders} 低于 {rule['seeders']}")
    factor = rule.get("downloadvolumefactor")
    if factor is not None and torrent.downloadvolumefactor != factor:
        reasons.append(f"促销倍率 {torrent.downloadvolumefactor} 不等于 {factor}")
    publish_time = rule.get("publish_time")
    if publish_time:
        from app.modules.filter import _parse_publish_time

        minutes = torrent.pub_minutes()
        bounds = _parse_publish_time(str(publish_time))
        if len(bounds) == 1 and minutes < bounds[0]:
            reasons.append(f"发布时间不足 {bounds[0]:g} 分钟")
        elif len(bounds) > 1 and not bounds[0] <= minutes <= bounds[1]:
            reasons.append(f"发布时间不在 {bounds[0]:g}-{bounds[1]:g} 分钟内")

    detail = "、".join(dict.fromkeys(reasons)) or "未满足该规则条件"
    return f"{label}未命中（{detail}）"


def _failed_expression_details(tree, torrent: TorrentInfo, media, filter_module: FilterModule, names: dict) -> list[str]:
    matcher = getattr(filter_module, "_FilterModule__match_group")

    def visit(node):
        if not isinstance(node, list):
            detail = _failed_rule_detail(str(node), torrent, media, filter_module, names)
            return [detail] if detail else []
        if not node:
            return []
        if len(node) == 1:
            return visit(node[0])
        if node[0] == "not":
            child = node[1] if len(node) == 2 else node[1:]
            if matcher(torrent, child, media):
                atoms = _tree_atoms(child)
                return [f"排除规则 {names.get(atom) or _RULE_LABELS.get(atom) or atom} 命中" for atom in atoms[:3]]
            return []
        if len(node) >= 3 and node[1] == "and":
            return visit(node[0]) + visit(node[2:])
        if len(node) >= 3 and node[1] == "or":
            if matcher(torrent, node, media):
                return []
            return visit(node[0]) + visit(node[2:])
        return []

    return visit(tree)


def _tree_atoms(tree) -> list[str]:
    if isinstance(tree, list):
        return [atom for item in tree for atom in _tree_atoms(item)]
    return [] if tree in {"and", "or", "not"} else [str(tree)]


def _priority_miss_reason(group, torrent: TorrentInfo, media, filter_module: FilterModule) -> str:
    parser = RuleParser()
    names = _rule_names(filter_module)
    tier_reasons = []
    for index, expression in enumerate(str(getattr(group, "rule_string", "") or "").split(">"), start=1):
        expression = expression.strip()
        if not expression:
            continue
        try:
            tree = _as_rule_tree(parser.parse(expression))
            if isinstance(tree, list) and len(tree) == 1:
                tree = tree[0]
            if getattr(filter_module, "_FilterModule__match_group")(torrent, tree, media):
                break
            details = _failed_expression_details(tree, torrent, media, filter_module, names)
        except Exception:
            details = []
        detail = "；".join(dict.fromkeys(details)) or "未满足该档规则条件"
        tier_reasons.append(f"P{index}：{detail}")
    return "；".join(tier_reasons)[:500]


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

    active_group = ""
    try:
        from app.sdk.classification import classify_media

        classified_media = classify_media(media)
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

        cache = group_cache if group_cache is not None else {}
        filter_module_for_lookup = FilterModule()
        filter_module_for_lookup.init_module()
        groups = [
            group for group in RuleHelper.get_rule_groups()
            if getattr(group, "name", None) in selected_names
        ]
        applicable = filter_module_for_lookup.rulehelper.get_rule_group_by_media(
            media=classified_media, group_names=selected_names,
        )
        applicable_names = {
            str(getattr(group, "name", "") or "") for group in (applicable or [])
        }
        evaluations = []
        miss_reasons = []
        for group in groups:
            selected_name = str(getattr(group, "name", "") or "")
            if selected_name not in applicable_names:
                continue
            active_group = selected_name
            if selected_name in cache:
                _, filter_module, fingerprint = cache[selected_name]
            else:
                filter_module = FilterModule()
                filter_module.init_module()
                fingerprint = rule_fingerprint(group, filter_module)
                cache[selected_name] = (group, filter_module, fingerprint)
            torrent = TorrentInfo(**torrent_fields)
            matched = filter_module.filter_torrents([selected_name], [torrent], classified_media)
            if not matched:
                miss_reasons.append(
                    _priority_miss_reason(group, torrent, classified_media, filter_module)
                )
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
            detail = "；".join(reason for reason in miss_reasons if reason)
            suffix = f"；未命中原因：{detail}" if detail else ""
            return {
                "matched": False,
                "group": "",
                "fingerprint": "",
                "media_type": media_kind,
                "category": category,
                "reason": f"未命中适用于该媒体类型/类别的已选 MoviePilot 优先级规则{suffix}",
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
            "group": "",
            "fingerprint": "",
            "reason": (
                f"MoviePilot 优先级规则评估失败：{group_detail} "
                f"（{type(error).__name__}{suffix}）；P档未确定"
            ),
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
